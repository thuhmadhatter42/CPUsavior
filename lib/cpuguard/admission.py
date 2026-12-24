import collections
import math
import os
import time

from cpuguard import disk, errors, history, knobs, lanes, log, machine, proctable, say, store, sweep, usage


RAMP_S = 30
IDLE_TAU_S = 6.0
HEAD_GRACE_S = 10.0
STRIKE_RUNS = 10
BACKFILL_WHY = ("ceiling", "cores", "ram")
PASSED = ("door closed", "disk job")
MARKS = ("disk", "first")


Mem = collections.namedtuple("Mem", "free learned cap")

UNKNOWN_CPU = {"user": 0.0, "system": 0.0, "idle": 100.0, "window_s": 0.0}
READ_FAILURES = (errors.GuardError, OSError, ValueError)


def read_or_unknown(name, read, unknown):
    key = "unreadable-" + name.replace(" ", "-")
    try:
        value = read()
    except READ_FAILURES as e:
        log.failing(key, "%s reading unreadable, treated as unknown with no hold: %s: %s" % (name, type(e).__name__, e))
        return unknown
    log.recovered(key, "%s reading works again" % name)
    return value


def read_machine(config):
    return (read_or_unknown("cpu", machine.cpu_reading, UNKNOWN_CPU),
            read_or_unknown("memory level", lambda: knobs.gate_memory(config), None),
            read_or_unknown("available memory", machine.mem_avail_gb, None)) + read_processes()


def read_processes():
    rows = read_or_unknown("process table", proctable.read_table, None)
    return read_or_unknown("disk wait", lambda: disk.waiting(rows), None), rows


def marks(entry):
    return dict((m, True) for m in MARKS if entry.get(m))


class View(collections.namedtuple("View", "pool booked ceiling cores_free idle running busy level mem_free_gb mem_avail_gb mem_reserve_gb mem_total_gb learned outside users")):
    def mem_with(self, free):
        if free is None:
            return None
        return Mem(free, self.learned, max(0.5, self.mem_total_gb - self.mem_reserve_gb))

    @property
    def mem(self):
        return self.mem_with(self.mem_free_gb)

    def take(self, cores, mem_gb=0.0):
        free = None if self.mem_free_gb is None else self.mem_free_gb - mem_gb
        return self._replace(booked=self.booked + cores, cores_free=self.cores_free - cores, running=self.running + 1, mem_free_gb=free)

    def give(self, run):
        free = None if self.mem_free_gb is None else self.mem_free_gb + returned(run)
        return self._replace(booked=self.booked - counted_cores(run), cores_free=self.cores_free + run["cores"], running=self.running - 1, mem_free_gb=free)


Decision = collections.namedtuple("Decision", "admit how head head_why places view rule est_end delayed_s change")
Pick = collections.namedtuple("Pick", "entry rule est_end")
Shadow = collections.namedtuple("Shadow", "at known running free mem_free")


def mem_booked(run):
    declared = run.get("mem_need")
    return knobs.MEM_PER_CORE_DEFAULT * run["cores"] if declared is None else declared


def charge(run):
    full = max(mem_booked(run), knobs.MEM_PEAK_MARGIN * (run.get("mem_peak") or 0.0))
    use = past_peak_use(run)
    if use is None:
        return full
    follows = max(knobs.MEM_FLOOR_GB, knobs.MEM_PEAK_MARGIN * use)
    return follows if run.get("mem_source", "default") == "default" else min(full, follows)


def past_peak_use(run):
    peak = run.get("mem_peak") or 0.0
    age = run.get("mem_at", 0) - run.get("since_ts", 0)
    if run.get("mem_unread") or run.get("mem_stale") or not peak or age < knobs.MEM_SETTLE_S:
        return None
    if run.get("mem_source", "default") == "default":
        return peak
    recent = usage.recent_peak(run)
    if recent is None:
        return None
    fell = peak >= knobs.MEM_HIGH_SHARE * mem_booked(run) and recent < knobs.MEM_LOW_SHARE * peak
    usual = run.get("mem_peak_by_s")
    late = usual is not None and age > usual and not run.get("mem_jumped")
    return recent if fell or late else None


def returned(run):
    return max(charge(run), run.get("mem_now") or 0.0)


def headroom(run):
    return max(0.0, charge(run) - (run.get("mem_now") or 0.0))


def smooth_mem(state, avail, now):
    prev = state.get("mem_avail")
    if prev is None or now < prev["at"]:
        return avail
    a = 1.0 - math.exp(-(now - prev["at"]) / knobs.MEM_AVAIL_TAU_S)
    return prev["gb"] + a * (avail - prev["gb"])


