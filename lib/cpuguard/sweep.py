from cpuguard import claim, history, keeper, log, machine, proctable


def take(state, ticket):
    runs = [r for r in state["running"] if r["ticket"] == ticket]
    waits = [q for q in state["queue"] if q["ticket"] == ticket]
    state["running"] = [r for r in state["running"] if r["ticket"] != ticket]
    state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
    return runs, waits


def report(runs, waits, cause, now, note):
    for r in runs:
        log.info("release %s lane=%s held=%.1fs cause=%s" % (r["ticket"], r["lane"], now - r["since_ts"], cause))
        if not r.get("adopted") and not r.get("remote"):
            try:
                history.record(r, now, cause, machine.host_name())
            except OSError as e:
                log.error("history of %s not recorded: %s: %s" % (r["ticket"], type(e).__name__, e))
    for q in waits:
        if note:
            log.info("left line %s lane=%s (never ran)" % (q["ticket"], q["lane"]))


def drop_given_up(state, quiet):
    changed = False
    for ticket, info in claim.given_up().items():
        runs, waits = take(state, ticket)
        changed = changed or bool(runs or waits)
        if not quiet:
            for r in runs:
                keeper.finish(state, r)
            report(runs, waits, info["cause"], info["at"], info["note"])
    return changed


def forget_strays(live):
    for ticket in claim.tickets():
        if ticket not in live:
            claim.forget(ticket)


def reap(state, quiet=False):
    if not quiet:
        forget_strays(set(e["ticket"] for e in state["running"] + state["queue"]))
    changed = drop_given_up(state, quiet)
    alive = proctable.live_pids([p for r in state["running"] for p in r["pids"]] + [p for q in state["queue"] for p in (q["holder"], q["waiter"])])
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
        if q["holder"] not in alive or q["waiter"] not in alive:
            changed = True
            if not quiet:
                log.info("cleanup waiting %s lane=%s: holder %s or waiter %s gone" % (q["ticket"], q["lane"], q["holder"], q["waiter"]))
        elif claim.abandoned(q["ticket"]):
            changed = True
            if not quiet:
                log.info("cleanup waiting %s lane=%s: waiter %s is alive but no longer waits" % (q["ticket"], q["lane"], q["waiter"]))
        else:
            keep.append(q)
    state["queue"] = keep
    if not quiet:
        keeper.sweep(state)
    return changed
