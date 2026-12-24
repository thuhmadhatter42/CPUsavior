import errno
import fcntl
import os
import subprocess
import sys
import time

from cpuguard import home, jobserver, log, proctable, slotfiles, store, tally, usage


START_WAIT_S = 5.0


def running_of(state, ticket):
    mine = [r for r in state["running"] if r["ticket"] == ticket]
    return mine[0] if mine else None


def fifo_of(run):
    return (run.get("keeper") or {}).get("fifo")


def holds(ticket):
    try:
        fd = os.open(slotfiles.path(ticket, "lock"), os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            return True
        raise
    finally:
        os.close(fd)


def spawn(ticket):
    try:
        child = subprocess.Popen([sys.executable, home.entry_path(), "keep", "--ticket", ticket, "--daemon"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 close_fds=True, start_new_session=True)
        rc = child.wait(timeout=START_WAIT_S)
        if rc != 0:
            log.error("keeper for %s exited %d before it forked" % (ticket, rc))
        return rc == 0
    except Exception as e:
        log.error("keeper for %s did not spawn: %s: %s" % (ticket, type(e).__name__, e))
        return False


def launch(run):
    ticket = run["ticket"]
    if not spawn(ticket):
        return run
    deadline = time.time() + START_WAIT_S
    while time.time() < deadline:
        mine = running_of(store.load_state(heal=False), ticket)
        if mine is None:
            return run
        if mine.get("keeper"):
            return dict(run, keeper=mine["keeper"])
        time.sleep(0.01)
    log.error("keeper for %s did not report in %.0fs; the job runs on the polling check" % (ticket, START_WAIT_S))
    return run


def record_pid(run, pid):
    if run.get("keeper"):
        join(run["ticket"], pid)


def join(ticket, pid):
    path = slotfiles.path(ticket, "pids")
    if os.path.exists(path):
        with open(path, "a") as f:
            f.write("%d\n" % pid)


def read_pids(ticket):
    try:
        with open(slotfiles.path(ticket, "pids")) as f:
            return set(int(x) for x in f.read().split() if x.isdigit())
    except FileNotFoundError:
        return set()


def finish(state, run):
    usage.quiet_end(run, "the job ended")
    ticket = run["ticket"]
    keeper = run.get("keeper")
    if keeper and keeper.get("fifo") and holds(ticket):
        want = run["cores"] - 1
        try:
            got = jobserver.drain(keeper["fifo"])
        except OSError as e:
            log.error("slot audit for %s failed: %s" % (ticket, e))
            got = want
        if got < want:
            log.info("slot leak: %s got %d of %d back" % (ticket, got, want))
            tally.bump(state, "slot_leaks")
    slotfiles.remove(ticket)


def sweep(state):
    live = set(r["ticket"] for r in state["running"])
    for ticket in slotfiles.tickets_on_disk():
        if ticket not in live:
            slotfiles.remove(ticket)
            log.info("cleanup slot files of %s: no running job holds them" % ticket)


def settle(state, run, quiet):
    ticket = run["ticket"]
    if holds(ticket):
        return "keep"
    if quiet:
        return "unknown"
    tally.bump(state, "keepers_lost")
    if not proctable.live_pids(run["pids"]):
        log.info("cleanup running %s lane=%s: keeper lost and holder gone (pids %s)" % (ticket, run["lane"], run["pids"]))
        return "drop"
    had = fifo_of(run)
    run.pop("keeper", None)
    if had:
        run["fifo_before"] = had
    log.warn("keeper lost for %s, respawned" % ticket)
    store.after_unlock(lambda: spawn(ticket))
    return "respawned"