def view(config, state, readings, now):
    pool = knobs.pool_size(config)
    idle = smooth_idle(state, readings["cpu"], now)
    state["disk"] = disk.judge(state.get("disk"), readings.get("disk_waiting"), now, machine.logical_cpus())
    avail = readings.get("avail_gb")
    free = avail_now = reserve = total = None
    learned = {}
    for r in local_running(state):
        r["mem_stale"] = usage.stale(r, now)
    if avail is not None:
        avail_now = smooth_mem(state, avail, now)
        reserve = knobs.mem_reserve_gb(config)
        total = machine.ram_gb()
        free = avail_now - reserve - sum(headroom(r) for r in local_running(state))
        learned = history.learned_mem(readings.get("history", []))
    outside = outside_cores(state, idle)
    return View(pool=pool, booked=booked(state), ceiling=ceiling(config, pool), cores_free=free_cores(config, state, idle, now), idle=idle,
                running=len(local_running(state)), busy=machine.cpu_busy(readings["cpu"]), level=readings["level"], mem_free_gb=free,
                mem_avail_gb=avail_now, mem_reserve_gb=reserve, mem_total_gb=total, learned=learned, outside=outside, users=outside_users(state, readings.get("table"), outside))


def keep_readings(state, v, now):
    state["cpu_idle"] = {"idle": round(v.idle, 2), "at": now}
    if v.mem_avail_gb is not None:
        state["mem_avail"] = {"gb": round(v.mem_avail_gb, 3), "at": now}
    disk.tell(state["disk"], now)


def outside_cores(state, idle):
    return max(0.0, busy_cores(idle) - sum(r.get("cores_now", r["cores"]) for r in local_running(state)))


def outside_users(state, rows, outside):
    if rows is None:
        return []
    ours = [os.getpid()] + [p for r in state["running"] for p in r["pids"]] + [q["waiter"] for q in state["queue"] if "waiter" in q]
    users = proctable.biggest_users(rows, ours)
    named = sum(u["cores"] for u in users)
    if named <= outside:
        return users
    fitted = [{"name": u["name"], "cores": int(u["cores"] * outside / named * 10) / 10.0} for u in users]
    return [u for u in fitted if u["cores"] > 0]


def mem_need(config, entry, cores, mem):
    asked = entry.get("mem_asked")
    lane_gb = lanes.lane_option(config, entry["lane"], "mem_gb")
    learned = None if mem is None else mem.learned.get(history.key_of(entry["lane"], entry.get("kind")))
    if asked:
        gb, source = asked, "asked"
    elif lane_gb:
        gb, source = lane_gb, "lane"
    elif learned:
        gb, source = learned, "learned"
    else:
        gb, source = knobs.MEM_PER_CORE_DEFAULT * cores, "default"
    return (gb if mem is None else min(gb, mem.cap)), source


def decide(config, state, readings, ticket):
    now = readings["now"]
    v = view(config, state, readings, now)
    hist = readings.get("history", [])
    head, head_why, _ = line_head(config, state, v.pool, v.busy, v.level, v.cores_free, v.mem)
    mine = [q for q in state["queue"] if q["ticket"] == ticket][0]
    ready = head is not None and head_why is None
    blocked = head is not None and head_why in BACKFILL_WHY
    change = {"notes": [], "struck": [], "head_ready": head_ready_after(state, head if ready else None, now)}
    delay = state.get("backfill_delay")
    if delay and (head is None or delay["head"] != head["ticket"]):
        change["backfill_delay"] = None
    pick = None
    if ready and head["ticket"] == ticket:
        pick = Pick(head, None, None)
    elif ready and head_stalled(change["head_ready"], now):
        pick = first_fit_after(config, state, v, head)
        if not change["head_ready"]["told"]:
            change["head_ready"] = dict(change["head_ready"], told=True)
            change["notes"].append("passed over %s lane=%s: ready for %.0fs and has not taken its slot (a waiter from before an install?); the next ready job may go" % (
                head["ticket"], head["lane"], now - change["head_ready"]["since"]))
    elif blocked and knobs.backfill_mode(config) != "off":
        pick, new_delay, change["struck"] = backfill_pick(config, state, v, head, hist, now)
        change["backfill_delay"] = new_delay
        if new_delay and new_delay != delay:
            change["notes"].append("backfill holds the head %s lane=%s: no more backfill until it is in" % (head["ticket"], head["lane"]))
    go = pick is not None and pick.entry["ticket"] == ticket and not paced(state, now, readings["tick"])
    how = None if not go else ("backfill" if pick.rule else "head")
    place = line_place(config, state, mine, v.pool, v.busy, v.level, v.cores_free, v.mem, v.outside, v.users)
    delayed = (now - delay["since"]) if go and delay and delay["head"] == ticket else 0.0
    return Decision(admit=ticket if go else None, how=how, head=head, head_why=head_why, places={ticket: place}, view=v,
                    rule=pick.rule if go else None, est_end=pick.est_end if go else None, delayed_s=delayed, change=change)


