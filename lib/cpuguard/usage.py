import time

from cpuguard import log, proctable


def job_cores_used(running):
    if not running:
        return {}
    try:
        rows = proctable.parse_ps(proctable.read_ps())
    except Exception as e:
        log.error("status: job CPU unread, the process table failed: %s: %s" % (type(e).__name__, e))
        return dict((r["ticket"], None) for r in running)
    return dict((r["ticket"], round(sum(x["cpu"] for x in rows if x["pid"] in proctable.held_tree(rows, [r])) / 100.0, 2)) for r in running)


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


def sample_job(entry, table, prev=None, now=None):
    now = time.time() if now is None else now
    footprint, cpu_ns, unread = 0, 0, 0
    for pid in tree_pids(table, entry):
        row = proctable.rusage(pid)
        if row is None:
            unread += 1
            continue
        footprint += row["footprint"]
        cpu_ns += row["cpu_ns"]
    cores = None
    if prev and now > prev["t"] and cpu_ns >= prev["cpu_ns"]:
        cores = round((cpu_ns - prev["cpu_ns"]) / 1e9 / (now - prev["t"]), 2)
    return {"mem_now": round(footprint / 1024.0 ** 3, 2), "cores_now": cores, "cpu_ns": cpu_ns, "t": now, "unread": unread}
