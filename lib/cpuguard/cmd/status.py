import json

from cpuguard import say, status


NAME = "status"


def add(subparsers):
    s = subparsers.add_parser("status", help="Show pool, lanes, running, line", description="Show the pool, lanes, running jobs and the line.")
    s.add_argument("--json", action="store_true", help="Machine view, one JSON line")


def run(args, tail):
    s = status.snapshot()
    if args.json:
        say.out(json.dumps(s) + "\n")
        return 0
    say.out(status.render(s))
    return 0
