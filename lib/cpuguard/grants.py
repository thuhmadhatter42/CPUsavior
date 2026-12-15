import os
import re
import shutil
import subprocess

from cpuguard import log


NINJA_JOINS_FIFO = (1, 13)
_VERSIONS = {}
_MISSING = set()


def grant_flags(tool, version, n):
    j = str(n)
    if tool == "ninja":
        joins = version is not None and tuple(version) >= NINJA_JOINS_FIFO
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


def version_of(tool, program, cwd=None):
    if tool != "ninja":
        return None
    real = resolve(program, cwd)
    if real is None:
        key = program if os.path.isabs(program) or os.sep not in program else os.path.join(cwd or os.getcwd(), program)
        if key not in _MISSING:
            _MISSING.add(key)
            log.error("grants: %s not found (cwd %s), version unknown" % (program, cwd or os.getcwd()))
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
