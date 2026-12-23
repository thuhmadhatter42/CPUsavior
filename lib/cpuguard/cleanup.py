import json
import os
import re
import shlex
import time

from cpuguard import errors, home, log, peers, proctable, store, transport


LOCK = os.path.join("peers", "cleanup.lock")
FOLDER = "Downloads/CPU Savior"
BEFORE_0_1_15 = re.compile(r"Downloads/[^/]+ temp/t-[0-9]+-mbp")
AGED_S = 24 * 3600.0
ITEM_KEYS = ("tmp", "since_ts", "not_before")


SETTLE_S = 5


class Held(errors.GuardError):
    def __init__(self, pid, leftover):
        errors.GuardError.__init__(self, "process %s of the job is still running" % pid)
        self.pid = pid
        self.leftover = leftover


class Unknown(errors.GuardError):
    pass


def path_of(name):
    return peers.path_of(name, ".cleanup.json")


def load(name):
    path = path_of(name)
    try:
        with open(path) as f:
            items = json.load(f)["items"]
        if not isinstance(items, list) or not all(isinstance(i, dict) and all(k in i for k in ITEM_KEYS) for i in items):
            raise ValueError("items are not a list of folders")
        return items, None
    except FileNotFoundError:
        return [], None
    except (ValueError, KeyError, TypeError) as e:
        return [], "%s: %s" % (type(e).__name__, e)


def read(name, repair=False):
    items, bad = load(name)
    if bad and repair:
        path = path_of(name)
        aside = "%s.corrupt-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
        try:
            os.replace(path, aside)
        except OSError:
            aside = "(could not move aside)"
        log.warn("cleanup queue %s is corrupt (%s); moved to %s" % (path, bad, aside))
    return items


def corrupt():
    return [n for n in sorted(_names()) if load(n)[1]]


def write(name, items):
    os.makedirs(os.path.dirname(path_of(name)), exist_ok=True)
    store.atomic_write(path_of(name), {"items": items})


def safe_folder(tmp):
    parent, _, name = tmp.rpartition("/")
    if (parent != FOLDER or name in ("", ".", "..")) and not BEFORE_0_1_15.fullmatch(tmp):
        raise errors.GuardError("refusing to clean %r: not a folder in %s" % (tmp, FOLDER))
    return tmp


def leftover_text(item, name):
    job = item.get("who") or "?"
    if job.startswith("mbp-"):
        job = job[len("mbp-"):]
    return "folder kept: leftover process %s of finished job %s still running on %s" % (item["leftover"], job, name)


def set_leftover(item, pid, name):
    if pid is None:
        item.pop("leftover", None)
        return
    if item.get("leftover") != pid:
        item["leftover"] = pid
        log.warn("cleanup on %s: %s" % (name, leftover_text(item, name)))


def add(name, tmp, not_before, who=None, leftover=None, keep=None, driver=None):
    safe_folder(tmp)
    item = {"tmp": tmp, "since_ts": time.time(), "not_before": not_before}
    if who:
        item["who"] = who
    if keep:
        item["keep"] = keep
    if driver:
        item["driver"] = driver
    with store.locked(name=LOCK):
        items = read(name, repair=True)
        for old in items:
            if old["tmp"] == tmp:
                item["since_ts"] = old["since_ts"]
                if old.get("warned"):
                    item["warned"] = True
                if old.get("who") and not who:
                    item["who"] = old["who"]
                if old.get("leftover"):
                    item["leftover"] = old["leftover"]
                if old.get("keep") and not keep:
                    item["keep"] = old["keep"]
        set_leftover(item, leftover, name)
        items = [i for i in items if i["tmp"] != tmp]
        items.append(item)
        write(name, items)
    log.info("cleanup queued on %s: %s" % (name, tmp))


def keep(name, tmp, who, note):
    add(name, tmp, time.time(), who, keep=note)


def fetch_note(why, name, host, tmp, ticket):
    fetch = "rsync -a -s -L %s %s" % (shlex.quote("%s:%s/" % (host, tmp)), shlex.quote("%s-results-%s/" % (name, ticket)))
    return "%s: results of %s are kept on %s in ~/%s; fetch: %s" % (why, ticket, name, tmp, fetch)