def head_ready_after(state, head, now):
    if head is None:
        return None
    prev = state.get("head_ready")
    if prev and prev["ticket"] == head["ticket"]:
        return prev
    return {"ticket": head["ticket"], "since": now, "told": False}


def head_stalled(ready, now):
    return ready is not None and now - ready["since"] >= HEAD_GRACE_S


def candidates_after(config, state, head):
    order = service_order(config, state["queue"])
    later = order[[e["ticket"] for e in order].index(head["ticket"]) + 1:]
    return [e for e in later if not turned_away(config, state, e)]


def first_fit_after(config, state, v, head):
    for e in candidates_after(config, state, head):
        if blocked_by(config, state, e, v.pool, v.busy, v.level, v.cores_free, v.mem) is None:
            return Pick(e, None, None)
    return None


def settle(state, decision, now):
    change = decision.change
    state["head_ready"] = change["head_ready"]
    if "backfill_delay" in change:
        state["backfill_delay"] = change["backfill_delay"]
    strikes = dict(state.get("backfill_strikes") or {})
    for r in state["running"]:
        if r["ticket"] in change["struck"]:
            r["struck"] = True
            strikes[history.key_of(r["lane"], r.get("kind"))] = STRIKE_RUNS
    if decision.admit:
        entry = [q for q in state["queue"] if q["ticket"] == decision.admit][0]
        key = history.key_of(entry["lane"], entry.get("kind"))
        if key in strikes:
            strikes[key] -= 1
            if strikes[key] <= 0:
                del strikes[key]
        if (state.get("backfill_delay") or {}).get("head") == decision.admit:
            state["backfill_delay"] = None
        if (state.get("head_ready") or {}).get("ticket") == decision.admit:
            state["head_ready"] = None
        note = disk.let_in(state.get("disk"), now, decision.admit, entry["lane"])
        if note:
            change["notes"].append(note)
    state["backfill_strikes"] = strikes
    return change["notes"]


def end_estimate(rows, run, which, now):
    est = history.estimates(rows, run["lane"], run.get("kind"))
    if est is None:
        return None
    return max(now, run["since_ts"] + est[which])


def shadow(config, state, v, head, rows, now, which):
    remaining = sorted(local_running(state), key=lambda r: (end_estimate(rows, r, which, now) or now, r["since_ts"]))
    free, mem_free, at, known = v.cores_free, v.mem_free_gb, now, True
    while remaining and blocked_by(config, dict(state, running=remaining), head, v.pool, None, None, free, v.mem_with(mem_free)) is not None:
        r = remaining.pop(0)
        end = end_estimate(rows, r, which, now)
        known = known and end is not None
        at = max(at, end or now)
        free += r["cores"]
        if mem_free is not None:
            mem_free += returned(r)
    return Shadow(at, known, remaining, free, mem_free)


def fits_beside(config, state, v, head, sh, extra):
    cores = need(config, extra, v.pool)
    mem_free = sh.mem_free
    gb = 0.0
    if mem_free is not None:
        gb = mem_need(config, extra, cores, v.mem)[0]
        mem_free -= gb
    run = {"ticket": extra["ticket"], "lane": extra["lane"], "cores": cores, "pids": [1], "seq": extra["seq"], "since_ts": 0.0, "mem_need": gb}
    run.update(marks(extra))
    return blocked_by(config, dict(state, running=sh.running + [run]), head, v.pool, None, None, sh.free - cores, v.mem_with(mem_free)) is None


def holds_head(config, state, v, head):
    backfilled = [r for r in local_running(state) if r.get("how") == "backfill"]
    if not backfilled:
        return False
    free = v.cores_free + sum(r["cores"] for r in backfilled)
    mem_free = None if v.mem_free_gb is None else v.mem_free_gb + sum(returned(r) for r in backfilled)
    rest = [r for r in local_running(state) if r.get("how") != "backfill"]
    return blocked_by(config, dict(state, running=rest), head, v.pool, None, None, free, v.mem_with(mem_free)) is None


def overran(state, now):
    return [r["ticket"] for r in state["running"] if r.get("rule") == "a" and not r.get("struck") and r.get("est_end") is not None and now > r["est_end"]]


