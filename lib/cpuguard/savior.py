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


def scan():
    for pid in proctable.all_pids():
        if is_app_path(proctable.exe_path(pid)):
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
            return json.load(f)["present"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record(value):
    if seen() == value:
        return
    try:
        with store.locked(timeout=3.0):
            if seen() == value:
                return
            store.atomic_write(home.path_of(SEEN_FILE), {"present": value, "since": say.now_iso()})
    except Exception as e:
        log.error("could not record the CPU Savior app state: %s: %s" % (type(e).__name__, e))
        return
    if value:
        log.info("CPU Savior app is back: the door gates jobs again")
    else:
        log.info("CPU Savior app is gone: the door passes every job straight through")


def present():
    now = time.monotonic()
    if _CACHE and now - _CACHE["at"] < CACHE_S:
        return _CACHE["value"]
    try:
        value = reading()
    except errors.GuardError as e:
        log.error("CPU Savior app check failed, treating the app as absent: %s" % e)
        value = False
    _CACHE.clear()
    _CACHE.update(at=now, value=value)
    record(value)
    return value


def reset():
    _CACHE.clear()
