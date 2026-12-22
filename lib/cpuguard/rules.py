import os
import importlib.machinery
import importlib.util

from cpuguard import errors, home, log


_DOOR = []


def door_path():
    return os.path.abspath(os.path.join(os.path.dirname(home.entry_path()), "..", "hooks", "cpu-guard-door.py"))


def load_door():
    if not _DOOR:
        path = door_path()
        if not os.path.isfile(path):
            raise errors.GuardError("the door (cpu-guard-door.py) is not beside the CLI: %s" % path)
        loader = importlib.machinery.SourceFileLoader("cpu_guard_door", path)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("cpu_guard_door", loader))
        loader.exec_module(mod)
        _DOOR.append(mod)
    return _DOOR[0]


def config_rules(config):
    return load_door().valid_rules(config.get("rules"), lambda m: log.error("config: " + m))
