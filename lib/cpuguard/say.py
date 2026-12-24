import datetime
import errno
import os
import sys

from cpuguard import disk, log, machine


AHEAD_NAMED = 5
REASON_EVERY_S = 30.0


def n_cores(n):
    return "%d core%s" % (n, "" if n == 1 else "s")


def n_gb(gb):
    return "%g GB" % round(gb, 1)


def disk_text(rec):
    normal = "not learned yet" if rec["normal"] is None else "%g" % rec["normal"]
    at = datetime.datetime.fromtimestamp(disk.opens_at(rec)).strftime("%H:%M")
    return "disk: %s programs waiting on disk, normal here %s, waits above %g, one job may go in from %s" % ("?" if rec["n"] is None else rec["n"], normal, rec["limit"], at)


def disk_job_text(entry, other):
    if not entry.get("disk"):
        return "goes first once disk job %s %s ends" % (other["ticket"], other["lane"])
    if other.get("first"):
        why = "%s, goes first" % other["label"][:40] if other["label"] else "goes first"
    else:
        why = "also a disk job"
    return "disk job: waits for %s %s (%s)" % (other["ticket"], other["lane"], why)


def wait_text(why, need, free, busy, limit, level, fraction, mem_need=None, mem_free=None, held=None, entry=None, other=None):
    if why == "disk":
        return disk_text(held)
    if why == "disk job":
        return disk_job_text(entry, other)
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


def idle_text(secs):
    minutes = int(max(0, secs) // 60)
    return "idle for %s, may be waiting for a person or another program" % ("%dm" % minutes if minutes < 60 else fmt_dur(secs))


def outside_text(cores, users=()):
    text = "%.1f cores busy outside the line" % cores
    if users:
        text += ": " + ", ".join("%s %.1f" % (u["name"], u["cores"]) for u in users)
        if cores - sum(u["cores"] for u in users) >= cores / 4.0:
            text += "; the rest is short-lived or system"
    return text


def line_news(shown, place, stays, now):
    spot = (place["position"], [e["ticket"] for e in place["ahead"]])
    why, outside = place["holds"]["why"], place["holds"]["outside"]
    if shown is not None:
        if why == "ready":
            why = shown[1]
        if outside is None and why == shown[1]:
            outside = shown[3]
        if spot == shown[0]:
            moved = outside is not None and (shown[3] is None or abs(outside - shown[3]) >= 1)
            if ((why, stays) == shown[1:3] and not moved) or now - shown[4] < REASON_EVERY_S:
                return None
    return (spot, why, stays, outside, now)


def place_text(place, lead):
    ahead = place["ahead"]
    named = ", ".join("%s %s" % (e["ticket"], e["lane"]) for e in ahead[:AHEAD_NAMED])
    if len(ahead) > AHEAD_NAMED:
        named += ", +%d more" % (len(ahead) - AHEAD_NAMED)
    others = ("%d job%s ahead: %s" % (len(ahead), "" if len(ahead) == 1 else "s", named)) if ahead else "nobody ahead"
    text = "CPU Savior: %s #%d in line for %s (%s)" % (lead, place["position"], n_cores(place["needs"]), others)
    if place["free"] is not None:
        text += "; %.1f free now" % max(0.0, place["free"])
    holds, behind = place["holds"], place["wait"]["behind"]
    if holds["why"] == "cores":
        if holds["outside"] is not None:
            text += "; %s" % outside_text(holds["outside"], place.get("users", ()))
    elif holds["why"] == "disk job":
        text += "; %s" % holds["reason"]
    elif holds["why"] != "ready":
        text += "; %s: %s" % ("the line waits on %s" % behind if behind else "waiting", holds["reason"])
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


_GONE = set()
STREAMS = {"stdout": 1, "stderr": 2}


def put(name, text):
    if name in _GONE:
        return False
    try:
        if getattr(sys, name) is None:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        data = text if isinstance(text, bytes) else text.encode("utf-8", "replace")
        while data:
            data = data[os.write(STREAMS[name], data):]
    except OSError as e:
        _GONE.add(name)
        log.info("%s closed (%s: %s); what would have gone there is dropped" % (name, type(e).__name__, e))
        return False
    return True


class Relay:
    def __init__(self, name):
        self.name = name

    def write(self, data):
        put(self.name, data)

    def flush(self):
        pass


def tell(msg):
    put("stderr", msg)


def out(text):
    return put("stdout", text)
