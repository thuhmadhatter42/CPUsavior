import collections
import math
import time

from cpuguard import knobs, lanes, machine, say, store, sweep


RAMP_S = 30
IDLE_TAU_S = 6.0


class View(collections.namedtuple("View", "pool booked ceiling cores_free idle running busy level mem_free_gb")):
    def take(self, cores):
        return self._replace(booked=self.booked + cores, cores_free=self.cores_free - cores, running=self.running + 1)

    def give(self, run):
        return self._replace(booked=self.booked - run["cores"], cores_free=self.cores_free + run["cores"], running=self.running - 1)


Decision = collections.namedtuple("Decision", "admit how head head_why places view")


def view(config, state, readings, now):
    pool = knobs.pool_size(config)
    idle = smooth_idle(state, readings["cpu"], now)
    return View(pool=pool, booked=booked(state), ceiling=ceiling(config, pool), cores_free=free_cores(config, state, idle, now), idle=idle,
                running=len(local_running(state)), busy=machine.cpu_busy(readings["cpu"]), level=readings["level"], mem_free_gb=None)


def decide(config, state, readings, ticket):
    now = readings["now"]
    v = view(config, state, readings, now)
    head, head_why, _ = line_head(config, state, v.pool, v.busy, v.level, v.cores_free)
    mine = [q for q in state["queue"] if q["ticket"] == ticket][0]
    go = head is not None and head_why is None and head["ticket"] == ticket and not paced(state, now, readings["tick"])
    place = line_place(config, state, mine, v.pool, v.busy, v.level, v.cores_free)
    return Decision(admit=ticket if go else None, how="head" if go else None, head=head, head_why=head_why, places={ticket: place}, view=v)


def preview(lane):
    config = store.load_config(heal=False)
    state = store.load_state(heal=False)
    sweep.reap(state, quiet=True)
    pool = knobs.pool_size(config)
    reading = machine.cpu_reading()
    now = time.time()
    free = free_cores(config, state, smooth_idle(state, reading, now), now)
    probe = {"ticket": "~new", "seq": 10 ** 12, "lane": lane}
    place = line_place(config, state, probe, pool, machine.cpu_busy(reading), knobs.gate_memory(config), free)
    return {"place": place, "running": len(state["running"])}


def need(config, entry, pool):
    return min(entry["asked"], pool) if entry.get("asked") else lanes.lane_need(config, entry["lane"], pool)


def service_order(config, queue):
    return sorted(queue, key=lambda e: (lanes.PRIO_RANK[lanes.lane_cfg(config, e["lane"])["priority"]], e["seq"]))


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


def booked(state):
    return sum(r["cores"] for r in state["running"])


def local_running(state):
    return [r for r in state["running"] if not r.get("remote")]


def paced(state, now, tick):
    return 0 <= now - state.get("last_admit_ts", 0) < tick


def blocked_by(config, state, entry, pool, busy=None, level=None, free=None):
    if lanes.lane_cfg(config, entry["lane"])["door"] == "closed":
        return "door closed"
    if not local_running(state):
        return None
    cores = need(config, entry, pool)
    if booked(state) + cores > ceiling(config, pool):
        return "ceiling"
    if free is not None and cores * knobs.start_fraction(config) > free:
        return "cores"
    limit = knobs.busy_limit(config)
    if limit is not None and busy is not None and busy >= limit:
        return "load"
    if knobs.memory_holds(config, level):
        return "memory"
    return None


def line_head(config, state, pool, busy=None, level=None, free=None):
    for pos, e in enumerate(service_order(config, state["queue"]), 1):
        why = blocked_by(config, state, e, pool, busy, level, free)
        if why != "door closed":
            return e, why, pos
    return None, None, None


def wait_reasons(config, state, pool, busy=None, level=None, free=None):
    head, head_why, head_pos = line_head(config, state, pool, busy, level, free)
    out = {}
    for e in service_order(config, state["queue"]):
        cores = need(config, e, pool)
        own = blocked_by(config, state, e, pool, busy, level, free)
        if own == "door closed" or e is head:
            behind = None
            text = say.wait_text(own, cores, free, busy, knobs.busy_limit(config), level, knobs.start_fraction(config))
        else:
            behind = head["ticket"]
            text = "behind %s (%s, #%d)" % (head["lane"], behind, head_pos)
        code = own or head_why or "ready"
        out[e["ticket"]] = {"blocked_by": "cores" if code == "ceiling" else code, "reason": text, "behind": behind, "needs": cores}
    return out


def line_place(config, state, entry, pool, busy=None, level=None, free=None):
    queue = [q for q in state["queue"] if q["ticket"] != entry["ticket"]] + [entry]
    order = [e for e in service_order(config, queue) if e is entry or lanes.lane_cfg(config, e["lane"])["door"] != "closed"]
    ahead = order[:[i for i, e in enumerate(order) if e is entry][0]]
    wait = wait_reasons(config, dict(state, queue=queue), pool, busy, level, free)[entry["ticket"]]
    return {"position": len(ahead) + 1, "ahead": ahead, "needs": wait["needs"], "free": free, "wait": wait}


def peer_blocked_by(peer, cores):
    gate = peer["gate"]
    config = {"lanes": {}, "start_fraction": gate["start_fraction"], "ceiling_factor": gate["ceiling_factor"],
              "load_gate": gate["load_limit"], "memory_gate": gate["memory_limit"]}
    state = {"running": [{"cores": peer["cores_in_use"]}] if peer["running"] else []}
    return blocked_by(config, state, {"lane": "-", "asked": cores}, peer["pool"],
                      100.0 * peer["cores_busy"] / peer["logical_cpus"], gate["memory_level"], peer["cores_free"])
