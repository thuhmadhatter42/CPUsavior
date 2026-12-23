from cpuguard import admission, cap, errors, knobs, lanes, log, peers, qualify, store


def enabled_links(config):
    if not knobs.link_settings(config)["enabled"]:
        return []
    return [(n, l) for n, l in sorted(config.get("links", {}).items()) if l.get("enabled", True)]


def wanted(config, lane, flag):
    if flag == "no":
        return False, "this job asked to stay here (--sofia no)"
    if flag == "yes":
        return True, None
    mode = lanes.lane_option(config, lane, "sofia")
    if mode == "no":
        return False, "lane %s is set to stay here" % lane
    if mode == "yes":
        return True, None
    if knobs.link_settings(config)["default"]:
        return True, None
    return False, "Sofia is off by default (link set-default off)"


def stay(offload, flag):
    return {"route": "local", "offload": offload, "job": None, "flag": flag, "returns": []}


def enter_assessment(config, lane, flag):
    if not knobs.link_settings(config)["enabled"]:
        return stay("Sofia is switched off (link sofia off)", flag)
    go, why = wanted(config, lane, flag)
    return stay(why if not go else "enter holds a shell: its commands run on this Mac", flag)


def assess(config, lane, argv, cwd, flag, returns, marks=()):
    if not knobs.link_settings(config)["enabled"]:
        return stay("Sofia is switched off (link sofia off)", flag)
    for mark in marks:
        return stay("a --%s job stays on this Mac, where its disks and its line are" % mark, flag)
    links = enabled_links(config)
    if not links:
        return stay("no linked Mac", flag)
    go, why = wanted(config, lane, flag)
    if not go:
        return stay(why, flag)
    job, why = qualify.job_reason(config, lane, argv, cwd, links[0][1].get("offer", "all"))
    if why:
        return stay(why, flag)
    try:
        patterns = qualify.check_returns(list(returns)) + qualify.check_returns(lanes.lane_option(config, lane, "offload_return"))
    except errors.GuardError as e:
        log.error("offload: lane %s: bad offload_return, the job stays here: %s" % (lane, e))
        return stay("lane %s: bad offload_return (%s)" % (lane, e), flag)
    note = "eligible"
    for name, link in links:
        cached = peers.read_safe(name)
        reason = qualify.peer_reason(job, cached) if cached else None
        if reason:
            note = reason
    return {"route": "auto", "offload": note, "job": job, "flag": flag, "returns": patterns}


def door_wants_run(lane, command, cwd):
    config = store.load_config(heal=False)
    if not enabled_links(config):
        return False
    go, _ = wanted(config, lane, lanes.env_sofia())
    if not go:
        return False
    job, why = qualify.job_reason(config, lane, ["/bin/sh", "-c", command], cwd, enabled_links(config)[0][1].get("offer", "all"))
    return why is None


def candidates(config, assessment, waited):
    if assessment is None or assessment["route"] != "auto" or waited < knobs.offload_after_s():
        return [], None
    found, note = [], "eligible"
    for name, link in enabled_links(config):
        try:
            peer = peers.refresh(name, link["host"])
            reason = qualify.peer_reason(assessment["job"], peer)
        except Exception as e:
            log.error("offload: peer %s skipped, its record is bad: %s: %s" % (name, type(e).__name__, e))
            note = "%s has an unreadable record" % name
            continue
        if reason:
            note = reason
            log.info("offload: %s not usable for this job: %s" % (name, reason))
        else:
            found.append(peer)
    return found, ("eligible" if found else note)


def usable_cached(config):
    cached = [peers.read_safe(n) for n, _ in enabled_links(config)]
    return [p for p in cached if p and p.get("reachable") and not p.get("unusable")]


def fitting(config, state, candidates, cores, mem):
    for peer in candidates:
        try:
            if not admission.peer_blocked_by(peer, cap.sent_cores(config, peer, cores)) and not cap.blocked_by(config, state, peer, cores, mem):
                return peer
        except Exception as e:
            log.error("offload: peer %s skipped, its record is bad: %s: %s" % (peer.get("name"), type(e).__name__, e))
    return None


def route(config, state, ticket, mine_peers, now, view):
    pool = knobs.pool_size(config)
    for e in admission.service_order(config, state["queue"]):
        mine = e["ticket"] == ticket
        if e.get("route") != "auto" or now - e["since_ts"] < knobs.offload_after_s() or (not mine and e.get("offload") != "eligible"):
            continue
        cores = admission.need(config, e, pool)
        mem, source = admission.mem_need(config, e, cores, view.mem)
        peer = fitting(config, state, mine_peers if mine else usable_cached(config), cores, mem)
        if peer is not None:
            return {"peer": peer, "cores": cap.sent_cores(config, peer, cores), "mem_gb": mem, "mem_source": source} if mine else None
    return None


def confirm(config, state, ticket, assessment, found, readings):
    try:
        now = readings["now"]
        if not found or route(config, state, ticket, found, now, admission.view(config, state, readings, now)) is None:
            return found
        sure = []
        for peer in found:
            current = peers.refresh(peer["name"], peer["host"], force=True)
            reason = qualify.peer_reason(assessment["job"], current)
            if reason:
                log.info("offload: %s dropped after a fresh look: %s" % (peer["name"], reason))
            else:
                sure.append(current)
        return sure
    except Exception as e:
        log.error("offload: fresh look at the peers failed, staying here: %s: %s" % (type(e).__name__, e))
        return []
