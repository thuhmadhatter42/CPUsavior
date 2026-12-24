import datetime
import os
import time

from cpuguard import admission, cap, cleanup, disk, history, home, knobs, lanes, log, machine, meter, peers, savior, say, slots, store, tally, usage


def inputs():
    cpu = machine.cpu_reading()
    memory = machine.memory_reading()
    waiting, table = admission.read_processes()
    with store.locked():
        config = store.load_config()
        state = store.load_state()
        slots.reap(state)
        now = time.time()
        rows = history.load()
        usage.measure(state, now)
        v = admission.view(config, state, {"cpu": cpu, "level": memory["level"], "avail_gb": machine.mem_avail_gb(), "disk_waiting": waiting, "table": table, "history": rows}, now)
        idle = v.idle
        admission.keep_readings(state, v, now)
        store.atomic_write(home.path_of("state.json"), state)
    pool = knobs.pool_size(config)
    return {"cpu": cpu, "memory": memory, "config": config, "state": state, "now": now, "idle": idle, "pool": pool, "view": v, "history": rows,
            "load": machine.load_avg(), "used": usage.job_cores_used(state["running"]),
            "free": admission.free_cores(config, state, idle, now),
            "starting": [r["ticket"] for r in admission.ramping(state, now)]}


def iso_at(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def running_mem(ctx, r):
    remote = r.get("remote")
    if remote:
        return {"kind": r.get("kind"), "mem_need_gb": remote["mem_gb"], "mem_booked_gb": remote["mem_gb"], "mem_source": remote["mem_source"], "mem_now_gb": None, "mem_peak_gb": None,
                "how": r.get("how", "peer"), "est_end": None}
    return {"kind": r.get("kind"), "mem_need_gb": round(admission.charge(r), 3), "mem_booked_gb": round(admission.mem_booked(r), 3),
            "mem_source": r.get("mem_source", "default"), "mem_now_gb": r.get("mem_now"), "mem_peak_gb": r.get("mem_peak"),
            "how": r.get("how", "head"), "est_end": None if r.get("est_end") is None else iso_at(r["est_end"])}


def queue_mem(ctx, q):
    return {"kind": q.get("kind"), "mem_needs_gb": ctx["mem_needs"][q["ticket"]]}


def refine_reasons(ctx):
    config, state, v, now = ctx["config"], ctx["state"], ctx["view"], ctx["now"]
    head, head_why, _ = admission.line_head(config, state, ctx["pool"], v.busy, v.level, v.cores_free, v.mem)
    ctx["eta"] = None
    if head_why not in admission.BACKFILL_WHY:
        return
    eta = admission.head_eta(config, state, v, head, ctx["history"], now)
    ctx["eta"] = eta
    if eta is not None:
        ctx["why"][head["ticket"]]["reason"] += ", starts ~%s" % say.fmt_dur(eta - now)
    for ticket, note in admission.beside_notes(config, state, v, head, ctx["history"], now).items():
        ctx["why"][ticket]["reason"] += "; may start beside the line" if note == "beside" else "; " + note


def running_core(ctx, r):
    config, pool = ctx["config"], ctx["pool"]
    return {"ticket": r["ticket"], "lane": r["lane"], "who": r["who"], "label": r["label"], "cores": r["cores"],
            "lane_cores": lanes.lane_cfg(config, r["lane"])["cores"], "asked": r.get("asked"),
            "cores_changed": lanes.cores_changed(config, r, pool),
            "adopted": r.get("adopted", False), "pids": r["pids"], "since": r["since"],
            "cores_used": ctx["used"][r["ticket"]], "starting": r["ticket"] in ctx["starting"], "idle_since": running_idle(r)}


def running_idle(r):
    since = usage.idle_since(r)
    return None if since is None else iso_at(since)


def queue_core(ctx, q):
    w = ctx["why"][q["ticket"]]
    return {"ticket": q["ticket"], "lane": q["lane"], "who": q["who"], "label": q["label"],
            "position": ctx["position"][q["ticket"]], "blocked_by": w["blocked_by"], "since": q["since"],
            "needs": w["needs"], "asked": q.get("asked"), "reason": w["reason"], "behind": w["behind"]}


def running_keeper(ctx, r):
    k = r.get("keeper")
    if k is None:
        return {"keeper": "polling", "keeper_why": "no keeper process holds this job, its pids are polled", "jobserver": False}
    return {"keeper": k.get("mode", "event"), "keeper_why": k.get("why"), "jobserver": bool(k.get("fifo")) and os.path.exists(k["fifo"])}


def running_host(ctx, r):
    remote = r.get("remote")
    if not remote:
        return {"host": machine.host_name(), "remote": None}
    return {"host": remote["peer"], "remote": {"peer": remote["peer"], "cores": remote["cores"], "phase": remote["phase"],
                                              "transfer_s": remote.get("transfer_s", 0.0), "run_s": remote.get("run_s", 0.0)}}


def queue_offload(ctx, q):
    return {"offload": q.get("offload", "stays here: this job entered through enter")}


RUNNING_FIELDS = [running_core, running_mem, running_keeper, running_host]
QUEUE_FIELDS = [queue_core, queue_mem, queue_offload]


def machine_part(ctx):
    return {"version": home.version(), "host": machine.host_name(), "logical_cpus": machine.logical_cpus(), "cpu": ctx["cpu"], "app": savior.present(),
            "load": [round(x, 2) for x in ctx["load"]], "memory": ctx["memory"]}


def pool_part(ctx):
    config, pool, idle, free = ctx["config"], ctx["pool"], ctx["idle"], ctx["free"]
    running = ctx["running"]
    return {"pool": pool, "pool_mode": "set" if knobs.pool_is_set(config) else "auto", "pool_calculated": knobs.auto_pool(config),
            "reserve": config["reserve"], "load_limit": knobs.busy_limit(config), "load_limit_mode": knobs.load_gate_mode(config),
            "memory_limit": knobs.memory_gate_mode(config), "start_fraction": knobs.start_fraction(config),
            "default_cores": lanes.LANE_DEFAULTS["cores"], "cores_in_use": sum(r["cores"] for r in running),
            "cores_counted": round(ctx["view"].booked, 1),
            "cores_busy": round(admission.busy_cores(idle), 1), "outside_line": {"cores": round(ctx["view"].outside, 1), "top": ctx["view"].users}, "cores_free": round(free, 1), "cpu_idle_smoothed": round(idle, 1),
            "ceiling": admission.ceiling(config, pool), "ceiling_factor": knobs.ceiling_factor(config),
            "cores_starting": sum(r["cores"] for r in running if r["starting"]), "ramp_s": admission.RAMP_S}


def ram_part(ctx):
    v, config, state = ctx["view"], ctx["config"], ctx["state"]
    delay = state.get("backfill_delay")
    return {"mem_total_gb": round(v.mem_total_gb, 1), "mem_avail_gb": round(v.mem_avail_gb, 1), "mem_reserve_gb": round(v.mem_reserve_gb, 1), "mem_free_gb": round(v.mem_free_gb, 1),
            "backfill": knobs.backfill_mode(config), "head_eta": None if ctx["eta"] is None else iso_at(ctx["eta"]),
            "backfill_delay": None if not delay else {"head": delay["head"], "seconds": round(max(0.0, ctx["now"] - delay["since"]), 1)}}


def disk_part(ctx):
    rec = ctx["state"]["disk"]
    by = disk.opens_at(rec)
    return {"disk_waiting": rec["n"], "disk_normal": rec["normal"], "disk_limit": rec["limit"] if rec["n"] is not None or rec["holding"] else None,
            "disk_holding": rec["holding"], "disk_opens_at": None if by is None else iso_at(by)}


def lanes_part(ctx):
    config, state = ctx["config"], ctx["state"]
    names = []
    for n in list(config["lanes"].keys()) + [r["lane"] for r in state["running"]] + [q["lane"] for q in state["queue"]]:
        if n not in names:
            names.append(n)
    rows = []
    for n in sorted(names, key=lambda x: x.lower()):
        lc = lanes.lane_cfg(config, n)
        rows.append({"name": n, "cores": lc["cores"], "priority": lc["priority"], "door": lc["door"], "mem_gb": lanes.lane_option(config, n, "mem_gb"),
                     "running": len([r for r in state["running"] if r["lane"] == n]),
                     "waiting": len([q for q in state["queue"] if q["lane"] == n]),
                     "offload": lanes.lane_option(config, n, "offload"), "sofia": lanes.lane_option(config, n, "sofia")})
    return {"lanes": rows}


def keeper_part(ctx):
    state = ctx["state"]
    return {"keepers_lost": tally.today(state, "keepers_lost", ctx["now"]), "slot_leaks": tally.today(state, "slot_leaks", ctx["now"])}


def running_part(ctx):
    return {"running": ctx["running"]}


def queue_part(ctx):
    return {"queue": ctx["queue"]}


def peer_row(config, state, name, link):
    peer = peers.read_safe(name)
    row = {"name": name, "host": link["host"], "reachable": False, "arch": None, "os": None, "swift": None, "version": None, "pool": None, "cores_free": None,
           "mem_free_gb": None, "running": None, "waiting": None, "checked_at": None, "unusable": "not looked at yet", "cap_cores": None, "used_cores": None, "busy_cores": None}
    if peer is None:
        return row
    row.update(dict((k, peer.get(k)) for k in ("reachable", "arch", "os", "swift", "version", "pool", "cores_free", "running", "waiting", "checked_at", "unusable")))
    if not link.get("enabled", True):
        row["unusable"] = "switched off"
    if peer.get("logical_cpus"):
        row["cap_cores"] = cap.cap_cores(config, peer)
        row["busy_cores"] = round(cap.committed_cores(peer, cap.unseen(state, peer)[0]), 1)
        row["mem_free_gb"] = round(cap.ram_room_gb(config, state, peer), 1)
        row["used_cores"] = float(sum(r["remote"]["cores"] for r in state["running"] if r.get("remote") and r["remote"]["peer"] == name))
    return row


def peers_part(ctx):
    config, state = ctx["config"], ctx["state"]
    link = knobs.link_settings(config)
    return {"peers": [peer_row(config, state, n, l) for n, l in sorted(config["links"].items())],
            "cleanup_pending": sum(cleanup.pending().values()),
            "cleanup_aged": cleanup.aged(),
            "cleanup_corrupt": cleanup.corrupt(),
            "link": {"enabled": link["enabled"], "default": link["default"], "cap_pct": link["cap_pct"]}}


def meter_part(ctx):
    cfg = dict(knobs.RENICE_DEFAULT, **ctx["config"].get("renice", {}))
    return {"renice": cfg["mode"], "reniced_today": meter.today_count(meter.meter_of(ctx["state"]), ctx["now"])}


STATUS_PARTS = [machine_part, pool_part, ram_part, disk_part, lanes_part, keeper_part, running_part, queue_part, peers_part, meter_part]


def snapshot():
    ctx = inputs()
    config, state = ctx["config"], ctx["state"]
    ctx["running"] = [dict((k, v) for f in RUNNING_FIELDS for k, v in f(ctx, r).items()) for r in sorted(state["running"], key=lambda r: r["seq"])]
    v = ctx["view"]
    ctx["why"] = admission.wait_reasons(config, state, ctx["pool"], v.busy, v.level, v.cores_free, v.mem, v.outside, v.users)
    refine_reasons(ctx)
    ctx["mem_needs"] = admission.mem_needs(config, state, ctx["pool"], v.mem)
    order = admission.service_order(config, state["queue"])
    ctx["position"] = dict((q["ticket"], pos) for pos, q in enumerate(order, 1))
    ctx["queue"] = [dict((k, v) for f in QUEUE_FIELDS for k, v in f(ctx, q).items()) for q in order]
    out = {}
    for part in STATUS_PARTS:
        out.update(part(ctx))
    return out


def _age(iso):
    try:
        t = datetime.datetime.fromisoformat(iso)
        return say.fmt_dur((datetime.datetime.now(t.tzinfo) - t).total_seconds())
    except Exception:
        return "?"


def disk_line(s):
    if s["disk_waiting"] is None and not s["disk_holding"]:
        return "disk: programs waiting on disk could not be read, no hold"
    normal = "normal not learned yet" if s["disk_normal"] is None else "normal %g" % s["disk_normal"]
    held = "not holding"
    if s["disk_holding"]:
        opens = datetime.datetime.fromisoformat(s["disk_opens_at"])
        late = opens <= datetime.datetime.now(opens.tzinfo)
        held = "holding, " + ("one job may go in now" if late else "one job may go in from %s" % opens.strftime("%H:%M"))
    return "disk: %s programs waiting on disk · %s · waits above %g · %s" % ("?" if s["disk_waiting"] is None else s["disk_waiting"], normal, s["disk_limit"], held)


def render(s):
    out = []
    out.append("CPU Savior %s · %s" % (s["version"], s["host"]))
    held = ("auto: %d calculated, %d reserved for J" % (s["pool_calculated"] + s["reserve"], s["reserve"])) if s["pool_mode"] == "auto" else "set"
    gate = "off" if s["load_limit"] is None else "waits at %g%% busy, %s" % (s["load_limit"], s["load_limit_mode"])
    memory_gate = "off" if s["memory_limit"] == "off" else "holds new jobs at %s" % s["memory_limit"]
    c = s["cpu"]
    starting = (" and %d starting" % s["cores_starting"]) if s["cores_starting"] else ""
    out.append("in use %.1f of %d cores, %.1f free after J's %d%s" % (s["cores_busy"], s["logical_cpus"], max(0.0, s["cores_free"]), s["reserve"], starting))
    out.append("pool %d (%s) · booked %d, counted %g of ceiling %d (%g x pool) · a job starts with %g of its cores free" % (s["pool"], held, s["cores_in_use"], s["cores_counted"], s["ceiling"], s["ceiling_factor"], s["start_fraction"]))
    out.append("CPU %.0f%% user, %.0f%% system, %.0f%% idle · load %s · load gate %s" % (
        c["user"], c["system"], c["idle"], " ".join("%.1f" % x for x in s["load"]), gate))
    out.append("memory pressure %s (level %d) · memory gate %s" % (s["memory"]["pressure"], s["memory"]["level"], memory_gate))
    out.append(disk_line(s))
    out.append("")
    out.append("Lanes")
    if not s["lanes"]:
        out.append("  (none yet)")
    for l in s["lanes"]:
        out.append("  %-18s %2d cores  %-6s  door %-6s  %d running  %d waiting" % (l["name"], l["cores"], l["priority"], l["door"], l["running"], l["waiting"]))
    out.append("")
    out.append("Running")
    if not s["running"]:
        out.append("  (nothing)")
    for r in s["running"]:
        note = (" (next run %d)" % min(r["lane_cores"], s["pool"])) if r["cores_changed"] else ""
        using = "using ?" if r["cores_used"] is None else "using %.1f" % r["cores_used"]
        if r["starting"]:
            using += ", starting"
        ram = "RAM %s charged of %s booked" % (say.n_gb(r["mem_need_gb"]), say.n_gb(r["mem_booked_gb"]))
        idle = "" if r["idle_since"] is None else "  %s" % say.idle_text(time.time() - datetime.datetime.fromisoformat(r["idle_since"]).timestamp())
        out.append("  %s  %-14s %d cores%s (%s)  %s  %s  %s  for %s%s" % (r["ticket"], r["lane"], r["cores"], note, using, ram, r["who"] or ("adopted" if r["adopted"] else "-"),
                                                                    r["label"] or "-", _age(r["since"]), idle))
    out.append("")
    out.append("Line")
    if not s["queue"]:
        out.append("  (empty)")
    for q in s["queue"]:
        out.append("  %d. %s  %-14s %s  %s  waiting %s (%s)" % (q["position"], q["ticket"], q["lane"], q["who"] or "-", q["label"] or "-", _age(q["since"]), q["reason"]))
    out.append("")
    a, b = log.log_paths()
    out.append("Logs: %s" % a)
    out.append("      %s" % b)
    return "\n".join(out) + "\n"
