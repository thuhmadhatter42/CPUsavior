import os
import shlex
import sys

from cpuguard import errors, home, keeper, lanes, log, proctable, slots
from cpuguard.cmd import argtypes, jobargs, leave


NAME = "enter"


def add(subparsers):
    e = subparsers.add_parser("enter", help="Get in line, then print exports", description="Wait for a slot, then print export lines.")
    jobargs.add_identity(e)
    e.add_argument("--holder", type=argtypes.holder_arg, help="Shell pid that owns the slot")
    jobargs.add_size(e)
    jobargs.add_sofia(e)


def run(args, tail):
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return 0
    slots.install_signal_raiser()
    try:
        lane = lanes.resolve_lane(args.lane)
        holder = args.holder or (0 if args.resume_ticket else proctable.default_holder())
        granted = slots.acquire(lane, args.who or "", args.label or "", holder, args.cores, args.resume_ticket, args.mem, args.kind)
        if granted is None:
            return 0
        exports = "export CPU_GUARD_TICKET=%s " % granted["ticket"] + " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in slots.caps_env(granted["cores"], keeper.fifo_of(granted)))
        prefix = ""
        if os.environ.get("CPU_GUARD_HOME"):
            prefix = "CPU_GUARD_HOME=%s " % shlex.quote(os.environ["CPU_GUARD_HOME"])
        leave_cmd = "%s%s leave --ticket %s" % (prefix, shlex.quote(home.entry_path()), granted["ticket"])
        disarm = "trap - EXIT %s" % " ".join(name for name, _ in leave.SIGNAL_TRAPS)
        lines = ["trap %s EXIT" % shlex.quote("__cg_rc=$?; %s; %s --rc $__cg_rc; unset __cg_rc" % (disarm, leave_cmd))]
        for name, rc in leave.SIGNAL_TRAPS:
            lines.append("trap %s %s" % (shlex.quote("%s; %s --rc %d; exit %d" % (disarm, leave_cmd, rc, rc)), name))
        trap = "\n".join(lines)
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
