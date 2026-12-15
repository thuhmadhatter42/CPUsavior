import math

from cpuguard import knobs


def cap_cores(config, peer):
    return int(math.floor(peer["logical_cpus"] * knobs.link_settings(config)["cap_pct"] / 100.0))


def cap_ram_gb(config, peer):
    return peer["ram_gb"] * knobs.link_settings(config)["cap_pct"] / 100.0


def unseen(state, peer):
    cores, gb = 0, 0.0
    for r in state["running"]:
        remote = r.get("remote")
        if remote and remote.get("peer") == peer["name"] and ("mbp-%s" % r["ticket"]) not in peer.get("marks", []):
            cores += remote["cores"]
            gb += remote.get("mem_gb", 0.0)
    return cores, gb


def committed_cores(peer, unseen_cores):
    return max(peer["cores_busy"] + peer["cores_starting"], peer["cores_in_use"]) + unseen_cores


def committed_ram_gb(peer, unseen_gb):
    return peer["ram_gb"] - peer["ram_avail_gb"] + unseen_gb


def cores_room(config, state, peer):
    return max(0.0, cap_cores(config, peer) - committed_cores(peer, unseen(state, peer)[0]))


def ram_room_gb(config, state, peer):
    return max(0.0, cap_ram_gb(config, peer) - committed_ram_gb(peer, unseen(state, peer)[1]))


def sent_cores(config, peer, cores):
    return max(1, min(cores, cap_cores(config, peer)))


def blocked_by(config, state, peer, cores, mem_gb):
    pct = knobs.link_settings(config)["cap_pct"]
    sent = sent_cores(config, peer, cores)
    if sent > cores_room(config, state, peer):
        return "%s is at its %g%% cap: %.1f of %d cores free for jobs, needs %d" % (peer["name"], pct, cores_room(config, state, peer), cap_cores(config, peer), sent)
    if mem_gb > ram_room_gb(config, state, peer):
        return "%s is at its %g%% RAM cap: %.1f GB free for jobs, needs %.1f" % (peer["name"], pct, ram_room_gb(config, state, peer), mem_gb)
    return None