def driven(item):
    pid = item.get("driver")
    if not pid:
        return False
    try:
        return pid in proctable.live_pids([pid])
    except errors.GuardError as e:
        log.error("cleanup: cannot tell whether pid %s still drives %s: %s" % (pid, item["tmp"], e))
        return True


def owe(name, tmp):
    with store.locked(timeout=10.0, name=LOCK):
        items = read(name, repair=True)
        found = [i for i in items if i["tmp"] == tmp]
        if not found:
            raise errors.GuardError("%s is not in the cleanup queue of %s" % (tmp, name))
        for i in found:
            i["results"] = True
        write(name, items)


def keep_orphans(name, host):
    with store.locked(timeout=10.0, name=LOCK):
        items = read(name, repair=True)
        lost = [i for i in items if i.get("results") and not i.get("keep") and not driven(i)]
        for i in lost:
            ticket = i.get("who", "")[len("mbp-"):] or "?"
            i["keep"] = fetch_note("the run on this Mac ended before the copy-back", name, host, i["tmp"], ticket)
            log.error("cleanup on %s: %s" % (name, i["keep"]))
        if lost:
            write(name, items)


def forget(name, tmp):
    with store.locked(timeout=10.0, name=LOCK):
        items = read(name, repair=True)
        left = [i for i in items if i["tmp"] != tmp]
        if len(left) != len(items):
            write(name, left)


def aged():
    out = []
    now = time.time()
    for name in sorted(pending()):
        for item in [i for i in load(name)[0] if not driven(i)]:
            age = now - item["since_ts"]
            if item.get("keep"):
                out.append({"peer": name, "tmp": item["tmp"], "age_h": round(age / 3600.0, 1), "note": item["keep"]})
            elif item.get("leftover"):
                out.append({"peer": name, "tmp": item["tmp"], "age_h": round(age / 3600.0, 1), "note": leftover_text(item, name)})
            elif age > AGED_S:
                out.append({"peer": name, "tmp": item["tmp"], "age_h": round(age / 3600.0, 1),
                            "note": "not cleaned yet: waiting for %s to be reachable and to show the job gone" % name})
    return out


def warn_aged(name):
    now = time.time()
    with store.locked(timeout=10.0, name=LOCK):
        items = read(name, repair=True)
        fresh = [i for i in items if now - i["since_ts"] > AGED_S and not i.get("warned") and not i.get("keep") and not driven(i)]
        if fresh:
            for i in fresh:
                i["warned"] = True
            write(name, items)
    for i in fresh:
        log.warn("cleanup on %s: %s has waited %.0f h and is still there" % (name, i["tmp"], (now - i["since_ts"]) / 3600.0))


def _names():
    folder = os.path.join(home.guard_home(), "peers")
    if not os.path.isdir(folder):
        return []
    return [f[:-len(".cleanup.json")] for f in sorted(os.listdir(folder)) if f.endswith(".cleanup.json")]


def pending():
    return dict((n, len([i for i in load(n)[0] if not driven(i)])) for n in _names())


def trash_folder(host, peer, tmp):
    safe_folder(tmp)
    quoted = "\"$HOME\"/" + shlex.quote(tmp)
    parent = "\"$HOME\"/" + shlex.quote(tmp.rsplit("/", 1)[0])
    alive = quoted + "/" + transport.ALIVE
    script = (
        "[ ! -e %(q)s ] || { a=%(a)s; if [ -s \"$a\" ]; then p=$(sed -n 1p \"$a\"); s=$(sed -n 2p \"$a\"); "
        "live() { [ -n \"$p\" ] && [ \"$(ps -o lstart= -p \"$p\" 2>/dev/null | sed 's/^ *//; s/ *$//')\" = \"$s\" ]; }; "
        "i=0; while live && [ -n \"$(sed -n 3p \"$a\")\" ] && [ $i -lt 10 ]; do sleep 0.1; i=$((i+1)); done; "
        "if live; then d=$(sed -n 3p \"$a\" | sed 's/^done //'); "
        "if [ -n \"$d\" ] && [ $(( $(date +%%s) - d )) -ge %(settle)d ]; then echo \"leftover $p\"; else echo \"running $p\"; fi; exit 0; fi; fi; "
        "%(trash)s %(q)s; }; [ ! -e %(q)s ] && { rmdir %(parent)s 2>/dev/null; true; }"
        % {"q": quoted, "parent": parent, "a": alive, "trash": shlex.quote(peer["trash"]), "settle": SETTLE_S})
    rc, text = transport.ssh_capture(host, script)
    if rc is None:
        raise Unknown("could not ask %s about %s" % (host, tmp))
    if rc == 0 and (text.startswith("leftover ") or text.startswith("running ")):
        raise Held(text.split()[1], text.startswith("leftover "))
    return rc == 0


