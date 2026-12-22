import os
import shlex
import signal
import time

from cpuguard import admission, errors, history, home, keeper, knobs, lanes, log, machine, offload, reload, savior, say, slotfiles, store, sweep, usage, wake


reap = sweep.reap


def running_entry(ticket, seq, lane, who, label, cores, pids, waited, adopted=False, asked=None, kind=None, mem=None, how=None, rule=None, est_end=None, delayed_s=0.0):
    run = {"ticket": ticket, "seq": seq, "lane": lane, "who": who or "", "label": label or "", "cores": cores, "pids": pids,
           "since": say.now_iso(), "since_ts": time.time(), "waited": waited, "adopted": adopted}
    if asked:
        run["asked"] = asked
    if kind:
        run["kind"] = kind
    if mem is not None:
        run["mem_need"], run["mem_source"] = round(mem[0], 3), mem[1]
    if how:
        run["how"] = how
    if rule:
        run["rule"] = rule
        run["est_end"] = est_end
    if delayed_s:
        run["delayed_s"] = round(delayed_s, 1)
    return run


def acquire(lane, who, label, holder, asked=None, resume=None, mem_asked=None, kind=None, assessment=None, kept=None):
    label = lanes.clean_label(label)
    if not savior.present():
        if resume:
            drop_ticket(resume, note=False)
        return None
    poll = float(os.environ.get("CPU_GUARD_POLL", "2"))
    t0 = time.time()
    me = os.getpid()
    stamp = reload.code_stamp()
    seen = None
    with store.locked():
        config = store.load_config()
        state = store.load_state()
        reap(state)
        if resume:
            mine = [q for q in state["queue"] if q["ticket"] == resume and q["waiter"] == me]
            if not mine:
                raise errors.GuardError("resume: %s is not in the line under waiter %d" % (resume, me))
            ticket, t0 = resume, mine[0]["since_ts"]
            lane, who, label, holder, asked = mine[0]["lane"], mine[0]["who"], mine[0]["label"], mine[0]["holder"], mine[0].get("asked")
            mem_asked, kind = mine[0].get("mem_asked"), mine[0].get("kind")
            log.info("resumed %s lane=%s waiter=%d on the new code" % (ticket, lane, me))
        else:
            if lanes.ensure_lane(config, lane):
                store.atomic_write(home.path_of("config.json"), config)
            state["seq"] += 1
            ticket = "t-%d" % state["seq"]
            seq = state["seq"]
            if kept:
                seq, t0 = kept["seq"], kept["since_ts"]
            entry = {"ticket": ticket, "seq": seq, "lane": lane, "who": who or "", "label": label or "",
                     "holder": holder, "waiter": me, "since": say.now_iso(), "since_ts": t0}
            if asked:
                entry["asked"] = asked
            if mem_asked:
                entry["mem_asked"] = mem_asked
            if kind:
                entry["kind"] = kind
            if assessment is not None:
                entry.update(route=assessment["route"], offload=assessment["offload"], returns=assessment["returns"])
            state["queue"].append(entry)
            log.info("queued %s lane=%s who=%s label=%r holder=%s asked=%s mem=%s kind=%s" % (ticket, lane, who, label, holder, asked or "lane", mem_asked or "auto", kind or "-"))
        store.atomic_write(home.path_of("state.json"), state)
    last = None
    granted = None
    slotfiles.ensure()
    watch = wake.DirWatch(slotfiles.directory())
    try:
        while granted is None:
            if not savior.present():
                drop_ticket(ticket, note=False)
                return None
            now_stamp = reload.code_stamp()
            if now_stamp != stamp:
                if now_stamp == seen and reload.reexec(ticket, now_stamp):
                    stamp = now_stamp
                seen = now_stamp
            reading, level, avail = admission.read_machine(config)
            rows = history.load()
            mine_peers, offload_note = offload.candidates(config, assessment, time.time() - t0)
            if mine_peers:
                mine_peers = offload.confirm(config, store.load_state(heal=False), ticket, assessment, mine_peers,
                                             {"cpu": reading, "level": level, "now": time.time(), "avail_gb": avail, "history": rows})
            with store.locked():
                config = store.load_config()
                state = store.load_state()
                reap(state)
                mine = [q for q in state["queue"] if q["ticket"] == ticket]
                if not mine:
                    raise errors.GuardError("ticket %s vanished from the line" % ticket)
                now = time.time()
                usage.measure(state, now)
                decision = admission.decide(config, state, {"cpu": reading, "level": level, "now": now, "tick": poll, "avail_gb": avail, "history": rows}, ticket)
                view = decision.view
                state["cpu_idle"] = {"idle": round(view.idle, 2), "at": now}
                if view.mem_avail_gb is not None:
                    state["mem_avail"] = {"gb": round(view.mem_avail_gb, 3), "at": now}
                for note in admission.settle(state, decision, now):
                    log.info(note)
                if decision.admit == ticket:
                    need = admission.need(config, mine[0], view.pool)
                    mem = admission.mem_need(config, mine[0], need, view.mem)
                    state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
                    run = running_entry(ticket, mine[0]["seq"], lane, who, label, need, [holder], round(time.time() - t0, 2), asked=asked, kind=kind, mem=mem,
                                        how=decision.how, rule=decision.rule, est_end=decision.est_end, delayed_s=decision.delayed_s)
                    state["running"].append(run)
                    state["last_admit_ts"] = now
                    store.atomic_write(home.path_of("state.json"), state)
                    log.info("admit %s lane=%s cores=%d mem=%.1fGB(%s) how=%s%s waited=%.1fs free=%.1f ramfree=%s idle=%.1f%% raw=%.1f%% booked=%d/%d running=%d" % (
                        ticket, lane, need, mem[0], mem[1], decision.how, "/" + decision.rule if decision.rule else "", now - t0, view.cores_free, "?" if view.mem_free_gb is None else "%.1f" % view.mem_free_gb, view.idle, reading["idle"],
                        admission.booked(state), admission.ceiling(config, view.pool), len(state["running"])))
                    say.tell(say.admit_text(ticket, lane, need, decision.how, time.time() - t0))
                    granted = run
                    continue
                routed = offload.route(config, state, ticket, mine_peers, now, decision.view)
                if routed:
                    state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
                    run = running_entry(ticket, mine[0]["seq"], lane, who, label, 0, [holder], round(time.time() - t0, 2), asked=asked)
                    run.update(host=routed["peer"]["name"], how="peer", remote={"peer": routed["peer"]["name"], "cores": routed["cores"], "mem_gb": routed["mem_gb"], "mem_source": routed["mem_source"], "phase": "copying", "transfer_s": 0.0, "run_s": 0.0, "tmp": None, "rc": None})
                    state["running"].append(run)
                    store.atomic_write(home.path_of("state.json"), state)
                    log.info("route %s lane=%s -> %s cores=%d mem=%.1fGB waited=%.1fs" % (ticket, lane, routed["peer"]["name"], routed["cores"], routed["mem_gb"], now - t0))
                    return run
                if offload_note is not None:
                    mine[0]["offload"] = offload_note
                place = decision.places[ticket]
                store.atomic_write(home.path_of("state.json"), state)
            key = (place["position"], [e["ticket"] for e in place["ahead"]], None if place["wait"]["behind"] else place["wait"]["blocked_by"])
            if key != last:
                say.tell("%s. %s, lane %s. You're in line; don't retry.\n" % (say.place_text(place, "you're"), ticket, lane))
                last = key
            watch.wait(poll)
        return keeper.launch(granted)
    except BaseException:
        drop_ticket(ticket)
        raise
    finally:
        watch.close()


