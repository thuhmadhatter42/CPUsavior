import functools
import os
import re
import shutil
import subprocess

from cpuguard import log, slotfiles


NINJA_JOINS_FIFO = (1, 13)
_VERSIONS = {}


NEEDS_FLAG_WHEN_BARE = ("cmake", "cargo", "ninja", "waf")


def grant_flags(tool, version, n, bare=False):
    j = str(n)
    if bare and tool in NEEDS_FLAG_WHEN_BARE:
        return ("-j" + j,)
    if tool == "ninja":
        joins = version is not None and tuple(version) >= NINJA_JOINS_FIFO and slotfiles.makeflags_can_carry(slotfiles.directory())
        return () if joins else ("-j", j)
    if tool == "swift":
        return ("-j", j)
    if tool == "xcodebuild":
        return ("-jobs", j)
    return ()


def resolve(program, cwd):
    if os.sep in program:
        full = program if os.path.isabs(program) else os.path.join(cwd or os.getcwd(), program)
        return os.path.realpath(full) if os.path.exists(full) else None
    found = shutil.which(program)
    return os.path.realpath(found) if found else None


@functools.lru_cache(maxsize=256)
def note_missing(key, cwd):
    log.error("grants: %s not found (cwd %s), version unknown" % (key, cwd))


def version_of(tool, program, cwd=None):
    if tool != "ninja":
        return None
    real = resolve(program, cwd)
    if real is None:
        relative = os.sep in program and not os.path.isabs(program)
        key = os.path.join(cwd or os.getcwd(), program) if relative else program
        note_missing(key, cwd or os.getcwd())
        return None
    if real not in _VERSIONS:
        try:
            out = subprocess.run([real, "--version"], capture_output=True, text=True, timeout=1).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            log.error("grants: %s --version failed: %s: %s" % (real, type(e).__name__, e))
            out = ""
        m = re.match(r"^\s*(\d+)\.(\d+)", out)
        _VERSIONS[real] = (int(m.group(1)), int(m.group(2))) if m else None
    return _VERSIONS[real]


def locate(argv):
    name = os.path.basename(argv[0])
    if name == "swift":
        return (name, 1) if len(argv) > 1 and argv[1] in ("build", "test") else (None, None)
    return name, 0
