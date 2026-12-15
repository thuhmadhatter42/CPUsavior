from cpuguard import keeper, log, proctable


def reap(state, quiet=False):
    alive = proctable.live_pids([p for r in state["running"] for p in r["pids"]] + [p for q in state["queue"] for p in (q["holder"], q["waiter"])])
    changed = False
    keep = []
    for r in state["running"]:
        pids = r["pids"]
        verdict = keeper.settle(state, r, quiet) if r.get("keeper") else "unknown"
        if verdict == "unknown":
            verdict = "keep" if any(p in alive for p in pids) else "drop"
            if verdict == "drop" and not quiet:
                log.info("cleanup running %s lane=%s: holder gone (pids %s)" % (r["ticket"], r["lane"], pids))
        if verdict == "respawned":
            changed = True
        if verdict == "drop":
            changed = True
            if not quiet:
                keeper.finish(state, r)
        else:
            keep.append(r)
    state["running"] = keep
    keep = []
    for q in state["queue"]:
        if q["holder"] in alive and q["waiter"] in alive:
            keep.append(q)
        else:
            changed = True
            if not quiet:
                log.info("cleanup waiting %s lane=%s: holder %s or waiter %s gone" % (q["ticket"], q["lane"], q["holder"], q["waiter"]))
    state["queue"] = keep
    if not quiet:
        keeper.sweep(state)
    return changed
