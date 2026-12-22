import os
import re
import time

from cpuguard import errors, knobs, lanes, log, proctable, say, store


NICE = 10
SAMPLE_S = 0.5
TICK_GAP_MAX = 35
KEEP_LOWERED = 200
TOP_ROWS = 5
SYSTEM_PREFIXES = ("/System/", "/usr/libexec/", "/usr/sbin/", "/Library/Apple/")
PROTECTED_NAMES = frozenset(("Pro Tools", "AvidAudioServer", "coreaudiod", "WindowServer", "Finder", "Dock"))
PROTECTED_PATH = re.compile(r"com\.avid|/Avid[^/]*/")
GUARD_OWN = re.compile(r"cpu-guard|cpuguard|CPU Guard", re.I)
CLASS_NAMES = ("in_line", "agents_outside", "agent_runtime", "j_apps", "system", "other")


def head(row):
    return row["args"].split(" -", 1)[0]


def in_app(row):
    return ".app/Contents/" in head(row)


def orphaned_app(row):
    path = head(row)
    outer, mark, _ = path.rpartition(".app/Contents/")
    own = path.startswith("/") and " /" not in path.partition(".app/Contents/")[0] and ".framework/" not in outer
    return row["ppid"] == 1 and bool(mark) and own


def is_shell(row):
    return row["name"].lstrip("-") in proctable.SHELLS


def chain(by_pid, row):
    cur, hops = row, 0
    while cur is not None and hops < 64:
        yield cur
        cur = by_pid.get(cur["ppid"]) if cur["ppid"] != cur["pid"] else None
        hops += 1


def owners(rows, by_pid):
    owner = {}
    for r in rows:
        for a in chain(by_pid, r):
            if proctable.is_agent_row(a):
                owner[r["pid"]] = a["pid"]
                break
    agent_of = dict((r["sid"], r["pid"]) for r in rows if "sid" in r)
    for r in rows:
        if r["pid"] not in owner and not any(orphaned_app(a) for a in chain(by_pid, r)):
            for a in chain(by_pid, r):
                if a.get("env_sid") in agent_of:
                    owner[r["pid"]] = agent_of[a["env_sid"]]
                    break
    return owner


def mark_sessions(rows, mine):
    owner = owners(rows, dict((r["pid"], r) for r in rows))
    sids = proctable.read_sessions(sorted(set(owner.values())))
    if not sids:
        return rows
    out, failed = [], []
    for r in rows:
        pid = r["pid"]
        if pid in sids:
            r = dict(r, sid=sids[pid])
        elif pid not in owner and r.get("uid", -1) == mine:
            try:
                env_sid = proctable.env_session(pid)
            except errors.GuardError as e:
                env_sid = None
                failed.append(str(e))
            if env_sid:
                r = dict(r, env_sid=env_sid)
        out.append(r)
    if failed:
        log.error("meter: %d process environments could not be read, first: %s" % (len(failed), failed[0]))
    return out


def owner_class(row, by_pid, owner, held, mine):
    if row["pid"] in held:
        return "in_line"
    if row["pid"] in owner:
        return "agent_runtime" if proctable.is_runtime_row(row) else "agents_outside"
    if row.get("uid", -1) == mine and any(in_app(a) or is_shell(a) for a in chain(by_pid, row)):
        return "j_apps"
    if row.get("uid", -1) != mine or head(row).startswith(SYSTEM_PREFIXES):
        return "system"
    return "other"


def classify(rows, mine, held):
    by_pid = dict((r["pid"], r) for r in rows)
    owner = owners(rows, by_pid)
    return dict((r["pid"], owner_class(r, by_pid, owner, held, mine)) for r in rows), owner


def guard_pids(rows, state):
    pending = [{"pids": [q["holder"], q["waiter"]]} for q in state["queue"]]
    return proctable.held_tree(rows, state["running"] + pending)


def is_protected(row, by_pid, guarded):
    if row["pid"] in guarded or not any(proctable.is_agent_row(a) for a in chain(by_pid, row)):
        return True
    return any(a["name"] in PROTECTED_NAMES or PROTECTED_PATH.search(head(a)) or GUARD_OWN.search(a["args"]) for a in chain(by_pid, row))


