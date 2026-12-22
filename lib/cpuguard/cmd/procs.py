import json
import sys

from cpuguard import log, procs


NAME = "procs"


def add(subparsers):
    pr = subparsers.add_parser("procs", help="Processes linked to the agent that started them",
                               description="One snapshot: every process attributed to the nearest claude process above it (one agent), "
                                           "or, once its parent has exited, to the live agent whose session id it inherited, "
                                           "with its folder, lane, CPU, memory, and how much of it runs inside an admitted job (in line) "
                                           "or outside. Read only. --json is the machine view (docs/procs-schema.json).")
    pr.add_argument("--json", action="store_true", help="Machine view, one JSON line")


def run(args, tail):
    try:
        data = procs.collect_procs()
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        log.error("procs failed: %s: %s" % (type(e).__name__, e))
        msg = "%s: %s" % (type(e).__name__, e)
        if args.json:
            sys.stdout.write(json.dumps({"error": msg}) + "\n")
        else:
            sys.stderr.write("cpu-guard: procs failed: %s\nLog: %s\n" % (msg, log.log_paths()[0]))
        return 0
    if args.json:
        sys.stdout.write(json.dumps(data) + "\n")
        return 0
    out = ["CPU Savior procs · %d logical CPUs · load %s" % (data["logical_cpus"], " ".join("%.1f" % x for x in data["load"])), ""]
    out.append("Agents (a Claude session and everything it started)")
    if not data["agents"]:
        out.append("  (none)")
    for a in data["agents"]:
        out.append("  %6d  %-12s %6.0f%% cpu (%.0f in line, %.0f outside)  %5d MB  %3d procs  %s" % (
            a["claude_pid"], a["lane"] or "-", a["cpu"], a["gated_cpu"], a["ungated_cpu"], a["rss_mb"], a["procs"], a["folder"] or "-"))
        for t in a["top"][:3]:
            out.append("          %-28s x%-3d %6.0f%%  %5d MB  %s" % (t["comm"][:28], t["count"], t["cpu"], t["rss_mb"], t["gate_rule"] or ("Claude Code itself" if t["kind"] == "agent-runtime" else "not gated")))
    out.append("")
    out.append("Everything else")
    for o in data["other"]:
        out.append("  %6d  %-28s %6.1f%%  %5d MB" % (o["pid"], o["comm"][:28], o["cpu"], o["rss_mb"]))
    sys.stdout.write("\n".join(out) + "\n")
    return 0
