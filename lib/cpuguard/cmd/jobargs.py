import argparse

from cpuguard import lanes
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


def sofia_flag(args):
    return args.sofia or lanes.env_sofia()
