import contextlib
import errno
import fcntl
import json
import math
import os
import time

from cpuguard import errors, home, knobs, lanes, log


_HELD = []
_AFTER = []


def after_unlock(action):
    if _HELD:
        _AFTER.append(action)
    else:
        action()


def _run_deferred():
    while _AFTER and not _HELD:
        action = _AFTER.pop(0)
        try:
            action()
        except Exception as e:
            log.error("work put off until the store lock was free failed: %s: %s" % (type(e).__name__, e))


@contextlib.contextmanager
def locked(timeout=10.0, name="lock"):
    os.makedirs(os.path.dirname(home.path_of(name)), exist_ok=True)
    fd = os.open(home.path_of(name), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.time() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (IOError, OSError) as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                    raise
                if time.time() > deadline:
                    raise errors.Busy("%s busy for %.0fs" % (name, timeout))
                time.sleep(0.02)
        if name != "lock":
            yield
            return
        _HELD.append(fd)
        try:
            yield
        finally:
            _HELD.remove(fd)
    finally:
        os.close(fd)
        _run_deferred()


def atomic_write(path, obj):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=1, allow_nan=False)
            f.write("\n")
            f.flush()
        os.replace(tmp, path)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        log.error("refused to write %s: %s: %s" % (os.path.basename(path), type(e).__name__, e))
        raise


def default_config():
    return {"version": 1, "pool": None, "reserve": knobs.RESERVE_DEFAULT, "load_gate": None, "memory_gate": knobs.MEMORY_GATE_DEFAULT, "start_fraction": knobs.START_FRACTION_DEFAULT, "ceiling_factor": knobs.CEILING_FACTOR_DEFAULT, "lanes": {}, "rules": [], "rule_seq": 0,
            "mem_reserve_gb": knobs.MEM_RESERVE_DEFAULT, "backfill": knobs.BACKFILL_DEFAULT, "renice": dict(knobs.RENICE_DEFAULT), "links": {}, "link": dict(knobs.LINK_DEFAULT)}


def default_state():
    return {"version": 1, "seq": 0, "running": [], "queue": [], "cpu_idle": None, "last_admit_ts": 0, "disk": None,
            "mem_avail": None, "backfill_delay": None, "head_ready": None, "backfill_strikes": {}, "meter": {"streaks": {}, "reniced": []}}


def _is_count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def is_percent(v):
    return is_number(v) and 1 <= v <= 100


def in_range(v, lo_hi):
    return is_number(v) and lo_hi[0] <= v <= lo_hi[1]


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_gb(v):
    return is_number(v) and v >= 0


def _is_text(v):
    return isinstance(v, str) and v != ""


def _one_of(*values):
    return lambda v: isinstance(v, str) and v in values


def _nullable(check):
    return lambda v: v is None or check(v)


def _list_of(check):
    return lambda v: isinstance(v, list) and all(check(x) for x in v)


def _object_of(**checks):
    return lambda v: isinstance(v, dict) and all(k not in v or check(v[k]) for k, check in checks.items())


def _map_of(check):
    return lambda v: isinstance(v, dict) and all(isinstance(k, str) and check(x) for k, x in v.items())


def _is_fraction(v):
    return in_range(v, knobs.START_FRACTION_RANGE)


def _is_window(v):
    return (isinstance(v, dict) and is_number(v.get("from")) and is_number(v.get("at")) and isinstance(v.get("high"), list) and bool(v["high"])
            and all(isinstance(p, list) and len(p) == 2 and is_number(p[0]) and _is_gb(p[1]) for p in v["high"]))


def _is_hour(v):
    return (isinstance(v, list) and len(v) == 3 and isinstance(v[0], int) and _list_of(_is_gb)(v[1]) and _list_of(_is_gb)(v[2]))


def _is_past_hour(v):
    return isinstance(v, list) and len(v) == 3 and isinstance(v[0], int) and all(_nullable(_is_gb)(x) for x in v[1:])


_is_time = _nullable(is_number)
_is_flag = lambda v: isinstance(v, bool)


_is_disk = _object_of(**{"at": _is_time, "recent": _list_of(_is_gb), "n": _nullable(_is_gb), "normal": _nullable(_is_gb), "limit": _is_gb,
                         "holding": _is_flag, "since": _is_time, "from": _is_time, "high": is_number, "calm": _is_time, "shut": _is_flag, "told": _is_time, "lasting": _is_flag,
                         "sampled": _is_time, "hour": _nullable(_is_hour), "hours": _list_of(_is_past_hour)})


MEM_SOURCES = ("asked", "lane", "learned", "default")
HOWS = ("head", "backfill", "peer")
KEEPER_MODES = ("event", "polling")
ROUTES = ("local", "auto")
REMOTE_PHASES = ("copying", "running", "returning", "cleaning", "lost")
_CONFIG_OPTIONAL = {
    "mem_reserve_gb": _nullable(_is_gb),
    "backfill": _one_of(*knobs.BACKFILL_MODES),
    "renice": _object_of(mode=_one_of("on", "off"), cores=lambda v: is_number(v) and v > 0, after_s=_is_gb),
    "link": _object_of(enabled=lambda v: isinstance(v, bool), default=lambda v: isinstance(v, bool), cap_pct=lambda v: is_number(v) and 0 < v <= knobs.LINK_CAP_MAX),
    "links": _map_of(_object_of(host=_is_text, enabled=lambda v: isinstance(v, bool), offer=_is_text)),
}