def still_there(host, tmp):
    safe_folder(tmp)
    rc, text = transport.ssh_capture(host, 'if [ -e "$HOME"/%s ]; then echo there; else echo gone; fi' % shlex.quote(tmp))
    return rc != 0 or text != "gone"


def clean(name, host, tmp, grace=0.0, who=None):
    peer = peers.read_safe(name)
    if not peer or not peer.get("trash"):
        add(name, tmp, time.time() + grace, who)
        return False
    try:
        if trash_folder(host, peer, tmp):
            log.info("cleanup done on %s: %s" % (name, tmp))
            forget(name, tmp)
            return True
    except Held as held:
        add(name, tmp, time.time() + grace, who, leftover=held.pid if held.leftover else None)
        return False
    except Unknown:
        pass
    log.error("cleanup on %s failed for %s; queued for retry" % (name, tmp))
    add(name, tmp, time.time() + grace, who)
    return False


def retry(name, host):
    try:
        warn_aged(name)
    except Exception as e:
        log.error("cleanup retry on %s: could not check ages: %s: %s" % (name, type(e).__name__, e))
    try:
        keep_orphans(name, host)
    except Exception as e:
        log.error("cleanup retry on %s: could not check for abandoned runs, nothing trashed: %s: %s" % (name, type(e).__name__, e))
        return 0
    peer = peers.read_safe(name)
    if not peer or not peer.get("reachable") or not peer.get("trash"):
        return 0
    with store.locked(timeout=10.0, name=LOCK):
        due = [i for i in read(name, repair=True) if i["not_before"] <= time.time() and not driven(i)]
    if any(i.get("who") for i in due):
        peer = peers.refresh(name, host, force=True)
        if not peer.get("reachable") or not peer.get("trash"):
            log.error("cleanup retry on %s: peer not reachable, folders kept" % name)
            return 0
        running = set(peer.get("marks", []))
        for item in [i for i in due if i.get("who") in running]:
            log.info("cleanup waits on %s: %s still shows %s running" % (name, item["tmp"], item["who"]))
        due = [i for i in due if i.get("who") not in running]
    gone = []
    for item in [i for i in due if i.get("keep")]:
        try:
            if not still_there(host, item["tmp"]):
                gone.append(item["tmp"])
                log.info("kept folder is gone from %s, forgotten: %s" % (name, item["tmp"]))
        except errors.GuardError as e:
            log.error("cleanup retry on %s: %s" % (name, e))
    due = [i for i in due if not i.get("keep")]
    held = {}
    proven = set()
    for item in due:
        try:
            done = trash_folder(host, peer, item["tmp"])
        except Held as h:
            if h.leftover:
                held[item["tmp"]] = h.pid
            continue
        except errors.GuardError as e:
            log.error("cleanup retry on %s: %s" % (name, e))
            continue
        proven.add(item["tmp"])
        if done:
            gone.append(item["tmp"])
            log.info("cleanup retry done on %s: %s" % (name, item["tmp"]))
    if gone or held or any(i.get("leftover") for i in due):
        with store.locked(timeout=10.0, name=LOCK):
            items = [i for i in read(name, repair=True) if i["tmp"] not in gone]
            for i in items:
                if i["tmp"] in held:
                    set_leftover(i, held[i["tmp"]], name)
                elif i.get("leftover") and i["tmp"] in proven:
                    set_leftover(i, None, name)
            write(name, items)
    return len(gone)
