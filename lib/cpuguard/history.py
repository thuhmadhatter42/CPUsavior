import json
import os
import time

from cpuguard import home, knobs, log, store, usage


NAME = "history.jsonl"
KEEP_PER_KEY = 50
COMPACT_AT_LINES = 2000
MIN_RUNS_TIME = 5
MIN_RUNS_MEM = 3
OPTIONAL_NUMBERS = ("mem_peak", "mem_peak_s", "mem_need", "cores", "waited_s", "delayed_head_s")


def key_of(lane, kind):
    return "%s|%s" % (lane, kind or "")


def row_ok(r):
    if not isinstance(r, dict) or not isinstance(r.get("lane"), str):
        return False
    if not store.is_number(r.get("wall_s")) or not store.is_number(r.get("end_ts")):
        return False
    for key in OPTIONAL_NUMBERS:
        if r.get(key) is not None and not store.is_number(r[key]):
            return False
    return True


def entry_row(entry, now, cause, host):
    wall = now - entry["since_ts"]
    return {"lane": entry["lane"], "kind": entry.get("kind"), "host": host, "cores": entry["cores"], "mem_need": entry.get("mem_need"),
            "mem_peak": entry.get("mem_peak"), "mem_peak_s": usage.peak_second(entry), "wall_s": round(wall, 2), "waited_s": entry.get("waited"), "how": entry.get("how"), "cause": cause,
            "end_ts": now, "delayed_head_s": entry.get("delayed_s", 0)}


def path():
    return home.path_of(NAME)


def load():
    p = path()
    try:
        with open(p) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        log.error("history.jsonl is unreadable (%s: %s); backfill uses the extra-room rule only" % (type(e).__name__, e))
        return []
    rows = []
    try:
        for line in lines:
            if line.strip():
                r = json.loads(line)
                if not row_ok(r):
                    raise ValueError("row %r" % line[:80])
                rows.append(r)
    except ValueError as e:
        aside = "%s.corrupt-%s" % (p, time.strftime("%Y%m%d-%H%M%S"))
        try:
            os.replace(p, aside)
        except OSError:
            aside = "(could not move aside)"
        log.error("history.jsonl is corrupt (%s); moved to %s, backfill uses the extra-room rule only" % (e, aside))
        return []
    return rows


def write_all(rows):
    tmp = "%s.tmp.%d" % (path(), os.getpid())
    with open(tmp, "w") as f:
        for r in rows:
            f.write(json.dumps(r, allow_nan=False) + "\n")
    os.replace(tmp, path())


def trim(rows):
    seen = {}
    keep = []
    for r in reversed(rows):
        k = key_of(r["lane"], r.get("kind"))
        seen[k] = seen.get(k, 0) + 1
        if seen[k] <= KEEP_PER_KEY:
            keep.append(r)
    keep.reverse()
    return keep


def record(entry, now, cause, host):
    row = entry_row(entry, now, cause, host)
    with open(path(), "a") as f:
        f.write(json.dumps(row, allow_nan=False) + "\n")
    with open(path()) as f:
        n = sum(1 for _ in f)
    if n > COMPACT_AT_LINES:
        write_all(trim(load()))
    return row


def runs_of(rows, lane, kind):
    return [r for r in rows if r["lane"] == lane and (r.get("kind") or None) == (kind or None)]


def percentile(values, q):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def estimates(rows, lane, kind):
    runs = [r["wall_s"] for r in runs_of(rows, lane, kind) if r.get("cause") == "exited"]
    if len(runs) < MIN_RUNS_TIME:
        return None
    return {"low": percentile(runs, 0.25), "mid": percentile(runs, 0.5), "high": 1.25 * percentile(runs, 0.95)}


def learned(rows, field):
    keys = {}
    for r in rows:
        peak, value = r.get("mem_peak"), r.get(field)
        if r.get("cause") == "exited" and store.is_number(peak) and peak > 0 and store.is_number(value) and value >= 0:
            keys.setdefault(key_of(r["lane"], r.get("kind")), []).append(value)
    return dict((k, round(percentile(v, 0.9) * knobs.MEM_PEAK_MARGIN, 3)) for k, v in keys.items() if len(v) >= MIN_RUNS_MEM)


def learned_mem(rows):
    return learned(rows, "mem_peak")


def learned_peak_s(rows):
    return learned(rows, "mem_peak_s")
