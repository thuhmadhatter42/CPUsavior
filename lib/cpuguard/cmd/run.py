import contextlib
import os
import re
import signal
import subprocess
import sys

from cpuguard import errors, grants, home, jobserver, keeper, lanes, log, slots, store
from cpuguard.cmd import jobargs


NAME = "run"
_JVAL = re.compile(r"^\d+$")


def add(subparsers):
    r = subparsers.add_parser("run", help="Wait, run a command, give the slot back",
                              description="Wait for a slot, run the command, pass its exit code on. Usage: run [--lane L] -- CMD ...")
    jobargs.add_identity(r)
    jobargs.add_size(r)


def rewrite_argv(argv, jobs):
    tool, sub = grants.locate(argv)
    inject = grants.grant_flags(tool, grants.version_of(tool), jobs)
    out = []
    i = 0
    j = str(jobs)
    found = False
    while i < len(argv):
        a = argv[i]
        if re.match(r"^-j\d+$", a):
            out.append("-j" + j)
            found = True
        elif a in ("-j", "--jobs", "-jobs") and i + 1 < len(argv) and _JVAL.match(argv[i + 1]):
            out.extend([a, j])
            found = True
            i += 1
        elif re.match(r"^--jobs=\d+$", a):
            out.append("--jobs=" + j)
            found = True
        else:
            out.append(a)
        i += 1
    if inject and not found:
        out[sub + 1:sub + 1] = list(inject)
    return out


def acquire_slot(args, argv):
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return None
    slots.install_signal_raiser()
    try:
        return slots.acquire(lanes.resolve_lane(args.lane), args.who or "", args.label or " ".join(argv), os.getpid(), args.cores, args.resume_ticket, args.mem, args.kind)
    except errors.Interrupted:
        raise
    except BaseException as e:
        log.error("run: guard failed, running ungated: %s: %s" % (type(e).__name__, e))
        return None


def spawn_and_wait(cmd, env, started=None):
    try:
        child = subprocess.Popen(cmd, env=env)
    except FileNotFoundError:
        sys.stderr.write("cpu-guard run: %s: command not found\n" % cmd[0])
        return 127
    except PermissionError:
        sys.stderr.write("cpu-guard run: %s: permission denied\n" % cmd[0])
        return 126
    if started is not None:
        started(child.pid)

    def forward(signum, frame):
        try:
            child.send_signal(signum)
        except Exception:
            pass
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, forward)
    rc = child.wait()
    return rc if rc >= 0 else 128 + (-rc)


def record_child(granted, pid):
    try:
        with store.locked(timeout=3.0):
            state = store.load_state()
            for r in state["running"]:
                if r["ticket"] == granted["ticket"] and pid not in r["pids"]:
                    r["pids"].append(pid)
            store.atomic_write(home.path_of("state.json"), state)
        keeper.record_pid(granted, pid)
    except Exception as e:
        log.error("run: could not record child pid %s: %s" % (pid, e))


def execute_local(granted, argv):
    env = os.environ.copy()
    cmd = list(argv)
    started = None
    if granted is not None:
        for k, v in slots.caps_env(granted["cores"], keeper.fifo_of(granted)):
            env[k] = v
        env["CPU_GUARD_TICKET"] = granted["ticket"]
        cmd = rewrite_argv(cmd, granted["cores"])
        started = lambda pid: record_child(granted, pid)
    try:
        return spawn_and_wait(cmd, env, started)
    finally:
        if granted is not None:
            slots.drop_ticket(granted["ticket"])


def execute_nested(args, argv, fifo):
    total = int(os.environ.get("CPU_GUARD_JOBS", "1"))
    asked = args.cores or total
    jobs = max(1, min(asked, total))
    want = max(0, min(asked, total - 1))
    slots.install_signal_raiser()
    env = os.environ.copy()
    try:
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(jobserver.borrow(fifo, want))
            except (OSError, errors.GuardError) as e:
                log.error("run: jobserver %s unusable, running on one core: %s" % (fifo, e))
                jobs = 1
            for k, v in slots.caps_env(jobs, fifo):
                env[k] = v
            return spawn_and_wait(rewrite_argv(list(argv), jobs), env)
    except errors.Interrupted as e:
        return 128 + e.signum


def run(args, tail):
    if tail is None:
        sys.stderr.write("cpu-guard run: put the command after --\n")
        return 2
    if not tail:
        sys.stderr.write("cpu-guard run: nothing to run. Usage: cpu-guard run [--lane L] -- CMD ...\n")
        return 2
    if os.environ.get("CPU_GUARD_HELD") == "1" and os.environ.get("CPU_GUARD_JOBSERVER"):
        return execute_nested(args, tail, jobserver.parse_auth(os.environ["CPU_GUARD_JOBSERVER"]))
    try:
        granted = acquire_slot(args, tail)
    except errors.Interrupted as e:
        return 128 + e.signum
    return execute_local(granted, tail)
