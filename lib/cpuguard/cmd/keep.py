import argparse
import os

from cpuguard import keeper_loop


NAME = "keep"


def add(subparsers):
    kp = subparsers.add_parser("keep", help=argparse.SUPPRESS, description="Internal: the keeper process of one running job.")
    kp.add_argument("--ticket", required=True, help="Ticket of the running job")
    kp.add_argument("--daemon", action="store_true", help="Detach first (double fork)")


def run(args, tail):
    if args.daemon and os.fork():
        os._exit(0)
    keeper_loop.serve(args.ticket)
    return 0