_LANE_OPTIONAL = {
    "mem_gb": _nullable(lambda v: is_number(v) and v > 0),
    "offload": _one_of(*lanes.OFFLOAD_MODES),
    "offload_return": _list_of(_is_text),
    "sofia": _one_of(*lanes.SOFIA_MODES),
}


def _check_config(c):
    if not isinstance(c, dict):
        raise ValueError("config shape")
    if c.get("pool") is not None and not _is_count(c["pool"]):
        raise ValueError("pool %r" % (c["pool"],))
    rs = c.get("reserve", knobs.RESERVE_DEFAULT)
    if not (isinstance(rs, int) and not isinstance(rs, bool) and rs >= 0):
        raise ValueError("reserve %r" % (rs,))
    gate = c.get("load_gate")
    if gate is not None and gate != "auto" and not is_percent(gate):
        raise ValueError("load_gate %r" % (gate,))
    if not _is_fraction(c.get("start_fraction", knobs.START_FRACTION_DEFAULT)):
        raise ValueError("start_fraction %r" % (c["start_fraction"],))
    if not in_range(c.get("ceiling_factor", knobs.CEILING_FACTOR_DEFAULT), knobs.CEILING_FACTOR_RANGE):
        raise ValueError("ceiling_factor %r" % (c["ceiling_factor"],))
    if c.get("memory_gate", knobs.MEMORY_GATE_DEFAULT) not in knobs.MEMORY_GATES:
        raise ValueError("memory_gate %r" % (c["memory_gate"],))
    if not isinstance(c.get("lanes", {}), dict):
        raise ValueError("lanes is not an object")
    for k, v in c.get("lanes", {}).items():
        if not isinstance(v, dict):
            raise ValueError("lane %r not an object" % k)
        if "cores" in v and not _is_count(v["cores"]):
            raise ValueError("lane %r cores %r" % (k, v["cores"]))
        if "priority" in v and v["priority"] not in lanes.PRIORITIES:
            raise ValueError("lane %r priority %r" % (k, v["priority"]))
        if "door" in v and v["door"] not in lanes.DOORS:
            raise ValueError("lane %r door %r" % (k, v["door"]))
        for key, ok in _LANE_OPTIONAL.items():
            if key in v and not ok(v[key]):
                raise ValueError("lane %r %s %r" % (k, key, v[key]))
    if not isinstance(c.get("rules", []), list):
        raise ValueError("rules is not a list")
    seq = c.get("rule_seq", 0)
    if not (isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0):
        raise ValueError("rule_seq %r" % (seq,))
    for key, ok in _CONFIG_OPTIONAL.items():
        if key in c and not ok(c[key]):
            raise ValueError("%s %r" % (key, c[key]))
    return c


