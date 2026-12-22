import sys

from cpuguard import home, knobs, lanes, log, store
from cpuguard.cmd import argtypes


NAME = "lane"
ACTION = "lane_cmd"


def add(subparsers):
    ln = subparsers.add_parser("lane", help="Set or remove a lane", description="Lane cores, priority and door.")
    lsub = ln.add_subparsers(dest="lane_cmd", metavar="ACTION")
    ls = lsub.add_parser("set", help="Set cores, priority, door", description="Set a lane's cores, priority or door. Applies to the next job.")
    ls.add_argument("name", help="Lane name")
    ls.add_argument("--cores", type=argtypes.posint, help="Cores per job, 1 or more")
    ls.add_argument("--priority", choices=lanes.PRIORITIES, help="high, normal or low")
    ls.add_argument("--door", choices=lanes.DOORS, help="closed = jobs wait")
    ls.add_argument("--mem", type=argtypes.mem_arg, metavar="GB", help="RAM per job in GB, or auto (takes effect with the RAM feature in 0.2.0)")
    ls.add_argument("--sofia", type=argtypes.sofia_mode, metavar="yes|no|auto", help="auto, yes or no: may this lane's jobs run on Sofia")
    ls.add_argument("--offload", choices=lanes.OFFLOAD_MODES, help="What may go to a linked Mac: off, tests (default) or all (tests and builds)")
    back = ls.add_mutually_exclusive_group()
    back.add_argument("--return", dest="returns", action="append", type=argtypes.return_path, metavar="PATH", help="A file or glob in the repo to copy back from Sofia after this lane's jobs (repeatable; replaces the list)")
    back.add_argument("--no-return", dest="no_returns", action="store_true", help="Copy nothing back for this lane")
    lr = lsub.add_parser("rm", help="Remove a lane", description="Remove a lane. It comes back with defaults on its next job.")
    lr.add_argument("name", help="Lane name")


def run(args, tail):
    with store.locked():
        config = store.load_config()
        if args.lane_cmd == "rm":
            if args.name in config["lanes"]:
                del config["lanes"][args.name]
                store.atomic_write(home.path_of("config.json"), config)
                log.info("lane removed %s" % args.name)
            else:
                sys.stderr.write("cpu-guard: no lane %s\n" % args.name)
                return 1
            return 0
        lanes.ensure_lane(config, args.name)
        lane = config["lanes"][args.name]
        if args.cores is not None:
            lane["cores"] = args.cores
        if args.priority is not None:
            lane["priority"] = args.priority
        if args.door is not None:
            lane["door"] = args.door
        if args.mem is not None:
            lane["mem_gb"] = None if args.mem == "auto" else args.mem
        if args.offload is not None:
            lane["offload"] = args.offload
        if args.sofia is not None:
            lane["sofia"] = args.sofia
        if args.returns or args.no_returns:
            lane["offload_return"] = args.returns or []
        store.atomic_write(home.path_of("config.json"), config)
        log.info("lane set %s cores=%s priority=%s door=%s" % (args.name, lane.get("cores"), lane.get("priority"), lane.get("door")))
        pool = knobs.pool_size(config)
        for r in store.load_state()["running"]:
            nxt = lanes.lane_need(config, args.name, pool)
            if r["lane"] == args.name and not r.get("asked") and nxt != r["cores"]:
                msg = "lane %s: %s keeps %d cores until it ends; its next run gets %d" % (args.name, r["ticket"], r["cores"], nxt)
                log.info(msg)
                sys.stdout.write(msg + "\n")
    return 0