def backfill_pick(config, state, v, head, rows, now):
    struck = overran(state, now)
    delay = state.get("backfill_delay")
    if disk.holding(state):
        return None, delay, struck
    if delay and delay["head"] == head["ticket"]:
        return None, delay, struck
    if holds_head(config, state, v, head):
        return None, {"head": head["ticket"], "since": now}, struck
    easy = knobs.backfill_mode(config) == "easy"
    strikes = state.get("backfill_strikes") or {}
    sh = shadow(config, state, v, head, rows, now, "low")
    for c in candidates_after(config, state, head):
        if blocked_by(config, state, c, v.pool, v.busy, v.level, v.cores_free, v.mem) is not None:
            continue
        if fits_beside(config, state, v, head, sh, c):
            return Pick(c, "b", None), None, struck
        est = history.estimates(rows, c["lane"], c.get("kind"))
        if easy and est is not None and not strikes.get(history.key_of(c["lane"], c.get("kind"))) and now + est["high"] <= sh.at:
            return Pick(c, "a", now + est["high"]), None, struck
    return None, None, struck


def head_eta(config, state, v, head, rows, now):
    if head is None or not local_running(state):
        return None
    sh = shadow(config, state, v, head, rows, now, "mid")
    return sh.at if sh.known else None


def beside_notes(config, state, v, head, rows, now):
    notes = {}
    if head is None or knobs.backfill_mode(config) == "off" or disk.holding(state):
        return notes
    pick = backfill_pick(config, state, v, head, rows, now)[0]
    for c in candidates_after(config, state, head):
        if blocked_by(config, state, c, v.pool, v.busy, v.level, v.cores_free, v.mem) is None:
            notes[c["ticket"]] = "beside" if pick is not None and pick.entry["ticket"] == c["ticket"] else "would hold %s" % head["ticket"]
    return notes


def preview(lane, kind=None):
    config = store.load_config(heal=False)
    state = store.load_state(heal=False)
    sweep.reap(state, quiet=True)
    now = time.time()
    cpu, level, avail, waiting, table = read_machine(config)
    readings = {"cpu": cpu, "level": level, "now": now, "tick": 0.0, "avail_gb": avail, "disk_waiting": waiting, "table": table, "history": history.load()}
    v = view(config, state, readings, now)
    probe = {"ticket": "~new", "seq": 10 ** 12, "lane": lane, "kind": kind}
    place = line_place(config, state, probe, v.pool, v.busy, v.level, v.cores_free, v.mem, v.outside, v.users)
    with_probe = dict(state, queue=state["queue"] + [probe])
    head, head_why, _ = line_head(config, with_probe, v.pool, v.busy, v.level, v.cores_free, v.mem)
    beside = False
    if head is not None and head is not probe and head_why in BACKFILL_WHY:
        beside = beside_notes(config, with_probe, v, head, readings["history"], now).get("~new") == "beside"
    return {"place": place, "running": len(state["running"]), "beside": beside}


def need(config, entry, pool):
    return min(entry["asked"], pool) if entry.get("asked") else lanes.lane_need(config, entry["lane"], pool)


def service_order(config, queue):
    return sorted(queue, key=lambda e: (not e.get("first"), lanes.PRIO_RANK[lanes.lane_cfg(config, e["lane"])["priority"]], e["seq"]))


def smooth_idle(state, reading, now):
    prev = state.get("cpu_idle")
    if prev is None or now < prev["at"]:
        return reading["idle"]
    a = 1.0 - math.exp(-(now - prev["at"]) / IDLE_TAU_S)
    return prev["idle"] + a * (reading["idle"] - prev["idle"])


def idle_cores(idle):
    return machine.logical_cpus() * idle / 100.0


def busy_cores(idle):
    return machine.logical_cpus() - idle_cores(idle)


def ramping(state, now):
    return [r for r in state["running"] if 0 <= now - r["since_ts"] < RAMP_S]


def free_cores(config, state, idle, now):
    return idle_cores(idle) - config["reserve"] - sum(r["cores"] for r in ramping(state, now))


def ceiling(config, pool):
    return int(knobs.ceiling_factor(config) * pool)


def counted_cores(run):
    peak, used = run.get("cores_peak"), run.get("cores_now")
    if peak is None or used is None or run["cpu_at"] - run["since_ts"] < knobs.CORES_SETTLE_S:
        return run["cores"]
    return min(run["cores"], max(knobs.CORES_FLOOR, knobs.CORES_PEAK_MARGIN * max(peak, used)))


def booked(state):
    return sum(counted_cores(r) for r in state["running"])


def local_running(state):
    return [r for r in state["running"] if not r.get("remote")]


