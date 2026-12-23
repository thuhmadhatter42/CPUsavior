from cpuguard import admission, home, knobs, log, say, store
from cpuguard.cmd import argtypes


NAME = "pool"
ACTION = "pool_cmd"


def add(subparsers):
    pl = subparsers.add_parser("pool", help="Set the pool, the reserve and the load and memory gates", description="Cores the guard hands out, the cores held back for J, the CPU busy the head of the line waits under while a job runs, and the memory pressure it waits under.")
    psub = pl.add_subparsers(dest="pool_cmd", metavar="ACTION")
    ps = psub.add_parser("set", help="Set the pool size", description="Pool size, or 'auto' (the calculated pool, the smaller of logical CPUs and RAM in GB / 2, minus the reserve).")
    ps.add_argument("n", type=argtypes.pool_arg, metavar="N", help="Cores, or auto")
    psub.add_parser("auto", help="Back to the calculated pool", description="Clear an explicit pool; use min(logical CPUs, floor(RAM GB / 2)) minus the reserve.")
    pg = psub.add_parser("set-load", help="Set the load gate", description="Off by default. On, while a job is running the head of the line waits until measured CPU busy (user + system) is under N percent. With nothing running it goes in at any load. auto = the share of cores outside the reserve.")
    pg.add_argument("n", type=argtypes.load_arg, metavar="N", help="CPU busy percent 1-100, auto or off")
    pm = psub.add_parser("set-memory", help="Set the memory gate", description="Default warn. While a job is running the head of the line waits while macOS memory pressure (kern.memorystatus_vm_pressure_level) is at the chosen level or worse: warn = warn and critical, critical = only critical, off = never. With nothing running it goes in at any pressure. Running jobs are never touched.")
    pm.add_argument("mode", choices=knobs.MEMORY_GATES, metavar="MODE", help="off, warn or critical")
    pf = psub.add_parser("set-start-fraction", help="Free share a job needs to start", description="Default 0.5. With a job running, the head of the line goes in when this share of its cores is free (idle cores minus the reserve minus the cores of jobs started in the last 30 s). 1.0 = all of its cores.")
    pf.add_argument("f", type=argtypes.range_arg(knobs.START_FRACTION_RANGE, "a fraction"), metavar="F", help="0.5 to 1.0")
    pc = psub.add_parser("set-ceiling", help="Most cores running jobs count for together", description="Default 2.0. With a job running, the head of the line waits while the cores running jobs count for plus its own would pass this many times the pool. A job counts for the cores it booked for its first 120 s, then for its recent use. A bound on how many jobs start at once; real use is the free-cores check.")
    pc.add_argument("f", type=argtypes.range_arg(knobs.CEILING_FACTOR_RANGE, "a factor"), metavar="F", help="1.0 to 3.0")
    pr = psub.add_parser("set-mem-reserve", help="RAM kept for J", description="RAM in GB that jobs never plan into (default auto = a sixteenth of the Mac's RAM). A job waits at the door when its RAM would not fit above this.")
    pr.add_argument("gb", type=argtypes.reserve_gb_arg, metavar="GB", help="GB, or auto")
    pb = psub.add_parser("set-backfill", help="Let small jobs start beside a waiting head", description="safe (default): a job behind a waiting head starts only when the head would still fit after it. easy: also when it should end before the head could start, judged from past runs. off: strict line. The head is never delayed; if backfilled jobs ever hold it, no more start until it is in.")
    pb.add_argument("mode", choices=knobs.BACKFILL_MODES, metavar="MODE", help="off, safe or easy")
    pv = psub.add_parser("reserve", help="Cores held back for J", description="Cores the auto pool keeps free for J (default 2). The auto pool is the calculated pool minus this. A pool set by hand is taken as given.")
    pv.add_argument("n", type=argtypes.reserve_arg, metavar="N", help="Cores, 0 or more")


def run(args, tail):
    with store.locked():
        config = store.load_config()
        if args.pool_cmd == "set-load":
            config["load_gate"] = None if args.n == "off" else args.n
            store.atomic_write(home.path_of("config.json"), config)
            log.info("load gate set %s (%s)" % (knobs.load_gate_mode(config), knobs.busy_limit(config)))
            return 0
        if args.pool_cmd == "set-ceiling":
            config["ceiling_factor"] = args.f
            store.atomic_write(home.path_of("config.json"), config)
            log.info("ceiling set %g x pool (%d)" % (knobs.ceiling_factor(config), admission.ceiling(config, knobs.pool_size(config))))
            return 0
        if args.pool_cmd == "set-start-fraction":
            config["start_fraction"] = args.f
            store.atomic_write(home.path_of("config.json"), config)
            log.info("start fraction set %g" % knobs.start_fraction(config))
            return 0
        if args.pool_cmd == "set-mem-reserve":
            config["mem_reserve_gb"] = None if args.gb == "auto" else args.gb
            store.atomic_write(home.path_of("config.json"), config)
            log.info("RAM reserve set %.1f GB (%s)" % (knobs.mem_reserve_gb(config), "auto" if args.gb == "auto" else "set"))
            return 0
        if args.pool_cmd == "set-backfill":
            config["backfill"] = args.mode
            store.atomic_write(home.path_of("config.json"), config)
            log.info("backfill set %s" % knobs.backfill_mode(config))
            return 0
        if args.pool_cmd == "set-memory":
            config["memory_gate"] = args.mode
            store.atomic_write(home.path_of("config.json"), config)
            log.info("memory gate set %s" % knobs.memory_gate_mode(config))
            return 0
        if args.pool_cmd == "reserve":
            if args.n >= knobs.calculated_pool():
                say.tell("cpu-guard: reserve %d leaves no cores of the calculated %d\n" % (args.n, knobs.calculated_pool()))
                return 1
            config["reserve"] = args.n
            store.atomic_write(home.path_of("config.json"), config)
            log.info("reserve set %d (auto pool %d)" % (args.n, knobs.auto_pool(config)))
            return 0
        auto = args.pool_cmd == "auto" or args.n == "auto"
        config["pool"] = None if auto else args.n
        store.atomic_write(home.path_of("config.json"), config)
        log.info("pool set %s" % ("auto (%d)" % knobs.auto_pool(config) if auto else config["pool"]))
    return 0
