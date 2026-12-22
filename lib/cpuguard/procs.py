import os
import time

from cpuguard import lanes, machine, meter, proctable, rules, say, slots, store


TOP_GROUPS = 5
OTHER_ROWS = 8
CLASSIFY_PER_GROUP = 12
SCHEMA = 2


def tilde(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


PROC_KIND = {"browser": "browser", "custom": "custom"}


def classify_proc(door, row, rules):
    _, hits = door.analyze(row["args"], rules)
    if hits:
        hit = hits[0][1]
        return PROC_KIND.get(hit.kind, "build"), hit.gate_rule()
    r = door.custom_rule(row["name"], row["args"], rules)
    if r is not None:
        return "custom", door.gate_rule_name("custom", r)
    return None, None


def build_procs(rows, cwds, running, rules, logical, load, lane_for, door, census, at=None):
    by_pid = dict((r["pid"], r) for r in rows)
    gated = proctable.held_tree(rows, running)
    cls, owner = meter.classify(rows, census["mine"], gated)
    agents = set(owner.values())
    members = dict((a, []) for a in agents)
    for r in rows:
        if r["pid"] in owner:
            members[owner[r["pid"]]].append(r)
    out_agents = []
    for apid, mem in members.items():
        folder = cwds.get(apid, "")
        gcpu = sum(m["cpu"] for m in mem if m["pid"] in gated)
        ucpu = sum(m["cpu"] for m in mem if m["pid"] not in gated)
        groups = {}
        for m in mem:
            if m["pid"] not in gated:
                groups.setdefault((m["name"], proctable.is_runtime_row(m)), []).append(m)
        top = []
        for (name, runtime), g in groups.items():
            g.sort(key=lambda m: (-m["cpu"], -m["rss_kb"]))
            kind = rule = None
            if runtime:
                kind = "agent-runtime"
            else:
                for m in g[:CLASSIFY_PER_GROUP]:
                    kind, rule = classify_proc(door, m, rules)
                    if rule:
                        break
            top.append({"pid": g[0]["pid"], "comm": name, "count": len(g), "cpu": round(sum(m["cpu"] for m in g), 1),
                        "rss_mb": int(sum(m["rss_kb"] for m in g) / 1024), "kind": kind, "gate_rule": rule})
        top.sort(key=lambda t: (-t["cpu"], -t["rss_mb"]))
        out_agents.append({"claude_pid": apid, "folder": tilde(folder) if folder else "", "lane": lane_for(folder) if folder else "",
                           "cpu": round(gcpu + ucpu, 1), "rss_mb": int(sum(m["rss_kb"] for m in mem) / 1024), "procs": len(mem),
                           "gated_cpu": round(gcpu, 1), "ungated_cpu": round(ucpu, 1), "top": top[:TOP_GROUPS],
                           "session": census["sessions"].get(apid, ""), "outside_cores": round(ucpu / 100.0, 2),
                           "hot_since": meter.hot_since(census["meter"], [m["pid"] for m in mem], census["now"]),
                           "reniced": meter.lowered_among(census["meter"], by_pid, set(m["pid"] for m in mem))})
    out_agents.sort(key=lambda a: (-a["cpu"], a["claude_pid"]))
    others = sorted((r for r in rows if r["pid"] not in owner and r["cpu"] > 0), key=lambda r: (-r["cpu"], -r["rss_kb"]))
    return {"at": at or say.now_iso(), "logical_cpus": logical, "load": load, "agents": out_agents,
            "other": [{"pid": r["pid"], "comm": r["name"], "cpu": round(r["cpu"], 1), "rss_mb": int(r["rss_kb"] / 1024)}
                      for r in others[:OTHER_ROWS]],
            "schema": SCHEMA, "classes": meter.tally(rows, cls, logical),
            "system_top": meter.top_of(rows, cls, "system"), "j_apps_top": meter.top_of(rows, cls, "j_apps")}


def collect_procs():
    mine = os.getuid()
    rows = meter.read_rows(mine)
    agent_pids = [r["pid"] for r in rows if proctable.is_agent_row(r)]
    cwds = proctable.read_cwds_soft(agent_pids)
    state = store.load_state(heal=False)
    slots.reap(state, quiet=True)
    custom = rules.config_rules(store.load_config(heal=False))
    census = {"mine": mine, "sessions": proctable.read_sessions(agent_pids), "meter": meter.meter_of(state), "now": time.time()}
    return build_procs(rows, cwds, state["running"], custom, machine.logical_cpus(), [round(x, 2) for x in machine.load_avg()],
                       lanes.derive_lane, rules.load_door(), census)