def patch_remote(ticket, **fields):
    with store.locked(timeout=3.0):
        state = store.load_state()
        for r in state["running"]:
            if r["ticket"] == ticket and r.get("remote"):
                r["remote"].update(fields)
        store.atomic_write(home.path_of("state.json"), state)


def drop_ticket(ticket, cause="exited", note=True):
    try:
        with store.locked(timeout=3.0):
            state = store.load_state()
            was_running = [r for r in state["running"] if r["ticket"] == ticket]
            was_waiting = [q for q in state["queue"] if q["ticket"] == ticket]
            if not (was_running or was_waiting):
                return False
            state["running"] = [r for r in state["running"] if r["ticket"] != ticket]
            state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
            for r in was_running:
                keeper.finish(state, r)
            store.atomic_write(home.path_of("state.json"), state)
            for r in was_running:
                log.info("release %s lane=%s held=%.1fs cause=%s" % (ticket, r["lane"], time.time() - r["since_ts"], cause))
                if not r.get("adopted") and not r.get("remote"):
                    history.record(r, time.time(), cause, machine.host_name())
            for q in was_waiting:
                if note:
                    log.info("left line %s lane=%s (never ran)" % (ticket, q["lane"]))
            return True
    except Exception as e:
        log.error("release %s failed: %s" % (ticket, e))
        return False


def caps_env(cores, fifo=None):
    n = cores if isinstance(cores, str) else str(int(cores))
    makeflags = "-j" + n
    if fifo and slotfiles.makeflags_can_carry(fifo):
        makeflags += " --jobserver-auth=fifo:" + fifo
    elif fifo:
        log.warn("job FIFO %r has a space, which MAKEFLAGS cannot carry: capped by -j%s alone, no shared jobserver" % (fifo, n))
    caps = [("CPU_GUARD_JOBS", n), ("MAKEFLAGS", makeflags), ("JOBS", n), ("CMAKE_BUILD_PARALLEL_LEVEL", n),
            ("CARGO_BUILD_JOBS", n), ("CPU_GUARD_HELD", "1")]
    if fifo:
        caps.append(("CPU_GUARD_JOBSERVER", "fifo:" + fifo))
    return caps


def install_signal_raiser():
    def raiser(signum, frame):
        raise errors.Interrupted(signum)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, raiser)
