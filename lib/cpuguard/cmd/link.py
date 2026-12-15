import sys

from cpuguard import cleanup, home, knobs, log, peers, store
from cpuguard.cmd import argtypes


NAME = "link"
ACTION = "link_cmd"


def add(subparsers):
    lk = subparsers.add_parser("link", help="Linked Macs: Sofia", description="Send test jobs to a second Mac when this one is full. The cap is a hard ceiling: a linked Mac never goes above it, counting its own work.")
    sub = lk.add_subparsers(dest="link_cmd", metavar="ACTION")
    a = sub.add_parser("add", help="Link a Mac", description="Link a Mac by its ssh host name.")
    a.add_argument("name", help="Name, letters, digits, - and _")
    a.add_argument("--host", required=True, help="ssh host (Tailscale name)")
    a.add_argument("--offer", choices=knobs.LINK_OFFERS, default="all", help="Most this Mac is offered: tests or all")
    r = sub.add_parser("rm", help="Unlink a Mac", description="Unlink a Mac. Refused while temp folders are still waiting to be cleaned on it.")
    r.add_argument("name")
    sub.add_parser("ls", help="List linked Macs", description="Linked Macs and what the last look at each found.")
    c = sub.add_parser("check", help="Look at one Mac now", description="Read the Mac now: reachable, arch, Swift, guard, Trash size. Exit 0 when it can take jobs.")
    c.add_argument("name")
    f = sub.add_parser("refresh", help="Re-read the linked Macs", description="Read every linked Mac (or one) if its last look is older than 15 s, and retry cleaning its temp folders.")
    f.add_argument("name", nargs="?")
    sw = sub.add_parser("sofia", help="Switch every offload on or off", description="The global switch. Off: no job goes to a linked Mac.")
    sw.add_argument("state", choices=("on", "off"))
    d = sub.add_parser("set-default", help="Default for jobs", description="On: eligible jobs may go to a linked Mac unless told no. Off: only jobs and lanes that say yes.")
    d.add_argument("state", choices=("on", "off"))
    cp = sub.add_parser("set-cap", help="Hard cap, percent", description="The most of a linked Mac's cores and RAM jobs from here may bring it to, counting its own work. 75 at most.")
    cp.add_argument("percent", type=argtypes.cap_arg, metavar="N", help="1 to %d" % knobs.LINK_CAP_MAX)


def save(config, text):
    store.atomic_write(home.path_of("config.json"), config)
    log.info(text)


def set_link(args):
    with store.locked():
        config = store.load_config()
        link = knobs.link_settings(config)
        if args.link_cmd == "sofia":
            link["enabled"] = args.state == "on"
        elif args.link_cmd == "set-default":
            link["default"] = args.state == "on"
        else:
            link["cap_pct"] = args.percent
        config["link"] = link
        save(config, "link %s: %s" % (args.link_cmd, link))
    sys.stdout.write("link: enabled %s, default %s, cap %g%%\n" % ("on" if link["enabled"] else "off", "on" if link["default"] else "off", link["cap_pct"]))
    return 0


def add_link(args):
    if not peers.valid_name(args.name) or not peers.valid_host(args.host):
        sys.stderr.write("cpu-guard: link names use letters, digits, - and _; hosts may not start with -\n")
        return 2
    with store.locked():
        config = store.load_config()
        config["links"][args.name] = {"host": args.host, "enabled": True, "offer": args.offer}
        save(config, "link added %s host=%s offer=%s" % (args.name, args.host, args.offer))
    return 0


def remove_link(args):
    left = cleanup.pending().get(args.name, 0)
    if left:
        sys.stderr.write("cpu-guard: %s still has %d temp folder(s) to clean; run link refresh first\n" % (args.name, left))
        return 1
    with store.locked():
        config = store.load_config()
        if args.name not in config["links"]:
            sys.stderr.write("cpu-guard: no link %s\n" % args.name)
            return 1
        del config["links"][args.name]
        save(config, "link removed %s" % args.name)
    return 0


def describe(name, peer):
    if peer is None:
        return "%s: not looked at yet" % name
    if not peer["reachable"]:
        return "%s: %s" % (name, peer["unusable"])
    state = "usable" if not peer["unusable"] else peer["unusable"]
    return "%s: %s, %s, macOS %s, Swift %s, guard %s, %d running, %d waiting, %.0f GB disk free" % (
        name, state, peer["arch"], peer["os"], peer["swift"] or "none", peer["version"], peer["running"], peer["waiting"], peer["disk_free_gb"])


def refresh_links(config, only, force):
    names = [only] if only else sorted(config["links"])
    out = []
    for n in names:
        if n not in config["links"]:
            raise KeyError(n)
        host = config["links"][n]["host"]
        peer = peers.refresh(n, host, force)
        out.append((n, peer, cleanup.retry(n, host)))
    return out


def list_links(config):
    if not config["links"]:
        sys.stdout.write("no linked Macs\n")
    for n, l in sorted(config["links"].items()):
        sys.stdout.write("%s (%s, %s)\n  %s\n" % (n, l["host"], "on" if l.get("enabled", True) else "off", describe(n, peers.read(n))))
    return 0


def look(config, args):
    checking = args.link_cmd == "check"
    try:
        looked = refresh_links(config, getattr(args, "name", None), checking)
    except KeyError as e:
        sys.stderr.write("cpu-guard: no link %s\n" % e.args[0])
        return 1
    bad = 0
    for n, peer, cleaned in looked:
        sys.stdout.write(describe(n, peer) + "\n")
        if cleaned:
            sys.stdout.write("%s: cleaned %d temp folder(s)\n" % (n, cleaned))
        if checking:
            mb = peers.trash_megabytes(config["links"][n]["host"]) if peer["reachable"] else None
            sys.stdout.write("%s: Trash %s\n" % (n, "unreadable" if mb is None else "%d MB (never emptied by us)" % mb))
            bad += 1 if peer["unusable"] else 0
    return 1 if bad else 0


def run(args, tail):
    if args.link_cmd in ("sofia", "set-default", "set-cap"):
        return set_link(args)
    if args.link_cmd == "add":
        return add_link(args)
    if args.link_cmd == "rm":
        return remove_link(args)
    config = store.load_config()
    if args.link_cmd == "ls":
        return list_links(config)
    return look(config, args)
