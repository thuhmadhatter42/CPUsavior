import os
import statistics
import subprocess

from cpuguard import errors, knobs, log, proctable


STEP_S = 1.5
STALE_S = 60.0
SAMPLE_S = 300.0
HOUR_S = 3600
HOUR_MIN = 3
KEEP_HOURS = 7 * 24
LEARN_HOURS = 6
LASTING_S = 24 * 3600.0
LET_S = 600.0
UNLEARNED_PER_CPU = 2
LIMIT_TIMES = 3
LIMIT_PLUS = 24
LIMIT_PER_CPU = 1.5
LET_GO_SHARE = 0.8


def waiting():
    fake = os.environ.get("CPU_GUARD_FAKE_DISK_WAIT")
    if fake is not None:
        if fake.startswith("@"):
            with open(fake[1:]) as f:
                fake = f.read().strip()
        if not fake.isdigit():
            raise errors.GuardError("CPU_GUARD_FAKE_DISK_WAIT read %r, not a count" % fake)
        return int(fake)
    try:
        states = proctable.read_states()
    except subprocess.TimeoutExpired as e:
        raise errors.GuardError("ps did not answer within %gs" % e.timeout)
    return sum(1 for s in states if s.startswith("U"))


def blank():
    return {"at": None, "recent": [], "n": None, "normal": None, "limit": 0.0, "holding": False, "since": None, "from": None, "high": 0.0, "calm": None,
            "shut": False, "told": None, "lasting": False, "sampled": None, "hour": None, "hours": []}


def quarter(values):
    return sorted(values)[(len(values) + 3) // 4 - 1]


def figure(samples):
    return None if len(samples) < HOUR_MIN else quarter(samples)


def roll(rec, now):
    this = int(now // HOUR_S)
    hour, hours = rec["hour"], rec["hours"]
    if hour is not None and hour[0] != this:
        hours = hours + [[hour[0], figure(hour[1]), figure(hour[2])]]
        hour = None
    rec["hours"] = [h for h in hours if this - KEEP_HOURS < h[0] < this]
    rec["hour"] = hour or [this, [], []]
    if rec["sampled"] is not None and rec["sampled"] > now:
        rec["sampled"] = None


def learned(rec, cpus):
    figures = [f for f in [h[1] for h in rec["hours"]] + [figure(rec["hour"][1])] if f is not None]
    if len(figures) < LEARN_HOURS:
        return None, float(UNLEARNED_PER_CPU * cpus)
    normal = float(quarter(figures))
    return normal, max(LIMIT_TIMES * normal, normal + LIMIT_PLUS, LIMIT_PER_CPU * cpus)


def over(rec, cpus, held, now):
    rec["normal"], rec["limit"] = learned(rec, cpus)
    floor = rec["normal"] or 0.0
    smoothed = statistics.median(rec["recent"] + [floor] * (3 - len(rec["recent"])))
    if smoothed > rec["limit"]:
        rec["high"], rec["calm"] = now, None
        return True
    if not held or smoothed >= LET_GO_SHARE * rec["limit"]:
        rec["calm"] = None
        return held and now - rec["high"] < LET_S
    if rec["calm"] is None:
        rec["calm"] = now
    return now - rec["calm"] < knobs.disk_calm_s()


def take_as_normal(rec, since):
    first = int(since // HOUR_S)
    rec["hours"] = [[h[0], h[2], None] for h in rec["hours"] if h[0] >= first]
    rec["hour"] = [rec["hour"][0], rec["hour"][2], []]
    rec["lasting"] = True


def judge(prev, count, now, cpus):
    rec = dict(blank(), **(prev or {}))
    if rec["at"] is None or not 0 <= now - rec["at"] <= STALE_S:
        rec.update(recent=[], since=None)
        rec["from"] = None
    if count is None:
        held = rec["since"] is not None
        rec.update(n=None, holding=held, shut=held and now - rec["from"] < LET_S)
        return rec
    if not rec["recent"] or now - rec["at"] >= STEP_S:
        rec["recent"] = (rec["recent"] + [count])[-3:]
        rec["at"] = now
    rec["n"] = count
    roll(rec, now)
    holding = over(rec, cpus, rec["since"] is not None, now)
    if holding and rec["since"] is not None and now - rec["since"] >= LASTING_S:
        take_as_normal(rec, rec["since"])
        rec["since"] = None
        holding = over(rec, cpus, False, now)
    if not holding:
        rec["since"] = rec["from"] = None
    elif rec["since"] is None:
        rec["since"] = rec["from"] = now
    if rec["sampled"] is None or now - rec["sampled"] >= SAMPLE_S:
        rec["hour"][2 if holding or count >= LET_GO_SHARE * rec["limit"] else 1].append(count)
        rec["sampled"] = now
    rec["holding"] = holding
    rec["shut"] = holding and now - rec["from"] < LET_S
    return rec


def figures_text(rec):
    normal = "not learned yet" if rec["normal"] is None else "%g" % rec["normal"]
    return "%s programs waiting on disk, normal %s, limit %g" % ("?" if rec["n"] is None else rec["n"], normal, rec["limit"])


def tell(rec, now):
    if rec["lasting"]:
        rec["lasting"] = False
        log.info("disk: held for %dh unbroken, a lasting change: the new normal is taken (%s)" % (LASTING_S // HOUR_S, figures_text(rec)))
    if rec["told"] == rec["since"]:
        return
    if rec["told"] is not None:
        log.info("disk hold ends: %s, held %.0fm" % (figures_text(rec), max(0.0, now - rec["told"]) / 60))
    if rec["since"] is not None:
        log.info("disk hold starts: %s; new jobs wait, one is let in every %.0fm" % (figures_text(rec), LET_S / 60))
    rec["told"] = rec["since"]


def let_in(rec, now, ticket, lane):
    if not rec or not rec["holding"] or rec["shut"]:
        return None
    rec["from"], rec["shut"] = now, True
    return "disk: let %s lane=%s in after %.0fm of holding (%s)" % (ticket, lane, LET_S / 60, figures_text(rec))


def holding(state):
    return bool((state.get("disk") or {}).get("holding"))


def shut(state):
    return bool((state.get("disk") or {}).get("shut"))


def opens_at(rec):
    return rec["from"] + LET_S if rec and rec["holding"] else None
