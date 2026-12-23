import math
import os
import time

from cpuguard import knobs, log, proctable


def job_cores_used(running):
    used = dict((r["ticket"], r.get("cores_now")) for r in running)
    unmeasured = [r for r in running if used[r["ticket"]] is None]
    if not unmeasured:
        return used
    try:
        rows = proctable.parse_ps(proctable.read_ps())
    except Exception as e:
        log.failing("status-cpu", "status: job CPU unread, the process table failed: %s: %s" % (type(e).__name__, e))
        return used
    used.update((r["ticket"], ps_cores(rows, r)) for r in unmeasured)
    return used


def ps_cores(rows, run):
    tree = proctable.held_tree(rows, [run])
    return round(sum(x["cpu"] for x in rows if x["pid"] in tree) / 100.0, 2)


def tree_pids(table, entry):
    kids = {}
    for pid, row in table.items():
        kids.setdefault(row["ppid"], []).append(pid)
    seen = set()
    stack = [p for p in entry["pids"] if p in table]
    while stack:
        p = stack.pop()
        if p not in seen:
            seen.add(p)
            stack.extend(kids.get(p, ()))
    return seen


def parents_first(table, pids):
    def depth(pid):
        seen = set()
        while pid in table and pid not in seen:
            seen.add(pid)
            pid = table[pid]["ppid"]
        return len(seen)

    return sorted(pids, key=depth)


def sample_job(entry, table, prev=None, now=None):
    now = time.time() if now is None else now
    footprint, cpu_ns, unread = 0, 0, []
    for pid in parents_first(table, tree_pids(table, entry)):
        row = proctable.rusage(pid)
        if row is proctable.GONE:
            continue
        if row is None:
            unread.append(pid)
            continue
        footprint += row["footprint"]
        cpu_ns += row["cpu_ns"] + row["child_ns"]
    hidden = hidden_times(unread)
    tops = [p for p in unread if table[p]["ppid"] not in unread]
    cores = None
    before = prev.get("hidden", {}) if prev else None
    if before is not None and hidden is not None and now > prev["t"] and set(prev.get("tops", ())) <= set(unread):
        gain = cpu_ns - prev["cpu_ns"] + sum(ns - before.get(pid, 0) for pid, ns in hidden.items())
        if gain >= 0:
            cores = round(min(gain / 1e9 / (now - prev["t"]), float(os.cpu_count() or 1)), 2)
    return {"mem_now": round(footprint / 1024.0 ** 3, 2), "cores_now": cores, "cpu_ns": cpu_ns, "hidden": hidden, "tops": tops,
            "t": now, "unread": len(unread)}


def hidden_times(pids):
    if not pids:
        return {}
    try:
        return dict((str(pid), ns) for pid, ns in proctable.ps_times(pids).items())
    except Exception as e:
        log.failing("job-cpu-hidden", "cores used: ps time of unreadable pids %s failed, no figure this time: %s: %s" % (sorted(pids), type(e).__name__, e))
        return None


MEM_SAMPLE_EVERY_S = 5.0
MEM_MOVED = 0.05


def due(entry, now):
    return not (0 <= now - entry.get("mem_at", 0) < MEM_SAMPLE_EVERY_S)


def mem_update(entry, sample, now):
    out = {"mem_at": now, "mem_unread": sample["unread"]}
    if sample["unread"] and sample["mem_now"] == 0:
        return out
    gb = sample["mem_now"]
    prev = entry.get("mem_now")
    if prev is None or abs(gb - prev) > MEM_MOVED * max(prev, 0.1):
        out["mem_now"] = gb
    if gb > (entry.get("mem_peak") or 0.0):
        out["mem_peak"] = gb
    return out


def cpu_update(entry, sample):
    if sample["hidden"] is None:
        for key in ("cpu_ns", "cpu_at", "cpu_hidden", "cpu_tops", "cores_now"):
            entry.pop(key, None)
        return
    if sample["cores_now"] is not None:
        entry["cores_peak"] = faded_peak(entry, sample)
    entry["cpu_ns"], entry["cpu_at"] = sample["cpu_ns"], sample["t"]
    entry["cpu_hidden"], entry["cpu_tops"] = sample["hidden"], sample["tops"]
    if sample["cores_now"] is None:
        entry.pop("cores_now", None)
    else:
        entry["cores_now"] = sample["cores_now"]


def faded_peak(entry, sample):
    faded = entry.get("cores_peak", 0.0) * math.exp(-max(0.0, sample["t"] - entry["cpu_at"]) / knobs.CORES_PEAK_TAU_S)
    return round(max(sample["cores_now"], faded), 3)


def cpu_baseline(entry):
    if entry.get("cpu_ns") is None:
        return None
    return {"cpu_ns": entry["cpu_ns"], "t": entry["cpu_at"], "hidden": entry.get("cpu_hidden", {}), "tops": entry.get("cpu_tops", [])}


def measure(state, now):
    todo = [r for r in state["running"] if not r.get("remote") and due(r, now)]
    if not todo:
        return False
    try:
        table = proctable.table()
    except Exception as e:
        log.error("memory sample: the process table failed: %s: %s" % (type(e).__name__, e))
        for r in todo:
            r.pop("cores_now", None)
        return False
    for r in todo:
        sample = sample_job(r, table, prev=cpu_baseline(r), now=now)
        got = mem_update(r, sample, now)
        if got["mem_unread"] and not r.get("mem_unread"):
            log.info("mem ? %s lane=%s: %d process(es) in the tree unreadable; the declared charge still holds the room" % (r["ticket"], r["lane"], got["mem_unread"]))
        r.update(got)
        cpu_update(r, sample)
    return True
