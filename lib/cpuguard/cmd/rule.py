import json
import sys

from cpuguard import home, log, rules, say, store


NAME = "rule"
ACTION = "rule_cmd"


def add(subparsers):
    ru = subparsers.add_parser("rule", help="Custom rules: more commands the door gates",
                               description="Commands that match a rule wait in line like a build (kind custom). Stored in config.json; this is the only writer.")
    rsub = ru.add_subparsers(dest="rule_cmd", metavar="ACTION")
    ra = rsub.add_parser("add", help="Gate a command", description="Gate every command whose program is NAME, or whose command line matches GLOB (no wildcard = contains).")
    g = ra.add_mutually_exclusive_group(required=True)
    g.add_argument("--comm", metavar="NAME", help="Program name, e.g. ffmpeg")
    g.add_argument("--match", metavar="GLOB", help="Glob on the command line, e.g. '*render.py*'")
    ra.add_argument("--label", help="A note about why")
    ra.add_argument("--json", action="store_true", help="Print the rule as JSON")
    rl = rsub.add_parser("ls", help="List rules", description="List the custom rules.")
    rl.add_argument("--json", action="store_true", help="Machine view")
    rr = rsub.add_parser("rm", help="Remove a rule", description="Remove a custom rule by id (see rule ls).")
    rr.add_argument("id", help="Rule id, e.g. r-1")


def run(args, tail):
    if args.rule_cmd == "ls":
        with store.locked():
            config = store.load_config()
        valid = rules.config_rules(config)
        if args.json:
            sys.stdout.write(json.dumps({"rules": valid}) + "\n")
            return 0
        if not valid:
            sys.stdout.write("(no custom rules)\n")
        for r in valid:
            what = ("comm " + r["comm"]) if "comm" in r else ("match " + r["match"])
            sys.stdout.write("%-6s %s%s\n" % (r["id"], what, ("   # " + r["label"]) if r.get("label") else ""))
        if len(config["rules"]) != len(valid):
            sys.stdout.write("(%d malformed rule(s) ignored, see %s)\n" % (len(config["rules"]) - len(valid), log.log_paths()[0]))
        return 0
    with store.locked():
        config = store.load_config()
        stored = config["rules"]
        if args.rule_cmd == "rm":
            keep = [r for r in stored if not (isinstance(r, dict) and r.get("id") == args.id)]
            if len(keep) == len(stored):
                sys.stderr.write("cpu-guard: no rule %s\n" % args.id)
                return 1
            config["rules"] = keep
            store.atomic_write(home.path_of("config.json"), config)
            log.info("rule removed %s" % args.id)
            sys.stdout.write("removed %s\n" % args.id)
            return 0
        kind, value = ("comm", args.comm) if args.comm is not None else ("match", args.match)
        value = value.strip()
        if not value:
            sys.stderr.write("cpu-guard: rule add: the %s is empty\n" % kind)
            return 2
        same = [v["id"] for v in rules.config_rules(config) if v.get(kind) == value]
        found = [r for r in stored if isinstance(r, dict) and same and r.get("id") == same[0]][:1]
        found = found[0] if found else None
        if found is None:
            config["rule_seq"] += 1
            found = {"id": "r-%d" % config["rule_seq"], kind: value, "label": (args.label or "").strip(), "added": say.now_iso()}
            config["rules"] = stored + [found]
            store.atomic_write(home.path_of("config.json"), config)
            log.info("rule added %s %s=%r label=%r" % (found["id"], kind, value, found["label"]))
        if args.json:
            sys.stdout.write(json.dumps(found) + "\n")
        else:
            sys.stdout.write("%s\n" % found["id"])
    return 0
