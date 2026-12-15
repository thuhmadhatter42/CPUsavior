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
