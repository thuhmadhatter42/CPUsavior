import argparse

from cpuguard import lanes
from cpuguard.cmd import argtypes


def add_identity(parser):
    parser.add_argument("--lane", help="Lane name (default: repo name)")
    parser.add_argument("--who", help="Session id, 8 characters")
    parser.add_argument("--label", help="What the job is")


def add_size(parser):
    parser.add_argument("--cores", type=argtypes.posint, help="Cores this job needs (default: the lane's)")
    parser.add_argument("--resume-ticket", help=argparse.SUPPRESS)


def add_sofia(parser):
    parser.add_argument("--sofia", choices=lanes.SOFIA_MODES, default="auto", help="yes = may run on Sofia, no = stays here, auto = follow the lane and the default")
