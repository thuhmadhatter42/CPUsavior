import os
import re

from cpuguard import errors, log


PRIORITIES = ("high", "normal", "low")
PRIO_RANK = {"high": 0, "normal": 1, "low": 2}
DOORS = ("open", "closed")
LANE_DEFAULTS = {"cores": 4, "priority": "normal", "door": "open"}
OFFLOAD_MODES = ("off", "tests", "all")
SOFIA_MODES = ("auto", "yes", "no")
SOFIA_ENV = "CPU_GUARD_SOFIA"
LANE_OPTIONAL = {"mem_gb": None, "offload": "tests", "offload_return": [], "sofia": "auto"}
LABEL_MAX = 60


def lane_cfg(config, name):
    d = config.get("lanes", {}).get(name, {})
    return dict((k, d.get(k, v)) for k, v in LANE_DEFAULTS.items())


def lane_option(config, name, key):
    return config.get("lanes", {}).get(name, {}).get(key, LANE_OPTIONAL[key])


def ensure_lane(config, lane):
    if lane in config["lanes"]:
        return False
    config["lanes"][lane] = dict(LANE_DEFAULTS)
    log.info("lane created %s (defaults: %d cores, %s, %s)" % (lane, LANE_DEFAULTS["cores"], LANE_DEFAULTS["priority"], LANE_DEFAULTS["door"]))
    return True


def lane_need(config, lane, pool):
    return max(1, min(lane_cfg(config, lane)["cores"], pool))


def cores_changed(config, run, pool):
    return not run.get("asked") and not run.get("remote") and lane_need(config, run["lane"], pool) != run["cores"]


def git_common_dir(cwd):
    if not os.path.isdir(cwd):
        return None
    d, dev = cwd, os.stat(cwd).st_dev
    while True:
        dot = os.path.join(d, ".git")
        if os.path.isdir(dot):
            return dot
        if os.path.isfile(dot):
            with open(dot) as f:
                first = f.readline().strip()
            if not first.startswith("gitdir:"):
                raise errors.GuardError("%s is not a gitdir file: %r" % (dot, first[:80]))
            gitdir = os.path.join(d, first[len("gitdir:"):].strip())
            common = os.path.join(gitdir, "commondir")
            if os.path.isfile(common):
                with open(common) as f:
                    return os.path.normpath(os.path.join(gitdir, f.read().strip()))
            return os.path.normpath(gitdir)
        if os.path.isfile(os.path.join(d, "HEAD")) and os.path.isdir(os.path.join(d, "objects")) and os.path.isdir(os.path.join(d, "refs")):
            return d
        parent = os.path.dirname(d)
        if parent == d or os.stat(parent).st_dev != dev:
            return None
        d = parent


def derive_lane(cwd=None):
    cwd = os.path.abspath(cwd or os.getcwd())
    common = git_common_dir(cwd)
    if common is not None:
        base = os.path.basename(common)
        if base == ".git":
            name = os.path.basename(os.path.dirname(common))
        elif base.endswith(".git"):
            name = base[:-4]
        else:
            name = base
        if name:
            return name
    return os.path.basename(cwd.rstrip("/")) or "default"


def resolve_lane(explicit=None, cwd=None):
    name = (explicit or os.environ.get("CPU_GUARD_LANE") or "").strip()
    return name or derive_lane(cwd)


def clean_label(text):
    return re.sub(r"\s+", " ", text or "").strip()[:LABEL_MAX]


def env_sofia():
    value = os.environ.get(SOFIA_ENV)
    if value is None or value == "":
        return "auto"
    if value not in SOFIA_MODES:
        raise errors.GuardError("%s=%r: use %s" % (SOFIA_ENV, value, ", ".join(SOFIA_MODES)))
    return value
