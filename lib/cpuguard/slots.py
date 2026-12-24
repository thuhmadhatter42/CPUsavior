import os
import shlex
import signal
import time

from cpuguard import admission, claim, errors, history, home, keeper, knobs, lanes, log, offload, proctable, reload, savior, say, slotfiles, store, sweep, usage, wake


reap = sweep.reap


def running_entry(ticket, seq, lane, who, label, cores, pids, waited, adopted=False, asked=None, kind=None, mem=None, how=None, rule=None, est_end=None, delayed_s=0.0, peak_by_s=None, marks=None):
    run = {"ticket": ticket, "seq": seq, "lane": lane, "who": who or "", "label": label or "", "cores": cores, "pids": pids,
           "since": say.now_iso(), "since_ts": time.time(), "waited": waited, "adopted": adopted}
    run.update(marks or {})
    if asked:
        run["asked"] = asked
    if kind:
        run["kind"] = kind
    if mem is not None:
        run["mem_need"], run["mem_source"] = round(mem[0], 3), mem[1]
    if peak_by_s is not None:
        run["mem_peak_by_s"] = peak_by_s
    if how:
        run["how"] = how
    if rule:
        run["rule"] = rule
        run["est_end"] = est_end
    if delayed_s:
        run["delayed_s"] = round(delayed_s, 1)
    return run


def own_parents(pid):
    try:
        return proctable.ancestors(pid)
    except (errors.GuardError, OSError) as e:
        log.error("the parents of pid %d could not be read; a marked job started inside a --first job would wait for it: %s: %s" % (pid, type(e).__name__, e))
        return []


