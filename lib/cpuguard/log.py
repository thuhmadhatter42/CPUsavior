import logging
import os
import sys

from cpuguard import errors, home


def log_paths():
    d = os.path.join(home.guard_home(), "logs")
    return os.path.join(d, "cpu-guard.log"), os.path.join(d, "door-errors.log")


_LOGS = {}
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
        sys.stderr.write("cpu-guard: %s %s (house log unavailable: %s: %s)\n" % (level.upper(), msg, type(e).__name__, e))
        return
    getattr(lg, level)(msg)


def info(msg):
    _log("info", msg)


def error(msg):
    _log("error", msg)


def warning(msg):
    _log("warning", msg)
