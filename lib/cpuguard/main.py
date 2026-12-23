import argparse
import sys

from cpuguard import admission, cap, claim, cleanup, disk, errors, grants, history, home, jobserver, keeper, keeper_loop, knobs, lanes, log, machine, meter, offload, peers, procs, proctable, qualify, reload, remote, rules, say, savior, slotfiles, slots, status, store, sweep, tally, transport, tree, usage, wake
from cpuguard.cmd import adopt as cmd_adopt
from cpuguard.cmd import enter as cmd_enter
from cpuguard.cmd import keep as cmd_keep
from cpuguard.cmd import lane as cmd_lane
from cpuguard.cmd import link as cmd_link
from cpuguard.cmd import leave as cmd_leave
from cpuguard.cmd import meter as cmd_meter
from cpuguard.cmd import pool as cmd_pool
from cpuguard.cmd import procs as cmd_procs
from cpuguard.cmd import rule as cmd_rule
from cpuguard.cmd import run as cmd_run
from cpuguard.cmd import status as cmd_status


COMMANDS = [cmd_enter, cmd_leave, cmd_run, cmd_status, cmd_lane, cmd_pool, cmd_adopt, cmd_procs, cmd_rule, cmd_keep, cmd_link, cmd_meter]


class GuardParser(argparse.ArgumentParser):
    def error(self, message):
        log.error("%s: bad arguments, nothing was run: %s (argv: %s)" % (self.prog, message, " ".join(sys.argv[1:])[:200]))
        super().error(message)


def build_parser():
    p = GuardParser(prog="cpu-guard", description="CPU Savior. Heavy jobs wait in line.",
                                epilog="Logs: ~/.cpu-guard/logs/cpu-guard.log and door-errors.log")
    p.add_argument("--version", action="version", version=home.version(), help="Print the version")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")
    for command in COMMANDS:
        command.add(sub)
    return p


def split_tail(argv):
    if "--" in argv and "run" in argv[:argv.index("--")]:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    reload.remember_argv(argv)
    if argv[:1] == ["--supports-resume"]:
        unknown = reload.unknown_options(build_parser(), argv[1:])
        if unknown:
            log.error("--supports-resume: this version cannot resume a waiter that uses %s" % unknown)
            say.tell("cpu-guard: this version cannot resume a waiter that uses %s\n" % unknown)
            return 1
        say.out(reload.RESUME_PROTOCOL + "\n")
        return 0
    argv, tail = split_tail(argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0
    command = [c for c in COMMANDS if c.NAME == args.cmd][0]
    action = getattr(command, "ACTION", None)
    if action and not getattr(args, action):
        parser.parse_args([args.cmd, "--help"])
    try:
        return command.run(args, tail)
    except SystemExit:
        raise
    except BaseException as e:
        log.error("%s failed: %s: %s" % (args.cmd, type(e).__name__, e))
        say.tell("cpu-guard: %s failed: %s\nLog: %s\n" % (args.cmd, e, log.log_paths()[0]))
        return 1