def acquire(lane, who, label, holder, asked=None, resume=None, mem_asked=None, kind=None, assessment=None, kept=None, marks=None):
    label = lanes.clean_label(label)
    if not resume and not savior.present():
        return None
    app = savior.Watch()
    poll = float(os.environ.get("CPU_GUARD_POLL", "2"))
    t0 = time.time()
    me = os.getpid()
    stamp = reload.code_stamp()
    seen = None
    ticket, proof, watch = resume, None, None
    parents = own_parents(me) if marks else []
    try:
        while True:
            try:
                with store.locked():
                    config = store.load_config()
                    state = store.load_state()
                    reap(state)
                    if resume:
                        mine = [q for q in state["queue"] if q["ticket"] == resume and q["waiter"] == me]
                        if not mine:
                            ticket = None
                            raise errors.GuardError("resume: %s is not in the line under waiter %d" % (resume, me))
                        t0 = mine[0]["since_ts"]
                        lane, who, label, holder, asked = mine[0]["lane"], mine[0]["who"], mine[0]["label"], mine[0]["holder"], mine[0].get("asked")
                        mem_asked, kind = mine[0].get("mem_asked"), mine[0].get("kind")
                        proof = claim.waiting(resume)
                        log.info("resumed %s lane=%s waiter=%d on the new code" % (resume, lane, me))
                    else:
                        if lanes.ensure_lane(config, lane):
                            store.atomic_write(home.path_of("config.json"), config)
                        state["seq"] += 1
                        joining = "t-%d" % state["seq"]
                        seq = state["seq"]
                        if kept:
                            seq, t0 = kept["seq"], kept["since_ts"]
                        entry = {"ticket": joining, "seq": seq, "lane": lane, "who": who or "", "label": label or "",
                                 "holder": holder, "waiter": me, "since": say.now_iso(), "since_ts": t0}
                        if asked:
                            entry["asked"] = asked
                        if mem_asked:
                            entry["mem_asked"] = mem_asked
                        if kind:
                            entry["kind"] = kind
                        if marks:
                            entry.update(marks, parents=parents)
                        if assessment is not None:
                            entry.update(route=assessment["route"], offload=assessment["offload"], returns=assessment["returns"])
                        state["queue"].append(entry)
                        proof = claim.waiting(joining)
                        log.info("queued %s lane=%s who=%s label=%r holder=%s asked=%s mem=%s kind=%s%s" % (joining, lane, who, label, holder, asked or "lane", mem_asked or "auto", kind or "-",
                                                                                                        "".join(" --" + m for m in marks or ())))
                    store.atomic_write(home.path_of("state.json"), state)
                    if not resume:
                        ticket = joining
                break
            except errors.Busy as e:
                if not resume:
                    raise
                log.failing("line-busy", "%s keeps its place and tries again: %s" % (resume, e))
                time.sleep(poll)
        shown = None
        granted = None
        slotfiles.ensure()
        watch = wake.DirWatch(slotfiles.directory())
        while granted is None:
            if app.left():
                log.info("%s lane=%s left the line and starts ungated: the CPU Savior app stayed gone" % (ticket, lane))
                drop_ticket(ticket, note=False)
                return None
            now_stamp = reload.code_stamp()
            if now_stamp != stamp:
                if now_stamp == seen:
                    claim.withdraw(ticket, proof)
                    proof = None
                    if reload.reexec(ticket, now_stamp):
                        stamp = now_stamp
                    proof = claim.waiting(ticket)
                seen = now_stamp
            reading, level, avail, waiting, table = admission.read_machine(config)
            rows = history.load()
            mine_peers, offload_note = offload.candidates(config, assessment, time.time() - t0)
            if mine_peers:
                mine_peers = offload.confirm(config, store.load_state(heal=False), ticket, assessment, mine_peers,
                                             {"cpu": reading, "level": level, "now": time.time(), "avail_gb": avail, "disk_waiting": waiting, "table": table, "history": rows})
            try:
                with store.locked():
                    config = store.load_config()
                    state = store.load_state()
                    reap(state)
                    mine = [q for q in state["queue"] if q["ticket"] == ticket]
                    if not mine:
                        if holder and not proctable.live_pids([holder]):
                            raise errors.HolderGone("the holder of %s (pid %d) is gone; it left the line and nothing runs" % (ticket, holder))
                        raise errors.GuardError("ticket %s vanished from the line" % ticket)
                    now = time.time()
                    usage.measure(state, now)
                    decision = admission.decide(config, state, {"cpu": reading, "level": level, "now": now, "tick": poll, "avail_gb": avail, "disk_waiting": waiting, "table": table, "history": rows}, ticket)
                    view = decision.view
                    admission.keep_readings(state, view, now)
                    for note in admission.settle(state, decision, now):
                        log.info(note)
                    if decision.admit == ticket:
                        need = admission.need(config, mine[0], view.pool)
                        mem = admission.mem_need(config, mine[0], need, view.mem)
                        state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
                        run = running_entry(ticket, mine[0]["seq"], lane, who, label, need, [holder], round(time.time() - t0, 2), asked=asked, kind=kind, mem=mem,
                                            how=decision.how, rule=decision.rule, est_end=decision.est_end, delayed_s=decision.delayed_s,
                                            peak_by_s=history.learned_peak_s(rows).get(history.key_of(lane, kind)), marks=admission.marks(mine[0]))
                        state["running"].append(run)
                        state["last_admit_ts"] = now
                        store.atomic_write(home.path_of("state.json"), state)
                        claim.forget(ticket)
                        log.info("admit %s lane=%s cores=%d mem=%.1fGB(%s) how=%s%s waited=%.1fs free=%.1f ramfree=%s idle=%.1f%% raw=%.1f%% booked=%.1f/%d running=%d disk=%s/%g" % (
                            ticket, lane, need, mem[0], mem[1], decision.how, "/" + decision.rule if decision.rule else "", now - t0, view.cores_free, "?" if view.mem_free_gb is None else "%.1f" % view.mem_free_gb, view.idle, reading["idle"],
                            admission.booked(state), admission.ceiling(config, view.pool), len(state["running"]),
                            "?" if state["disk"]["n"] is None else state["disk"]["n"], state["disk"]["limit"]))
                        granted = run
                        continue
                    routed = offload.route(config, state, ticket, mine_peers, now, decision.view)
                    if routed:
                        state["queue"] = [q for q in state["queue"] if q["ticket"] != ticket]
                        run = running_entry(ticket, mine[0]["seq"], lane, who, label, 0, [holder], round(time.time() - t0, 2), asked=asked)
                        run.update(host=routed["peer"]["name"], how="peer", remote={"peer": routed["peer"]["name"], "cores": routed["cores"], "mem_gb": routed["mem_gb"], "mem_source": routed["mem_source"], "phase": "copying", "transfer_s": 0.0, "run_s": 0.0, "tmp": None, "rc": None})
                        state["running"].append(run)
                        store.atomic_write(home.path_of("state.json"), state)
                        claim.forget(ticket)
                        log.info("route %s lane=%s -> %s cores=%d mem=%.1fGB waited=%.1fs" % (ticket, lane, routed["peer"]["name"], routed["cores"], routed["mem_gb"], now - t0))
                        return run
                    if offload_note is not None:
                        mine[0]["offload"] = offload_note
                    place = decision.places[ticket]
                    store.atomic_write(home.path_of("state.json"), state)
            except errors.Busy as e:
                log.failing("line-busy", "%s keeps its place and tries again: %s" % (ticket, e))
                watch.wait(poll)
                continue
            stays = None if offload_note in (None, "eligible") else offload_note
            news = say.line_news(shown, place, stays, time.time())
            if news:
                text = say.place_text(place, "you're") + ("; %s" % stays if stays else "")
                say.tell("%s. %s, lane %s. You're in line; don't retry.\n" % (text, ticket, lane))
                shown = news
            watch.wait(poll)
        say.tell(say.admit_text(ticket, lane, granted["cores"], granted["how"], time.time() - t0))
        return keeper.launch(granted)
    except BaseException:
        if ticket:
            drop_ticket(ticket)
        raise
    finally:
        if watch is not None:
            watch.close()
        if proof is not None:
            os.close(proof)


