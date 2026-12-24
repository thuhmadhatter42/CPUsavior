import os

from cpuguard import errors, machine


RESERVE_DEFAULT = 2
MEMORY_GATES = ("off", "warn", "critical")
MEMORY_GATE_DEFAULT = "warn"
START_FRACTION_DEFAULT = 0.5
START_FRACTION_RANGE = (0.5, 1.0)
CEILING_FACTOR_DEFAULT = 2.0
CEILING_FACTOR_RANGE = (1.0, 3.0)
MEMORY_HOLD_AT = {"warn": 2, "critical": 4}
MEM_RESERVE_DEFAULT = None
MEM_RESERVE_SHARE = 0.0625
MEM_PER_CORE_DEFAULT = 2.0
MEM_AVAIL_TAU_S = 6.0
MEM_PEAK_MARGIN = 1.2
MEM_SETTLE_S = 120.0
MEM_FLOOR_GB = 1.0
MEM_HIGH_SHARE = 0.7
MEM_LOW_SHARE = 0.5
MEM_GAP_S = 60.0
CORES_PEAK_MARGIN = 1.5
CORES_PEAK_TAU_S = 120.0
CORES_SETTLE_S = 120.0
CORES_FLOOR = 1.0
QUIET_CORES = 0.05
QUIET_AFTER_S = 600.0
QUIET_GAP_S = 60.0
BACKFILL_MODES = ("off", "safe", "easy")
BACKFILL_DEFAULT = "safe"
RENICE_DEFAULT = {"mode": "on", "cores": 0.8, "after_s": 60}
LINK_CAP_MAX = 75
LINK_DEFAULT = {"enabled": True, "default": True, "cap_pct": LINK_CAP_MAX}
LINK_OFFERS = ("tests", "all")
OFFLOAD_AFTER_S = 15.0
OFFLOAD_MAX_MB = 500
APP_GONE_S = 15.0
DISK_CALM_S = 60.0
PEER_TTL_S = 15.0
PEER_DISK_MARGIN_GB = 5.0
CLEANUP_GRACE_S = 20.0
SSH_TIMEOUT_S = 30.0


def env_number(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise errors.GuardError("%s=%r is not a number" % (name, raw))


APP_MODES = ("running", "absent")


def app_mode():
    raw = os.environ.get("CPU_GUARD_APP", "").strip()
    if raw == "":
        return "detect", None
    if raw in APP_MODES:
        return raw, None
    if raw.startswith("file:") and len(raw) > len("file:"):
        return "file", raw[len("file:"):]
    raise errors.GuardError("CPU_GUARD_APP=%r is not running, absent or file:<path>" % raw)


def app_gone_s():
    return env_number("CPU_GUARD_APP_GONE", APP_GONE_S)


def disk_calm_s():
    return env_number("CPU_GUARD_DISK_CALM", DISK_CALM_S)


def offload_after_s():
    return env_number("CPU_GUARD_OFFLOAD_AFTER", OFFLOAD_AFTER_S)


def cleanup_grace_s():
    return env_number("CPU_GUARD_CLEANUP_GRACE", CLEANUP_GRACE_S)


def ssh_timeout_s():
    return env_number("CPU_GUARD_SSH_TIMEOUT", SSH_TIMEOUT_S)


def link_settings(config):
    return dict(LINK_DEFAULT, **config.get("link", {}))


def ceiling_factor(config):
    return config.get("ceiling_factor", CEILING_FACTOR_DEFAULT)


def start_fraction(config):
    return config.get("start_fraction", START_FRACTION_DEFAULT)


def calculated_pool():
    return max(1, min(machine.logical_cpus(), int(machine.ram_gb() // 2)))


def auto_pool(config):
    left = calculated_pool() - config["reserve"]
    if left < 1:
        raise errors.GuardError("reserve %d leaves no cores of the calculated %d; lower it (pool reserve N) or set the pool (pool set N)"
                         % (config["reserve"], calculated_pool()))
    return left


def pool_is_set(config):
    return config.get("pool") is not None


def pool_size(config):
    return config["pool"] if pool_is_set(config) else auto_pool(config)


def load_gate_mode(config):
    gate = config.get("load_gate")
    return "off" if gate is None else "auto" if gate == "auto" else "set"


def memory_gate_mode(config):
    return config.get("memory_gate", MEMORY_GATE_DEFAULT)


def memory_holds(config, level):
    mode = memory_gate_mode(config)
    return level is not None and mode != "off" and level >= MEMORY_HOLD_AT[mode]


def busy_limit(config):
    mode = load_gate_mode(config)
    if mode == "off":
        return None
    if mode == "set":
        return config["load_gate"]
    n = machine.logical_cpus()
    return max(1, int(round(100.0 * max(1, n - config["reserve"]) / n)))


def gate_memory(config):
    return None if memory_gate_mode(config) == "off" else machine.memory_reading()["level"]


def mem_reserve_gb(config):
    set_by_hand = config.get("mem_reserve_gb")
    return machine.ram_gb() * MEM_RESERVE_SHARE if set_by_hand is None else set_by_hand


def backfill_mode(config):
    return config.get("backfill", BACKFILL_DEFAULT)
