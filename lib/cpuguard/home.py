import os

from cpuguard import errors


_ENTRY = {}


def set_entry(path, version, locate):
    _ENTRY["path"] = os.path.realpath(path)
    _ENTRY["version"] = version
    _ENTRY["locate"] = locate


def entry_path():
    if "path" not in _ENTRY:
        raise errors.GuardError("the entry file was never registered (home.set_entry)")
    return _ENTRY["path"]


def locate():
    if "locate" not in _ENTRY:
        raise errors.GuardError("the package locator was never registered (home.set_entry)")
    return _ENTRY["locate"]()


def version():
    if "version" not in _ENTRY:
        raise errors.GuardError("the version was never registered (home.set_entry)")
    return _ENTRY["version"]


def guard_home():
    return os.environ.get("CPU_GUARD_HOME") or os.path.expanduser("~/.cpu-guard")


def path_of(name):
    return os.path.join(guard_home(), name)
