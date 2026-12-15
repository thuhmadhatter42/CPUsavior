import os

from cpuguard import slots


NAME = "leave"


def add(subparsers):
    lv = subparsers.add_parser("leave", help="Give the slot back", description="Give the slot back.")
    lv.add_argument("--ticket", help="Ticket to release (default: $CPU_GUARD_TICKET)")
    lv.add_argument("--rc", type=int, help="Exit status of the job, so a failed or killed run is not learned from")


def cause_of(rc):
    if rc is None or rc == 0:
        return "exited"
    return "killed" if rc > 128 else "failed"


def run(args, tail):
    ticket = args.ticket or os.environ.get("CPU_GUARD_TICKET")
    if not ticket:
        return 0
    slots.drop_ticket(ticket, cause_of(args.rc))
    return 0
