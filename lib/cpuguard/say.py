import datetime
import sys

from cpuguard import log, machine


AHEAD_NAMED = 5


def n_cores(n):
    return "%d core%s" % (n, "" if n == 1 else "s")


def n_gb(gb):
    return "%g GB" % round(gb, 1)


def wait_text(why, need, free, busy, limit, level, fraction, mem_need=None, mem_free=None):
    if why == "ceiling":
        return "ceiling reached, needs %s" % n_cores(need)
    if why == "cores":
        return "%.1f free, needs %g to start (%s)" % (max(0.0, free), round(need * fraction, 1), n_cores(need))
    if why == "ram":
        return "RAM: %.1f GB free for jobs, needs %s" % (max(0.0, mem_free), n_gb(mem_need))
    if why == "load":
        return "CPU %.0f%% busy, the load gate waits at %g%%" % (busy, limit)
    if why == "memory":
        return "memory pressure %s" % machine.MEMORY_LEVELS[level]
    return why or "ready"


def place_text(place, lead):
    ahead = place["ahead"]
    named = ", ".join("%s %s" % (e["ticket"], e["lane"]) for e in ahead[:AHEAD_NAMED])
    if len(ahead) > AHEAD_NAMED:
        named += ", +%d more" % (len(ahead) - AHEAD_NAMED)
    others = ("%d job%s ahead: %s" % (len(ahead), "" if len(ahead) == 1 else "s", named)) if ahead else "nobody ahead"
    text = "CPU Savior: %s #%d in line for %s (%s)" % (lead, place["position"], n_cores(place["needs"]), others)
    if place["free"] is not None:
        text += "; %.1f free now" % max(0.0, place["free"])
    w = place["wait"]
    if w["behind"] is None and w["blocked_by"] in ("load", "memory", "door closed"):
        text += "; waiting: %s" % w["reason"]
    return text


def admit_text(ticket, lane, cores, how, waited_s):
    lead = "you're in beside the line (backfill), %s" if how == "backfill" else "you're in — %s"
    return ("CPU Savior: " + lead + ", lane %s, %s, waited %s.\n") % (ticket, lane, n_cores(cores), fmt_dur(waited_s))


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def iso_of(epoch):
    return datetime.datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


def fmt_dur(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return "%ds" % sec
    if sec < 3600:
        return "%dm%02ds" % (sec // 60, sec % 60)
    return "%dh%02dm" % (sec // 3600, (sec % 3600) // 60)


_TOLD = {"closed": False}


def tell(msg):
    if _TOLD["closed"]:
        return
    try:
        sys.stderr.write(msg)
        sys.stderr.flush()
    except OSError as e:
        _TOLD["closed"] = True
        log.info("stderr closed (%s: %s); still in line, the job stays gated" % (type(e).__name__, e))