def is_pid(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 1


_ENTRY = {"ticket": str, "lane": str, "who": str, "label": str, "since": str, "seq": int}
_FIELDS = {"running": dict(_ENTRY, cores=int, pids=list), "queue": dict(_ENTRY, holder=int, waiter=int)}
_STATE_OPTIONAL = {
    "disk": _nullable(_is_disk),
    "mem_avail": _nullable(_object_of(gb=_is_gb, at=is_number)),
    "backfill_delay": _nullable(_object_of(head=_is_text, since=is_number)),
    "head_ready": _nullable(_object_of(ticket=_is_text, since=is_number, told=lambda v: isinstance(v, bool))),
    "backfill_strikes": _map_of(lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0),
    "keepers_lost": _object_of(day=_is_text, n=_is_count),
    "slot_leaks": _object_of(day=_is_text, n=_is_count),
    "meter": _object_of(streaks=_map_of(is_number), reniced=_list_of(lambda v: isinstance(v, dict)), at=_nullable(is_number), refused=_list_of(is_pid), day=lambda v: isinstance(v, str), count=lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0),
}


_ENTRY_OPTIONAL = {
    "running": {
        "kind": _nullable(_is_text),
        "mem_need": _is_gb,
        "mem_source": _one_of(*MEM_SOURCES),
        "mem_now": _is_gb,
        "mem_peak": _is_gb,
        "mem_peak_s": _is_gb,
        "mem_peak_s_gb": _is_gb,
        "mem_stale": lambda v: isinstance(v, bool),
        "mem_peak_by_s": _is_gb,
        "mem_jumped": lambda v: isinstance(v, bool),
        "mem_window": _nullable(_is_window),
        "how": _one_of(*HOWS),
        "keeper": _object_of(pid=lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 1, lock=_is_text, fifo=_nullable(_is_text), mode=_one_of(*KEEPER_MODES), why=_nullable(_is_text)),
        "host": _is_text,
        "fifo_before": _is_text,
        "remote": _object_of(transfer_s=_is_gb, run_s=_is_gb, peer=_is_text, mem_gb=_is_gb, mem_source=_one_of(*MEM_SOURCES), cores=lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0, phase=_one_of(*REMOTE_PHASES), tmp=_nullable(_is_text), rc=_nullable(lambda v: isinstance(v, int) and not isinstance(v, bool))),
        "est_end": _nullable(is_number),
        "mem_at": is_number,
        "cpu_ns": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0,
        "cpu_at": is_number,
        "cpu_hidden": _map_of(is_number),
        "cpu_tops": _list_of(lambda v: isinstance(v, int) and not isinstance(v, bool)),
        "cores_now": _is_gb,
        "cores_peak": _is_gb,
        "quiet": lambda v: isinstance(v, dict) and _is_gb(v.get("secs")) and is_number(v.get("at")),
        "mem_unread": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0,
        "rule": _one_of("a", "b"),
        "struck": lambda v: isinstance(v, bool),
        "delayed_s": _is_gb,
        "disk": _is_flag,
        "first": _is_flag,
    },
    "queue": {
        "offload": _is_text,
        "kind": _nullable(_is_text),
        "mem_asked": _nullable(lambda v: is_number(v) and v > 0),
        "route": _one_of(*ROUTES),
        "returns": _list_of(_is_text),
        "disk": _is_flag,
        "first": _is_flag,
        "parents": _list_of(is_pid),
    },
}

def _check_state(s):
    if not isinstance(s, dict) or not isinstance(s.get("running", []), list) or not isinstance(s.get("queue", []), list):
        raise ValueError("state shape")
    if not isinstance(s.get("seq", 0), int) or isinstance(s.get("seq", 0), bool):
        raise ValueError("seq")
    ci = s.get("cpu_idle")
    if ci is not None and not (isinstance(ci, dict) and all(is_number(ci.get(k)) for k in ("idle", "at")) and 0 <= ci["idle"] <= 100):
        raise ValueError("cpu_idle %r" % (ci,))
    la = s.get("last_admit_ts", 0)
    if not is_number(la):
        raise ValueError("last_admit_ts %r" % (la,))
    for key, ok in _STATE_OPTIONAL.items():
        if key in s and not ok(s[key]):
            raise ValueError("%s %r" % (key, s[key]))
    for part, fields in _FIELDS.items():
        for e in s.get(part, []):
            if not isinstance(e, dict):
                raise ValueError("%s entry is not an object" % part)
            for k, t in fields.items():
                if not isinstance(e.get(k), t) or isinstance(e.get(k), bool):
                    raise ValueError("%s entry %s: %s %r" % (part, e.get("ticket"), k, e.get(k)))
            if not is_number(e.get("since_ts")):
                raise ValueError("%s entry %s: since_ts %r" % (part, e.get("ticket"), e.get("since_ts")))
            if part == "running" and not isinstance(e.get("adopted", False), bool):
                raise ValueError("running entry %s: adopted %r" % (e["ticket"], e.get("adopted")))
            if e.get("asked") is not None and not _is_count(e["asked"]):
                raise ValueError("%s entry %s: asked %r" % (part, e["ticket"], e["asked"]))
            for key, ok in _ENTRY_OPTIONAL[part].items():
                if key in e and not ok(e[key]):
                    raise ValueError("%s entry %s: %s %r" % (part, e["ticket"], key, e[key]))
            pids = e["pids"] if part == "running" else [e["holder"], e["waiter"]]
            if not pids or not all(is_pid(p) for p in pids) or (part == "running" and e["cores"] < (0 if e.get("remote") else 1)):
                raise ValueError("%s entry %s: pids/cores" % (part, e["ticket"]))
    return s


def _load(name, default, check, heal):
    path = home.path_of(name)
    try:
        with open(path) as f:
            txt = f.read()
    except FileNotFoundError:
        return default()
    if not txt.strip():
        return default()
    try:
        data = check(json.loads(txt))
    except ValueError as e:
        if not heal:
            raise errors.Corrupt("%s is corrupt: %s" % (path, e))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        aside = "%s.corrupt-%s" % (path, stamp)
        try:
            os.replace(path, aside)
        except OSError:
            aside = "(could not move aside)"
        log.error("%s is corrupt (%s); moved to %s, starting fresh" % (name, e, aside))
        return default()
    base = default()
    for k, v in base.items():
        data.setdefault(k, v)
    return data


RETIRED_CONFIG = ("load_limit",)


def load_config(heal=True):
    config = _load("config.json", default_config, _check_config, heal)
    gone = [k for k in RETIRED_CONFIG if k in config]
    if gone and heal:
        for k in gone:
            log.info("config: retired %s=%r (0.1.6 load-average gate); the load gate is now %s" % (k, config.pop(k), knobs.load_gate_mode(config)))
        atomic_write(home.path_of("config.json"), config)
    return config


def load_state(heal=True):
    return _load("state.json", default_state, _check_state, heal)