def patch_remote(ticket, **fields):
    with store.locked(timeout=3.0):
        state = store.load_state()
        for r in state["running"]:
            if r["ticket"] == ticket and r.get("remote"):
                r["remote"].update(fields)
        store.atomic_write(home.path_of("state.json"), state)


def drop_ticket(ticket, cause="exited", note=True):
    try:
        with store.locked(timeout=3.0):
            state = store.load_state()
            runs, waits = sweep.take(state, ticket)
            if not (runs or waits):
                claim.forget(ticket)
                return False
            for r in runs:
                keeper.finish(state, r)
            store.atomic_write(home.path_of("state.json"), state)
            sweep.report(runs, waits, cause, time.time(), note)
            claim.forget(ticket)
            return True
    except BaseException as e:
        log.error("release %s failed, marked to leave on the next pass: %s: %s" % (ticket, type(e).__name__, e))
        claim.give_up(ticket, cause, note)
        if not isinstance(e, Exception):
            raise
        return False


def caps_env(cores, fifo=None):
    n = cores if isinstance(cores, str) else str(int(cores))
    makeflags = "-j" + n
    if fifo and slotfiles.makeflags_can_carry(fifo):
        makeflags += " --jobserver-auth=fifo:" + fifo
    elif fifo:
        log.warn("job FIFO %r has a space, which MAKEFLAGS cannot carry: capped by -j%s alone, no shared jobserver" % (fifo, n))
    caps = [("CPU_GUARD_JOBS", n), ("MAKEFLAGS", makeflags), ("JOBS", n), ("CMAKE_BUILD_PARALLEL_LEVEL", n),
            ("CARGO_BUILD_JOBS", n), ("CPU_GUARD_HELD", "1")]
    if fifo:
        caps.append(("CPU_GUARD_JOBSERVER", "fifo:" + fifo))
    return caps


def install_signal_raiser():
    def raiser(signum, frame):
        raise errors.Interrupted(signum)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, raiser)
