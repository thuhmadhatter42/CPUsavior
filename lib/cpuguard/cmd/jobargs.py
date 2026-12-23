import argparse

from cpuguard import admission, lanes, log
from cpuguard.cmd import argtypes


def add_identity(parser):
    parser.add_argument("--lane", help="Lane name (default: repo name)")
    parser.add_argument("--who", help="Session id, 8 characters")
    parser.add_argument("--label", help="What the job is")


def add_size(parser):
    parser.add_argument("--cores", type=argtypes.posint, help="Cores this job needs (default: the lane's)")
    parser.add_argument("--mem", type=argtypes.gb_arg, metavar="GB", help="RAM this job needs in GB (default: the lane's, what past runs used, or 2 GB a core)")
    parser.add_argument("--kind", help="What the job is (make, swift, ...): runs of one lane and kind teach the guard its RAM and time")
    parser.add_argument("--resume-ticket", help=argparse.SUPPRESS)


def add_sofia(parser):
    parser.add_argument("--sofia", type=argtypes.sofia_mode, default=None, metavar="yes|no|auto", help="yes = may run on Sofia, no = stays here, auto = follow the lane, then the default (default: $CPU_GUARD_SOFIA, else auto)")


FIRST_HELP = "Go first: ahead of all lanes; disk jobs wait; never to Sofia"
DISK_HELP = "Fills or mounts disks: one at a time, not beside a --first job"


def add_marks(parser):
    parser.add_argument("--disk", action="store_true", help=DISK_HELP)
    parser.add_argument("--first", action="store_true", help=FIRST_HELP)


def marks(args):
    return admission.marks(vars(args))


def unheld_marks(args, command):
    for mark in marks(args):
        log.warn("%s: --%s does nothing here, this shell already holds a slot" % (command, mark))


def sofia_flag(args):
    return args.sofia or lanes.env_sofia()
