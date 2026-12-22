import argparse

from cpuguard import errors, knobs, lanes, qualify, store


def posint(s):
    try:
        v = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("a whole number, 1 or more")
    if v < 1 or v > 1024:
        raise argparse.ArgumentTypeError("a whole number, 1 to 1024")
    return v


def holder_arg(s):
    try:
        v = int(s)
    except ValueError:
        v = 0
    if not store.is_pid(v):
        raise argparse.ArgumentTypeError("a process id, 2 or more")
    return v


def pool_arg(s):
    return "auto" if s == "auto" else posint(s)


def load_arg(s):
    if s in ("off", "auto"):
        return s
    try:
        v = float(s)
    except ValueError:
        raise argparse.ArgumentTypeError("a CPU busy percent from 1 to 100, auto or off")
    if not store.is_percent(v):
        raise argparse.ArgumentTypeError("a CPU busy percent from 1 to 100, auto or off")
    return int(v) if v == int(v) else v


def range_arg(lo_hi, what):
    def parse(s):
        try:
            v = float(s)
        except ValueError:
            v = None
        if v is None or not store.in_range(v, lo_hi):
            raise argparse.ArgumentTypeError("%s from %g to %g" % ((what,) + lo_hi))
        return v
    return parse


def reserve_arg(s):
    try:
        v = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("a whole number, 0 or more")
    if v < 0:
        raise argparse.ArgumentTypeError("a whole number, 0 or more")
    return v


def _gb(s, floor_open, what, allow_auto=False):
    if allow_auto and s == "auto":
        return s
    try:
        v = float(s)
    except ValueError:
        v = None
    if v is None or not store.is_number(v) or v < 0 or (floor_open and v == 0):
        raise argparse.ArgumentTypeError(what)
    return v


def gb_arg(s):
    return _gb(s, True, "RAM in GB, more than 0")


def reserve_gb_arg(s):
    return _gb(s, False, "RAM in GB, 0 or more, or auto", allow_auto=True)


def mem_arg(s):
    return _gb(s, True, "RAM in GB, more than 0, or auto", allow_auto=True)


def sofia_mode(text):
    if text not in lanes.SOFIA_MODES:
        raise argparse.ArgumentTypeError("yes, no or auto")
    return text


def return_path(text):
    try:
        return qualify.check_returns([text])[0]
    except errors.GuardError as e:
        raise argparse.ArgumentTypeError(str(e))


def cap_arg(text):
    try:
        n = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("a percent from 1 to %d" % knobs.LINK_CAP_MAX)
    if not 1 <= n <= knobs.LINK_CAP_MAX:
        raise argparse.ArgumentTypeError("a percent from 1 to %d; Sofia never goes above %d%%" % (knobs.LINK_CAP_MAX, knobs.LINK_CAP_MAX))
    return int(n) if n == int(n) else n


def renice_cores_arg(s):
    try:
        v = float(s)
    except ValueError:
        v = 0.0
    if not 0 < v <= 64:
        raise argparse.ArgumentTypeError("cores of CPU use, more than 0 and at most 64")
    return v


def renice_after_arg(s):
    try:
        v = int(s)
    except ValueError:
        v = -1
    if not 0 <= v <= 86400:
        raise argparse.ArgumentTypeError("seconds, 0 to 86400")
    return v
