import os

from cpuguard import slots


NAME = "leave"


def add(subparsers):
    lv = subparsers.add_parser("leave", help="Give the slot back", description="Give the slot back.")
    lv.add_argument("--ticket", help="Ticket to release (default: $CPU_GUARD_TICKET)")


def run(args, tail):
    ticket = args.ticket or os.environ.get("CPU_GUARD_TICKET")
    if not ticket:
        return 0
    slots.drop_ticket(ticket)
    return 0
