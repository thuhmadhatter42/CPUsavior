import argparse

from cpuguard.cmd import argtypes


def add_identity(parser):
    parser.add_argument("--lane", help="Lane name (default: repo name)")
    parser.add_argument("--who", help="Session id, 8 characters")
    parser.add_argument("--label", help="What the job is")


def add_size(parser):
    parser.add_argument("--cores", type=argtypes.posint, help="Cores this job needs (default: the lane's)")
    parser.add_argument("--resume-ticket", help=argparse.SUPPRESS)
