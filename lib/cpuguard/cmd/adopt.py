from cpuguard import home, keeper, knobs, lanes, log, proctable, say, slots, store
from cpuguard.cmd import argtypes, jobargs


NAME = "adopt"


def add(subparsers):
    ad = subparsers.add_parser("adopt", help="Count a running process against the pool",
                               description="Put an already-running process under a lane: it holds the lane's cores until it ends. Never paused, stopped or killed.")
    ad.add_argument("pid", type=argtypes.holder_arg, metavar="PID", help="Process id of the running job")
    ad.add_argument("--lane", required=True, help="Lane it counts against")
    ad.add_argument("--label", help="What the job is")
    ad.add_argument("--first", action="store_true", help=jobargs.FIRST_HELP)


def run(args, tail):
    with store.locked():
        config = store.load_config()
        state = store.load_state()
        if slots.reap(state):
            store.atomic_write(home.path_of("state.json"), state)
        if args.pid not in proctable.live_pids([args.pid]):
            say.tell("cpu-guard: process %d is not running\n" % args.pid)
            return 1
        holder = [r["ticket"] for r in state["running"] if args.pid in r["pids"]]
        if holder:
            say.tell("cpu-guard: process %d is already held by %s\n" % (args.pid, holder[0]))
            return 1
        if lanes.ensure_lane(config, args.lane):
            store.atomic_write(home.path_of("config.json"), config)
        pool = knobs.pool_size(config)
        need = lanes.lane_need(config, args.lane, pool)
        state["seq"] += 1
        ticket = "t-%d" % state["seq"]
        adopted = slots.running_entry(ticket, state["seq"], args.lane, "", lanes.clean_label(args.label or "pid %d" % args.pid), need, [args.pid], 0.0, adopted=True, marks=jobargs.marks(args))
        state["running"].append(adopted)
        store.atomic_write(home.path_of("state.json"), state)
        log.info("adopt %s lane=%s pid=%d cores=%d running=%d%s" % (ticket, args.lane, args.pid, need, len(state["running"]), " --first" if args.first else ""))
    keeper.launch(adopted)
    say.out("%s\n" % ticket)
    return 0
