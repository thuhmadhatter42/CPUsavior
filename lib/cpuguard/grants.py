import os
import re
import subprocess


NINJA_JOINS_FIFO = (1, 13)
_VERSIONS = {}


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


def version_of(tool):
    if tool != "ninja":
        return None
    if tool not in _VERSIONS:
        try:
            out = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=1).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        m = re.match(r"^\s*(\d+)\.(\d+)", out)
        _VERSIONS[tool] = (int(m.group(1)), int(m.group(2))) if m else None
    return _VERSIONS[tool]


def locate(argv):
    name = os.path.basename(argv[0])
    if name == "swift":
        return (name, 1) if len(argv) > 1 and argv[1] in ("build", "test") else (None, None)
    return name, 0