def measure(rows, mine, read_times=None, sleep=None, clock=time.monotonic):
    read_times = read_times or proctable.cpu_times
    sleep = sleep or time.sleep
    own = [r["pid"] for r in rows if r.get("uid", -1) == mine]
    t0, first = clock(), read_times(own)
    if first:
        sleep(SAMPLE_S)
    t1, second = clock(), read_times(list(first))
    span = t1 - t0
    out = []
    for r in rows:
        pid = r["pid"]
        exact = pid in first and pid in second and span > 0
        cores = max(0.0, (second[pid] - first[pid]) / span) if exact else r["cpu"] / 100.0
        out.append(dict(r, cpu=round(cores * 100, 1), approx=not exact))
    return out


def read_rows(mine):
    uids = proctable.read_uids()
    rows = proctable.parse_ps(proctable.read_ps())
    return mark_sessions(measure([dict(r, uid=uids.get(r["pid"], -1)) for r in rows], mine), mine)


def tally(rows, cls, logical):
    cores = dict((n, 0.0) for n in CLASS_NAMES)
    for r in rows:
        cores[cls[r["pid"]]] += r["cpu"] / 100.0
    total = sum(cores.values())
    scale = logical / total if total > logical else 1.0
    out = dict((n, round(v * scale, 2)) for n, v in cores.items())
    out["idle"] = round(max(0.0, logical - total), 2)
    return {"in_line": out["in_line"], "agents_outside": out["agents_outside"], "agent_runtime": out["agent_runtime"],
            "j_apps": out["j_apps"], "system": out["system"], "other": out["other"], "idle": out["idle"]}


def top_of(rows, cls, name):
    mine = sorted((r for r in rows if cls[r["pid"]] == name and r["cpu"] > 0), key=lambda r: (-r["cpu"], r["pid"]))
    return [{"pid": r["pid"], "comm": r["name"], "cores": round(r["cpu"] / 100.0, 2), "approx": r.get("approx", False)} for r in mine[:TOP_ROWS]]


def fresh(meter, now):
    return meter.get("at") is not None and 0 <= now - meter["at"] <= TICK_GAP_MAX


def hot_since(meter, pids, now):
    if not fresh(meter, now):
        return None
    wanted = set(pids)
    starts = []
    for key, began in meter["streaks"].items():
        pid, _, start = key.partition(":")
        if pid.isdigit() and int(pid) in wanted and (read_identity(int(pid)) or {}).get("start") == start:
            starts.append(began)
    return say.iso_of(min(starts)) if starts else None


def lowered_among(meter, rows_by_pid, pids):
    return [e for e in meter["reniced"] if e["pid"] in pids and rows_by_pid.get(e["pid"], {}).get("name") == e["comm"]]


def current_nice(pid):
    return os.getpriority(os.PRIO_PROCESS, pid)


def set_nice(pid):
    os.setpriority(os.PRIO_PROCESS, pid, NICE)


def read_identity(pid):
    try:
        return proctable.identity(pid)
    except errors.GuardError as e:
        log.error("meter: %s" % e)
        return None


def who_of(apid):
    if apid is None:
        return "unknown agent"
    session = proctable.read_sessions([apid]).get(apid, "?")
    folder = proctable.read_cwds_soft([apid]).get(apid, "")
    return "agent pid %d session %s folder %s lane %s" % (apid, session, folder or "?", lanes.derive_lane(folder) if folder else "?")


def log_with_owner(write, apid, before, after):
    store.after_unlock(lambda: write(before + who_of(apid) + after))


def hot_rows(rows, cls, mine, guarded, threshold, refused):
    by_pid = dict((r["pid"], r) for r in rows)
    hot = {}
    for r in rows:
        pid = r["pid"]
        if cls[pid] != "agents_outside" or r.get("uid", -1) != mine or pid in refused or r.get("approx") or r["cpu"] / 100.0 < threshold:
            continue
        if is_protected(r, by_pid, guarded):
            continue
        try:
            if current_nice(pid) >= NICE:
                continue
        except OSError:
            continue
        hot[pid] = r
    return hot


