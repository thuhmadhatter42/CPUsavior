import contextlib
import logging
import os
import sys
import time

from cpuguard import errors, home


def log_paths():
    d = os.path.join(home.guard_home(), "logs")
    return os.path.join(d, "cpu-guard.log"), os.path.join(d, "door-errors.log")


_LOGS = {}
REPEAT_S = 300
HOUSELOG_DIRS = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))),)


def _import_houselog():
    for d in HOUSELOG_DIRS:
        if os.path.isfile(os.path.join(d, "houselog.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            import houselog
            return houselog
    raise errors.GuardError("houselog.py is not beside the CLI (looked in %s)" % ", ".join(HOUSELOG_DIRS))


def get_log(name="cpu-guard"):
    directory = os.path.join(home.guard_home(), "logs")
    key = (name, directory)
    if key not in _LOGS:
        hl = _import_houselog()
        lgr = logging.getLogger("house." + name)
        if lgr.handlers and getattr(lgr, "_cg_dir", None) != directory:
            for h in list(lgr.handlers):
                lgr.removeHandler(h)
                h.close()
        lg = hl.setup(name, directory=directory, also_stderr=False)
        lg._cg_dir = directory
        _LOGS[key] = lg
    return _LOGS[key]


def reset_logs():
    _LOGS.clear()


def _log(level, msg):
    try:
        lg = get_log()
    except Exception as e:
        line = "cpu-guard: %s %s (house log unavailable: %s: %s)\n" % (level.upper(), msg, type(e).__name__, e)
        if sys.stderr is not None:
            with contextlib.suppress(OSError):
                os.write(2, line.encode("utf-8", "replace"))
        return
    getattr(lg, level)(msg)


def info(msg):
    _log("info", msg)


def error(msg):
    _log("error", msg)


def warn(msg):
    _log("warning", msg)


def _stamp(key):
    return os.path.join(home.guard_home(), "logs", ".failing-" + key)


def recovered(key, msg):
    stamp = _stamp(key)
    try:
        if 0 <= time.time() - os.path.getmtime(stamp) < REPEAT_S:
            return
        os.unlink(stamp)
    except OSError:
        return
    info(msg)


def failing(key, msg):
    stamp = _stamp(key)
    try:
        if 0 <= time.time() - os.path.getmtime(stamp) < REPEAT_S:
            return
    except OSError:
        pass
    error(msg)
    try:
        with open(stamp, "w"):
            pass
    except OSError as e:
        error("could not stamp %s, the line above will repeat: %s" % (stamp, e))
