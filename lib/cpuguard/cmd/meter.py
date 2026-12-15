import json
import os
import sys
import time

from cpuguard import home, knobs, log, machine, meter, store
from cpuguard.cmd import argtypes


NAME = "meter"
ACTION = "meter_cmd"


def add(subparsers):
    mt = subparsers.add_parser("meter", help="Meter all CPU use, lower hot agent processes", description="Who uses the CPU, by class, and (when the knob is on) nice +10 for an agent's process that skips the door and runs hot. Never stops anything, never touches J's apps or the system.")
    msub = mt.add_subparsers(dest="meter_cmd", metavar="ACTION")
    tk = msub.add_parser("tick", help="Read the Mac once and lower hot agent processes", description="One pass: sample every process, class it, count how long each agent process has been at or above the renice cores, and set nice 10 on those past the time. The app calls it every 10 s. --dry-run writes nothing and lowers nothing.")
    tk.add_argument("--json", action="store_true", help="Machine view, one JSON line")
    tk.add_argument("--dry-run", action="store_true", help="Report what would be lowered; change nothing")
    st = msub.add_parser("set", help="Turn lowering on or off, set its threshold", description="Renice knob. Default on: an agent's process at or above CORES of one core for AFTER seconds, outside the door, gets nice +10. One way: nothing here can raise it back.")
    st.add_argument("--renice", choices=("on", "off"), help="on or off")
    st.add_argument("--cores", type=argtypes.renice_cores_arg, metavar="X", help="Cores of use that count as hot (default 0.8)")
    st.add_argument("--after", type=argtypes.renice_after_arg, metavar="S", help="Seconds hot before lowering (default 60)")


def set_knob(args):
    if args.renice is None and args.cores is None and args.after is None:
        sys.stderr.write("cpu-guard: meter set needs --renice, --cores or --after\n")
        return 1
    with store.locked():
        config = store.load_config()
        cfg = dict(knobs.RENICE_DEFAULT, **config.get("renice", {}))
        for key, value in (("mode", args.renice), ("cores", args.cores), ("after_s", args.after)):
            if value is not None:
                cfg[key] = value
        config["renice"] = cfg
        store.atomic_write(home.path_of("config.json"), config)
    log.info("renice set %s, %g cores for %d s" % (cfg["mode"], cfg["cores"], cfg["after_s"]))
    return 0


def pass_once(dry_run):
    mine = os.getuid()
    rows = meter.read_rows(mine)
    now = time.time()
    logical = machine.logical_cpus()
    if dry_run:
        config, state = store.load_config(heal=False), store.load_state(heal=False)
        return meter.report(meter.tick(rows, config, state, now, mine, logical, dry_run=True), config, True)
    with store.locked():
        config, state = store.load_config(), store.load_state()
        result = meter.tick(rows, config, state, now, mine, logical)
        state["meter"] = result["meter"]
        store.atomic_write(home.path_of("state.json"), state)
    return meter.report(result, config, False)


def run_tick(args):
    try:
        data = pass_once(args.dry_run)
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        log.error("meter tick failed: %s: %s" % (type(e).__name__, e))
        msg = "%s: %s" % (type(e).__name__, e)
        if args.json:
            sys.stdout.write(json.dumps({"error": msg}) + "\n")
        else:
            sys.stderr.write("cpu-guard: meter tick failed: %s\nLog: %s\n" % (msg, log.log_paths()[0]))
        return 0
    if args.json:
        sys.stdout.write(json.dumps(data) + "\n")
        return 0
    out = ["renice %s%s · lowered today %d" % (data["renice"], " (dry run)" if data["dry_run"] else "", data["reniced_today"])]
    out.extend("  %-15s %6.2f cores" % (k, v) for k, v in data["classes"].items())
    for e in data["lowered"] + data["would_lower"]:
        out.append("  %s pid %d %s" % ("would lower" if data["dry_run"] else "lowered", e["pid"], e["comm"]))
    sys.stdout.write("\n".join(out) + "\n")
    return 0


def run(args, tail):
    return set_knob(args) if args.meter_cmd == "set" else run_tick(args)
