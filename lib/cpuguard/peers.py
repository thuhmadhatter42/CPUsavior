import json
import os
import time

from cpuguard import errors, home, knobs, log, say, store, transport


PROBE = r"""
echo @arch; uname -m
echo @os; sw_vers -productVersion
echo @swift; swift --version 2>&1 | head -3
echo @disk; mkdir -p "$HOME/Downloads"; df -k "$HOME/Downloads" | tail -1
echo @rsync; for p in /usr/local/bin/rsync /opt/homebrew/bin/rsync /usr/bin/rsync; do [ -x "$p" ] && "$p" -s --version >/dev/null 2>&1 && { echo "$p"; break; }; done
echo @trash; command -v trash || for p in /usr/local/bin/trash /opt/homebrew/bin/trash /usr/bin/trash; do [ -x "$p" ] && { echo "$p"; break; }; done
echo @guard; [ -x "$HOME/.claude/scripts/cpu-guard" ] && echo "$HOME/.claude/scripts/cpu-guard"
echo @perl; [ -x /usr/bin/perl ] && echo /usr/bin/perl
echo @status; "$HOME/.claude/scripts/cpu-guard" status --json
"""
GUARD = "\"$HOME/.claude/scripts/cpu-guard\""
NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def valid_name(name):
    return bool(name) and set(name) <= NAME_CHARS


def valid_host(host):
    return bool(host) and not host.startswith("-") and set(host) <= NAME_CHARS | set(".@:")


def path_of(name, suffix=".json"):
    if not valid_name(name):
        raise errors.GuardError("link name %r: letters, digits, - and _ only" % name)
    return home.path_of(os.path.join("peers", name + suffix))


def read(name):
    try:
        with open(path_of(name)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except ValueError as e:
        raise errors.Corrupt("%s is corrupt: %s" % (path_of(name), e))


def read_safe(name):
    try:
        return read(name)
    except errors.GuardError as e:
        log.error("peer %s skipped: %s" % (name, e))
        return None


def write(name, peer):
    os.makedirs(os.path.dirname(path_of(name)), exist_ok=True)
    store.atomic_write(path_of(name), peer)


def sections(text):
    out, key = {}, None
    for line in text.splitlines():
        if line.startswith("@") and line[1:] in ("arch", "os", "swift", "disk", "rsync", "trash", "guard", "perl", "status"):
            key = line[1:]
            out[key] = []
        elif key:
            out[key].append(line)
    return dict((k, "\n".join(v).strip()) for k, v in out.items())


def swift_version(text):
    for line in text.splitlines():
        if "Swift version" in line:
            return line.split("Swift version", 1)[1].split()[0]
    return None


def unreachable(name, host, previous, why):
    peer = dict(previous or {})
    peer.update({"name": name, "host": host, "reachable": False, "unusable": why, "checked_ts": time.time(), "checked_at": say.now_iso()})
    return peer


def parse(name, host, text):
    s = sections(text)
    for need in ("arch", "os", "disk", "status"):
        if not s.get(need):
            return None, "probe of %s gave no %s" % (host, need)
    try:
        status = json.loads(s["status"].splitlines()[-1])
    except ValueError:
        return None, "the guard on %s did not answer status --json" % host
    for key in ("mem_total_gb", "mem_avail_gb"):
        if key not in status:
            log.error("peer %s: the guard on %s is too old: status --json has no %s" % (name, host, key))
            return None, "needs a newer CPU Savior on %s" % name
    disk_kb = int(s["disk"].split()[3])
    peer = {"name": name, "host": host, "reachable": True, "checked_ts": time.time(), "checked_at": say.now_iso(),
            "arch": s["arch"], "os": ".".join(s["os"].split(".")[:2]), "swift": swift_version(s.get("swift", "")), "version": status.get("version"),
            "logical_cpus": status["logical_cpus"], "pool": status["pool"], "cores_free": status["cores_free"], "cores_busy": status["cores_busy"],
            "cores_in_use": status["cores_in_use"], "cores_starting": status.get("cores_starting", 0),
            "running": len(status["running"]), "waiting": len(status["queue"]),
            "marks": [e["who"] for e in status["running"] + status["queue"] if e.get("who")],
            "ram_gb": status["mem_total_gb"], "ram_avail_gb": status["mem_avail_gb"], "disk_free_gb": round(disk_kb / float(1 << 20), 1),
            "rsync": s.get("rsync") or None, "perl": bool(s.get("perl")), "trash": s.get("trash") or None,
            "gate": {"start_fraction": status.get("start_fraction", knobs.START_FRACTION_DEFAULT), "ceiling_factor": status.get("ceiling_factor", knobs.CEILING_FACTOR_DEFAULT),
                     "load_limit": status.get("load_limit"), "memory_limit": status.get("memory_limit", knobs.MEMORY_GATE_DEFAULT), "memory_level": status["memory"]["level"],
                     "disk_holding": bool(status.get("disk_holding", False))},
            "unusable": None}
    if status.get("app") is None:
        peer["unusable"] = "needs a newer CPU Savior on %s" % name
    elif not status["app"]:
        peer["unusable"] = "CPU Savior is not open on %s" % name
    elif not peer["trash"]:
        peer["unusable"] = "no trash command on %s (jobs never rm)" % host
    elif not peer["rsync"]:
        peer["unusable"] = "no rsync on %s keeps names with spaces (-s)" % host
    elif not peer["perl"]:
        peer["unusable"] = "no /usr/bin/perl on %s (the remote runner needs it)" % host
    return peer, None


def refresh(name, host, force=False):
    cached = read_safe(name)
    if not force and cached and time.time() - cached["checked_ts"] < knobs.PEER_TTL_S:
        return cached
    os.makedirs(os.path.dirname(path_of(name)), exist_ok=True)
    try:
        with store.locked(timeout=knobs.PEER_TTL_S, name=os.path.join("peers", name + ".refresh.lock")):
            cached = read_safe(name)
            if not force and cached and time.time() - cached["checked_ts"] < knobs.PEER_TTL_S:
                return cached
            rc, text = transport.ssh_capture(host, PROBE)
            if rc is None:
                peer = unreachable(name, host, cached, "away, Tailscale down")
            else:
                peer, why = parse(name, host, text)
                if peer is None:
                    log.error("peer %s refresh: %s" % (name, why))
                    peer = unreachable(name, host, cached, why)
            write(name, peer)
            log.info("peer %s refreshed: reachable=%s unusable=%s" % (name, peer["reachable"], peer["unusable"]))
            return peer
    except errors.GuardError as e:
        log.error("peer %s refresh: %s" % (name, e))
        return cached or unreachable(name, host, None, str(e))


def trash_megabytes(host):
    rc, text = transport.ssh_capture(host, 'du -sk "$HOME/.Trash" 2>/dev/null | cut -f1')
    if rc != 0 or not text.strip().isdigit():
        return None
    return int(text.strip()) // 1024
