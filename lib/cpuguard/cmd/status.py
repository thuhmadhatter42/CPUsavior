import json
import sys

from cpuguard import status


NAME = "status"


def add(subparsers):
    s = subparsers.add_parser("status", help="Show pool, lanes, running, line", description="Show the pool, lanes, running jobs and the line.")
    s.add_argument("--json", action="store_true", help="Machine view, one JSON line")


def run(args, tail):
    s = status.snapshot()
    if args.json:
        sys.stdout.write(json.dumps(s) + "\n")
        return 0
    sys.stdout.write(status.render(s))
    return 0
