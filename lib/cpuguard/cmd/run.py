import os
import re
import signal
import subprocess
import sys

from cpuguard import errors, home, lanes, log, slots, store
from cpuguard.cmd import jobargs, leave


NAME = "run"
_JVAL = re.compile(r"^\d+$")


def add(subparsers):
    r = subparsers.add_parser("run", help="Wait, run a command, give the slot back",
                              description="Wait for a slot, run the command, pass its exit code on. Usage: run [--lane L] -- CMD ...")
    jobargs.add_identity(r)
    jobargs.add_size(r)


def rewrite_argv(argv, jobs):
    out = []
    i = 0
    j = str(jobs)
    while i < len(argv):
        a = argv[i]
        if re.match(r"^-j\d+$", a):
            out.append("-j" + j)
        elif a in ("-j", "--jobs", "-jobs") and i + 1 < len(argv) and _JVAL.match(argv[i + 1]):
            out.extend([a, j])
            i += 1
        elif re.match(r"^--jobs=\d+$", a):
            out.append("--jobs=" + j)
        else:
            out.append(a)
        i += 1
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


def execute_local(granted, argv):
    env = os.environ.copy()
    cmd = list(argv)
    if granted is not None:
        for k, v in slots.caps_env(granted["cores"]):
            env[k] = v
        env["CPU_GUARD_TICKET"] = granted["ticket"]
        cmd = rewrite_argv(cmd, granted["cores"])
    child = None
    rc = 0
    cause = "exited"
    try:
        try:
            child = subprocess.Popen(cmd, env=env)
        except FileNotFoundError:
            sys.stderr.write("cpu-guard run: %s: command not found\n" % cmd[0])
            return 127
        except PermissionError:
            sys.stderr.write("cpu-guard run: %s: permission denied\n" % cmd[0])
            return 126
        if granted is not None:
            try:
                with store.locked(timeout=3.0):
                    state = store.load_state()
                    for r in state["running"]:
                        if r["ticket"] == granted["ticket"] and child.pid not in r["pids"]:
                            r["pids"].append(child.pid)
                    store.atomic_write(home.path_of("state.json"), state)
            except Exception as e:
                log.error("run: could not record child pid %s: %s" % (child.pid, e))

        def forward(signum, frame):
            try:
                child.send_signal(signum)
            except Exception:
                pass
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, forward)
        rc = child.wait()
        cause = leave.cause_of(rc if rc >= 0 else 128 + (-rc))
    finally:
        if granted is not None:
            slots.drop_ticket(granted["ticket"], cause)
    return rc if rc >= 0 else 128 + (-rc)


def run(args, tail):
    if tail is None:
        sys.stderr.write("cpu-guard run: put the command after --\n")
        return 2
    if not tail:
        sys.stderr.write("cpu-guard run: nothing to run. Usage: cpu-guard run [--lane L] -- CMD ...\n")
        return 2
    try:
        granted = acquire_slot(args, tail)
    except errors.Interrupted as e:
        return 128 + e.signum
    return execute_local(granted, tail)
