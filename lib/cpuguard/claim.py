import errno
import fcntl
import json
import os
import time

from cpuguard import home, log, store


WAIT, GONE = "wait", "gone"


def directory():
    return home.path_of("line")


def path(ticket, kind):
    return os.path.join(directory(), "%s.%s" % (ticket, kind))


def waiting(ticket):
    final = path(ticket, WAIT)
    tmp = "%s.tmp.%d" % (final, os.getpid())
    fd = None
    try:
        os.makedirs(directory(), exist_ok=True)
        fd = os.open(tmp, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.replace(tmp, final)
    except OSError as e:
        if fd is not None:
            os.close(fd)
        log.error("no waiting proof for %s, only its pids tell whether it still waits: %s: %s" % (ticket, type(e).__name__, e))
        return None
    return fd


def withdraw(ticket, fd):
    _unlink(path(ticket, WAIT))
    if fd is not None:
        os.close(fd)


def abandoned(ticket):
    try:
        fd = os.open(path(ticket, WAIT), os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError as e:
        log.failing("proof-open", "waiting proof of %s unreadable, it keeps its place: %s: %s" % (ticket, type(e).__name__, e))
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            log.failing("proof-lock", "waiting proof of %s not testable, it keeps its place: %s: %s" % (ticket, type(e).__name__, e))
        return False
    finally:
        os.close(fd)


def give_up(ticket, cause, note):
    try:
        os.makedirs(directory(), exist_ok=True)
        store.atomic_write(path(ticket, GONE), {"cause": cause, "note": note, "at": time.time()})
    except OSError as e:
        log.error("no leave marker for %s, a running slot stays booked while its holder lives: %s: %s" % (ticket, type(e).__name__, e))


def _names():
    try:
        return os.listdir(directory())
    except FileNotFoundError:
        return []
    except OSError as e:
        log.failing("line-list", "the line folder is unreadable, leave markers wait: %s: %s" % (type(e).__name__, e))
        return []


def _info(ticket):
    try:
        with open(path(ticket, GONE)) as f:
            info = json.load(f)
        return {"cause": str(info["cause"]), "note": bool(info["note"]), "at": float(info["at"])}
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.failing("marker-read", "leave marker of %s unreadable, released all the same: %s: %s" % (ticket, type(e).__name__, e))
        return {"cause": "exited", "note": True, "at": time.time()}


def given_up():
    found = sorted(n[:-len(GONE) - 1] for n in _names() if n.endswith("." + GONE))
    return dict((ticket, _info(ticket)) for ticket in found)


def tickets():
    return sorted(set(n.split(".", 1)[0] for n in _names()))


def _unlink(target):
    try:
        os.unlink(target)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.failing("line-unlink", "could not remove %s: %s: %s" % (target, type(e).__name__, e))


def forget(ticket):
    for name in _names():
        if name.startswith(ticket + "."):
            _unlink(os.path.join(directory(), name))