def blank_meter():
    return {"streaks": {}, "reniced": [], "at": None, "refused": [], "day": "", "count": 0}


def meter_of(state):
    return dict(blank_meter(), **(state.get("meter") or {}))


def today_count(meter, now):
    return meter["count"] if meter["day"] == time.strftime("%Y-%m-%d", time.localtime(now)) else 0


def tick(rows, config, state, now, mine, logical, dry_run=False):
    cfg = dict(knobs.RENICE_DEFAULT, **config.get("renice", {}))
    meter = meter_of(state)
    held = proctable.held_tree(rows, state["running"])
    cls, owner = classify(rows, mine, held)
    live = set(r["pid"] for r in rows)
    refused = [p for p in meter["refused"] if p in live]
    guarded = guard_pids(rows, state)
    hot = hot_rows(rows, cls, mine, guarded, cfg["cores"], set(refused)) if cfg["mode"] == "on" else {}
    idents = {}
    for pid in sorted(hot):
        ident = read_identity(pid)
        if ident is None:
            del hot[pid]
        else:
            idents[pid] = ident
    keys = dict((pid, "%d:%s" % (pid, idents[pid]["start"])) for pid in hot)
    prior = meter["streaks"] if fresh(meter, now) else {}
    streaks = dict((keys[pid], prior.get(keys[pid], now)) for pid in hot)
    lowered, would = [], []
    for pid in sorted(hot):
        key = keys[pid]
        if now - streaks[key] < cfg["after_s"]:
            continue
        entry = {"pid": pid, "comm": hot[pid]["name"], "at": say.now_iso()}
        if dry_run:
            would.append(entry)
            continue
        why = "%.2f cores for %ds, limit %.2f cores for %ds" % (hot[pid]["cpu"] / 100.0, now - streaks[key], cfg["cores"], cfg["after_s"])
        apid = owner.get(pid)
        again = read_identity(pid)
        if again != idents[pid]:
            log.info("meter: skipped pid %d (%s), it is no longer the process seen hot: was %s, now %s" % (pid, hot[pid]["name"], idents[pid], again))
            streaks.pop(key)
            continue
        try:
            set_nice(pid)
        except ProcessLookupError:
            streaks.pop(key)
            continue
        except OSError as e:
            log_with_owner(log.error, apid, "meter: could not lower pid %d (%s) of " % (pid, hot[pid]["name"]), ", hot %s: %s" % (why, e))
            refused.append(pid)
            streaks.pop(key)
            continue
        log_with_owner(log.info, apid, "meter: lowered pid %d (%s) to nice %d, spawned by " % (pid, hot[pid]["name"], NICE), ", hot %s" % why)
        lowered.append(entry)
        streaks.pop(key)
    by_pid = dict((r["pid"], r) for r in rows)
    kept = [e for e in meter["reniced"] if by_pid.get(e["pid"], {}).get("name") == e["comm"]]
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    new = {"streaks": streaks, "reniced": (kept + lowered)[-KEEP_LOWERED:], "at": now, "refused": refused,
           "day": day, "count": today_count(meter, now) + len(lowered)}
    seen = [{"pid": p, "comm": hot[p]["name"], "cores": round(hot[p]["cpu"] / 100.0, 2), "since": say.iso_of(streaks[keys[p]])} for p in sorted(hot) if keys[p] in streaks]
    return {"meter": new, "today": new["count"], "lowered": lowered, "would_lower": would, "hot": seen, "classes": tally(rows, cls, logical)}


def report(result, config, dry_run):
    mode = dict(knobs.RENICE_DEFAULT, **config.get("renice", {}))["mode"]
    return {"at": say.now_iso(), "renice": mode, "dry_run": dry_run, "reniced_today": result["today"], "lowered": result["lowered"],
            "would_lower": result["would_lower"], "hot": result["hot"], "classes": result["classes"]}
