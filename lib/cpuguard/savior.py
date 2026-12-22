import json
import os
import time

from cpuguard import errors, home, knobs, log, proctable, say, store


APP_SUFFIX = "/CPU Savior.app/Contents/MacOS/CPU Savior"
CACHE_S = 1.0
SEEN_FILE = "app.json"
_CACHE = {}


def is_app_path(path):
    return path is not None and path.endswith(APP_SUFFIX)


def path_or_none(pid):
    for read in (proctable.exe_path, proctable.exec_path):
        try:
            return read(pid)
        except errors.GuardError:
            continue
    return None


def is_own(pid):
    try:
        return proctable.uid_of(pid) == os.getuid()
    except errors.GuardError:
        return False


def scan():
    for pid in proctable.all_pids():
        if is_app_path(path_or_none(pid)) and is_own(pid):
            return True
    return False


def reading():
    kind, path = knobs.app_mode()
    if kind == "running":
        return True
    if kind == "absent":
        return False
    if kind == "file":
        return os.path.exists(path)
    return scan()


def seen():
    try:
        with open(home.path_of(SEEN_FILE)) as f:
            state = json.load(f)
        return {"present": state["present"], "failed": state.get("failed")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"present": None, "failed": None}


def record(value, failure=None):
    state = {"present": value, "failed": failure}
    if seen() == state:
        return
    try:
        with store.locked(timeout=3.0):
            prior = seen()
            if prior == state:
                return
            store.atomic_write(home.path_of(SEEN_FILE), dict(state, since=say.now_iso()))
    except Exception as e:
        log.error("could not record the CPU Savior app state: %s: %s" % (type(e).__name__, e))
        return
    if failure is not None and failure != prior["failed"]:
        log.error(failure)
    if prior["present"] != value:
        if value:
            log.info("CPU Savior app is back: the door gates jobs again")
        else:
            log.info("CPU Savior app is gone: the door passes every job straight through")


def present():
    now = time.monotonic()
    if _CACHE and now - _CACHE["at"] < CACHE_S:
        return _CACHE["value"]
    failure = None
    try:
        value = reading()
    except Exception as e:
        failure = "CPU Savior app check failed, treating the app as absent: %s: %s" % (type(e).__name__, e)
        value = False
    _CACHE.clear()
    _CACHE.update(at=now, value=value)
    record(value, failure)
    return value


class Watch:
    def __init__(self):
        self.gone_at = None

    def left(self):
        if present():
            self.gone_at = None
            return False
        now = time.monotonic()
        if self.gone_at is None:
            self.gone_at = now
        return now - self.gone_at >= knobs.app_gone_s()


def reset():
    _CACHE.clear()