def paced(state, now, tick):
    return 0 <= now - state.get("last_admit_ts", 0) < tick


def disk_blocker(state, entry):
    against = ("first", "disk") if entry.get("disk") else ("disk",) if entry.get("first") else ()
    running = local_running(state)
    around = set(entry.get("parents", ()))
    return next((r for mark in against for r in running if r.get(mark) and not around.intersection(r["pids"])), None)


def turned_away(config, state, entry):
    if lanes.lane_cfg(config, entry["lane"])["door"] == "closed":
        return "door closed"
    if disk_blocker(state, entry):
        return "disk job"
    return None


def blocked_by(config, state, entry, pool, busy=None, level=None, free=None, mem=None):
    away = turned_away(config, state, entry)
    if away:
        return away
    if not local_running(state):
        return None
    if disk.shut(state):
        return "disk"
    cores = need(config, entry, pool)
    if booked(state) + cores > ceiling(config, pool):
        return "ceiling"
    if free is not None and cores * knobs.start_fraction(config) > free:
        return "cores"
    if mem is not None and mem_need(config, entry, cores, mem)[0] > mem.free:
        return "ram"
    limit = knobs.busy_limit(config)
    if limit is not None and busy is not None and busy >= limit:
        return "load"
    if knobs.memory_holds(config, level):
        return "memory"
    return None


def line_head(config, state, pool, busy=None, level=None, free=None, mem=None):
    for pos, e in enumerate(service_order(config, state["queue"]), 1):
        why = blocked_by(config, state, e, pool, busy, level, free, mem)
        if why not in PASSED:
            return e, why, pos
    return None, None, None


def wait_reasons(config, state, pool, busy=None, level=None, free=None, mem=None, outside=None, users=()):
    head, head_why, head_pos = line_head(config, state, pool, busy, level, free, mem)
    out = {}
    for e in service_order(config, state["queue"]):
        cores = need(config, e, pool)
        own = blocked_by(config, state, e, pool, busy, level, free, mem)
        from_outside = None
        if own in PASSED or e is head:
            behind = None
            gb = None if mem is None else mem_need(config, e, cores, mem)[0]
            text = say.wait_text(own, cores, free, busy, knobs.busy_limit(config), level, knobs.start_fraction(config), gb, None if mem is None else mem.free,
                                 state.get("disk"), e, disk_blocker(state, e))
            if own == "cores" and outside is not None and outside >= max(1.0, cores * knobs.start_fraction(config) - free):
                from_outside = outside
                text += "; %s" % say.outside_text(outside, users)
        else:
            behind = head["ticket"]
            text = "behind %s (%s, #%d)" % (head["lane"], behind, head_pos)
        code = own or head_why or "ready"
        out[e["ticket"]] = {"blocked_by": "cores" if code == "ceiling" else code, "reason": text, "behind": behind, "needs": cores,
                            "why": code, "outside": from_outside}
    return out


def mem_needs(config, state, pool, mem):
    return dict((e["ticket"], round(mem_need(config, e, need(config, e, pool), mem)[0], 2)) for e in state["queue"])


def line_place(config, state, entry, pool, busy=None, level=None, free=None, mem=None, outside=None, users=()):
    queue = [q for q in state["queue"] if q["ticket"] != entry["ticket"]] + [entry]
    order = [e for e in service_order(config, queue) if e is entry or not turned_away(config, state, e)]
    ahead = order[:[i for i, e in enumerate(order) if e is entry][0]]
    reasons = wait_reasons(config, dict(state, queue=queue), pool, busy, level, free, mem, outside, users)
    wait = reasons[entry["ticket"]]
    holds = reasons[wait["behind"]] if wait["behind"] else wait
    gb = None if mem is None else mem_need(config, entry, wait["needs"], mem)[0]
    return {"position": len(ahead) + 1, "ahead": ahead, "needs": wait["needs"], "free": free, "wait": wait, "holds": holds, "mem_needs": gb, "users": users}


def peer_blocked_by(peer, cores):
    gate = peer["gate"]
    config = {"lanes": {}, "start_fraction": gate["start_fraction"], "ceiling_factor": gate["ceiling_factor"],
              "load_gate": gate["load_limit"], "memory_gate": gate["memory_limit"]}
    state = {"running": [{"cores": peer["cores_in_use"]}] if peer["running"] else [], "disk": {"shut": gate.get("disk_holding", False)}}
    return blocked_by(config, state, {"lane": "-", "asked": cores}, peer["pool"],
                      100.0 * peer["cores_busy"] / peer["logical_cpus"], gate["memory_level"], peer["cores_free"])
