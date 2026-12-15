import os
import shlex
import sys

from cpuguard import errors, home, lanes, log, offload, proctable, slots, store
from cpuguard.cmd import argtypes, jobargs


NAME = "enter"


def add(subparsers):
    e = subparsers.add_parser("enter", help="Get in line, then print exports", description="Wait for a slot, then print export lines.")
    jobargs.add_identity(e)
    e.add_argument("--holder", type=argtypes.holder_arg, help="Shell pid that owns the slot")
    jobargs.add_size(e)
    jobargs.add_sofia(e)


def enter_assessment(lane, args):
    try:
        return offload.enter_assessment(store.load_config(), lane, jobargs.sofia_flag(args))
    except Exception as e:
        log.error("enter: Sofia check failed, staying local: %s: %s" % (type(e).__name__, e))
        return None


def run(args, tail):
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return 0
    slots.install_signal_raiser()
    try:
        lane = lanes.resolve_lane(args.lane)
        holder = args.holder or (0 if args.resume_ticket else proctable.default_holder())
        granted = slots.acquire(lane, args.who or "", args.label or "", holder, args.cores, args.resume_ticket, enter_assessment(lane, args))
        exports = "export CPU_GUARD_TICKET=%s " % granted["ticket"] + " ".join("%s=%s" % kv for kv in slots.caps_env(granted["cores"]))
        prefix = ""
        if os.environ.get("CPU_GUARD_HOME"):
            prefix = "CPU_GUARD_HOME=%s " % shlex.quote(os.environ["CPU_GUARD_HOME"])
        trap = "trap %s EXIT" % shlex.quote("%s%s leave --ticket %s" % (prefix, shlex.quote(home.entry_path()), granted["ticket"]))
        sys.stdout.write(exports + "\n" + trap + "\n")
        sys.stdout.flush()
        return 0
    except errors.Interrupted as e:
        code = 128 + e.signum
        sys.stdout.write("exit %d\n" % code)
        sys.stdout.flush()
        return code
    except BaseException as e:
        log.error("enter failed, letting the job through ungated: %s: %s" % (type(e).__name__, e))
        return 0
