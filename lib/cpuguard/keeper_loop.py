import fcntl
import os
import select
import time

from cpuguard import home, jobserver, keeper, log, proctable, slotfiles, slots, store, usage, wake


def sample_s():
    return float(os.environ.get("CPU_GUARD_KEEPER_SAMPLE", "10"))


def register(kq, pids, watched):
    for pid in sorted(pids - watched):
        try:
            kq.control([wake.proc_exit(pid)], 0)
        except ProcessLookupError:
            continue
        if proctable.live_pids([pid]):
            watched.add(pid)


def degrade(ticket, why):
    with store.locked():
        state = store.load_state()
        run = keeper.running_of(state, ticket)
        if run is not None and run.get("keeper"):
            run["keeper"] = dict(run["keeper"], mode="polling", why=why)
            store.atomic_write(home.path_of("state.json"), state)
    log.warn("keeper for %s fell back to polling: %s" % (ticket, why))


def sample(ticket, prev):
    try:
        table = proctable.table()
        with store.locked(timeout=3.0):
            state = store.load_state()
            run = keeper.running_of(state, ticket)
            if run is None:
                return prev
            reading = usage.sample_job(run, table, prev)
            run["mem_now"] = reading["mem_now"]
            run["mem_peak"] = max(run.get("mem_peak", 0), reading["mem_now"])
            store.atomic_write(home.path_of("state.json"), state)
        return reading
    except Exception as e:
        log.error("keeper for %s: usage not sampled: %s: %s" % (ticket, type(e).__name__, e))
        return prev


def event_loop(ticket, lock_fd, pids_fd, watched):
    kq = select.kqueue()
    prev = None
    next_sample = time.time() + sample_s()
    try:
        kq.control([wake.vnode(lock_fd, select.KQ_NOTE_DELETE | select.KQ_NOTE_REVOKE),
                    wake.vnode(pids_fd, select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND)], 0)
        live = set()
        register(kq, watched | keeper.read_pids(ticket), live)
        while live:
            for ev in kq.control(None, 16, max(0.0, next_sample - time.time())):
                if ev.filter == select.KQ_FILTER_PROC:
                    live.discard(ev.ident)
                elif ev.ident == lock_fd:
                    return False
                elif ev.ident == pids_fd:
                    register(kq, keeper.read_pids(ticket), live)
            if live and time.time() >= next_sample:
                prev = sample(ticket, prev)
                next_sample = time.time() + sample_s()
        return True
    finally:
        kq.close()


def poll_loop(ticket, watched):
    step = float(os.environ.get("CPU_GUARD_KEEPER_POLL", "1"))
    live = set(watched)
    prev = None
    next_sample = time.time() + sample_s()
    while True:
        live = proctable.live_pids(live | keeper.read_pids(ticket))
        if not live:
            return True
        if not os.path.exists(slotfiles.path(ticket, "lock")):
            return False
        if time.time() >= next_sample:
            prev = sample(ticket, prev)
            next_sample = time.time() + sample_s()
        time.sleep(step)


def serve(ticket):
    slotfiles.ensure()
    respawned = os.path.exists(slotfiles.path(ticket, "lock"))
    lock_fd = os.open(slotfiles.path(ticket, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.info("keeper for %s: another keeper already holds it" % ticket)
        return
    pids_fd = os.open(slotfiles.path(ticket, "pids"), os.O_RDONLY | os.O_CREAT, 0o600)
    why = wake.unavailable_why()
    with store.locked():
        state = store.load_state()
        run = keeper.running_of(state, ticket)
        if run is None:
            slotfiles.remove(ticket)
            return
        try:
            fifo_fd, fifo = jobserver.create(ticket, run["cores"], respawned)
        except OSError as e:
            log.error("jobserver FIFO for %s not made: %s" % (ticket, e))
            fifo_fd, fifo = None, None
        run["keeper"] = {"pid": os.getpid(), "lock": slotfiles.path(ticket, "lock"), "fifo": fifo,
                         "mode": "polling" if why else "event", "why": why}
        store.atomic_write(home.path_of("state.json"), state)
        watched = set(run["pids"]) | keeper.read_pids(ticket)
    say_started = log.warn if why else log.info
    say_started("keeper %s pid=%d mode=%s watching %s%s" % (ticket, os.getpid(), "polling" if why else "event", sorted(watched), " (kqueue unavailable: %s)" % why if why else ""))
    exited = None
    if not why:
        try:
            exited = event_loop(ticket, lock_fd, pids_fd, watched)
        except OSError as e:
            degrade(ticket, "kqueue refused: %s" % e)
    if exited is None:
        exited = poll_loop(ticket, watched)
    if exited:
        slots.drop_ticket(ticket, cause="exited")
    if fifo_fd is not None:
        os.close(fifo_fd)
