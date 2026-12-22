import contextlib
import os
import re
import signal
import subprocess

from cpuguard import errors, grants, home, jobserver, keeper, lanes, log, offload, qualify, remote, savior, say, slots, store
from cpuguard.cmd import jobargs, leave


NAME = "run"
_JVAL = re.compile(r"^\d+$")


def add(subparsers):
    r = subparsers.add_parser("run", help="Wait, run a command, give the slot back",
                              description="Wait for a slot, run the command, pass its exit code on. Usage: run [--lane L] -- CMD ...")
    jobargs.add_identity(r)
    jobargs.add_size(r)
    jobargs.add_sofia(r)
    r.add_argument("--return", dest="returns", action="append", default=[], metavar="PATH", help="With --sofia: a file or glob in the repo to copy back from Sofia (repeatable)")


def rewrite_argv(argv, jobs):
    tool, sub = grants.locate(argv)
    inject = grants.grant_flags(tool, grants.version_of(tool, argv[0]), jobs)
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


def assess_job(args, argv):
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return None
    qualify.check_returns(args.returns)
    try:
        return offload.assess(store.load_config(), lanes.resolve_lane(args.lane), argv, os.getcwd(), jobargs.sofia_flag(args), args.returns)
    except Exception as e:
        log.error("run: Sofia check failed, staying local: %s: %s" % (type(e).__name__, e))
        return None


def acquire_slot(args, argv, assessment, kept=None):
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return None
    slots.install_signal_raiser()
    try:
        return slots.acquire(lanes.resolve_lane(args.lane), args.who or "", args.label or " ".join(argv), os.getpid(), args.cores, args.resume_ticket, args.mem, args.kind, assessment, kept)
    except errors.Interrupted:
        raise
    except BaseException as e:
        log.error("run: guard failed, running ungated: %s: %s" % (type(e).__name__, e))
        return None


def spawn_and_wait(cmd, env, started=None):
    early = []
    child = None

    def forward(signum, frame):
        if child is None:
            early.append(signum)
            return
        try:
            child.send_signal(signum)
        except Exception:
            pass
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, forward)
    try:
        child = subprocess.Popen(cmd, env=env)
    except FileNotFoundError:
        say.tell("cpu-guard run: %s: command not found\n" % cmd[0])
        return 127
    except PermissionError:
        say.tell("cpu-guard run: %s: permission denied\n" % cmd[0])
        return 126
    for signum in early:
        forward(signum, None)
    if started is not None:
        started(child.pid)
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
    env.pop(remote.LINK_MARK, None)
    cmd = list(argv)
    started = None
    if granted is not None:
        for k, v in slots.caps_env(granted["cores"], keeper.fifo_of(granted)):
            env[k] = v
        env["CPU_GUARD_TICKET"] = granted["ticket"]
        cmd = rewrite_argv(cmd, granted["cores"])
        started = lambda pid: record_child(granted, pid)
    cause = "exited"
    try:
        rc = spawn_and_wait(cmd, env, started)
        cause = leave.cause_of(rc)
        return rc
    finally:
        if granted is not None:
            slots.drop_ticket(granted["ticket"], cause)


def execute_nested(args, argv, fifo):
    total = int(os.environ.get("CPU_GUARD_JOBS", "1"))
    asked = args.cores or 1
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


def execute_remote(granted, args, argv, assessment):
    try:
        return remote.execute(granted, argv, assessment, lanes.resolve_lane(args.lane), args.label or " ".join(argv))
    except remote.NotStarted as e:
        say.tell("CPU Savior: %s; waiting for a slot on this Mac instead.\n" % e)
        log.error("run: %s; running locally" % e)
        slots.drop_ticket(granted["ticket"])
        args.resume_ticket = None
        why = str(e) if isinstance(e, remote.Refused) else "copy to %s failed" % granted["remote"]["peer"]
        local = offload.stay(why, "no")
        kept = {"seq": granted["seq"], "since_ts": granted["since_ts"] - granted["waited"]}
        try:
            return execute_local(acquire_slot(args, argv, local, kept), argv)
        except errors.Interrupted as stopped:
            return 128 + stopped.signum
    finally:
        slots.drop_ticket(granted["ticket"])


def run(args, tail):
    if tail is None:
        say.tell("cpu-guard run: put the command after --\n")
        return 2
    if not tail:
        say.tell("cpu-guard run: nothing to run. Usage: cpu-guard run [--lane L] -- CMD ...\n")
        return 2
    if os.environ.get("CPU_GUARD_HELD") == "1" and os.environ.get("CPU_GUARD_JOBSERVER"):
        return execute_nested(args, tail, jobserver.parse_auth(os.environ["CPU_GUARD_JOBSERVER"]))
    linked = remote.LINK_MARK in os.environ
    try:
        if not args.resume_ticket and not savior.present():
            return remote.refuse() if linked else execute_local(None, tail)
        assessment = assess_job(args, tail)
        granted = acquire_slot(args, tail, assessment)
        if granted is None and linked and not savior.present():
            return remote.refuse()
    except errors.Interrupted as e:
        return 128 + e.signum
    except errors.GuardError as e:
        say.tell("cpu-guard run: %s\n" % e)
        return 2
    if granted is not None and granted.get("remote"):
        return execute_remote(granted, args, tail, assessment)
    return execute_local(granted, tail)
