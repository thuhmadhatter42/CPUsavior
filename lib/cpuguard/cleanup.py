import json
import os
import shlex
import time

from cpuguard import errors, home, log, peers, store, transport


LOCK = os.path.join("peers", "cleanup.lock")
FOLDER_ROOT = "Downloads/"
AGED_S = 24 * 3600.0
ITEM_KEYS = ("tmp", "since_ts", "not_before")


def path_of(name):
    return peers.path_of(name, ".cleanup.json")


def _first_report(path):
    try:
        st = os.stat(path)
    except OSError:
        return True
    key = "%d %d" % (st.st_size, st.st_mtime_ns)
    seen = path + ".reported"
    try:
        with open(seen) as f:
            if f.read() == key:
                return False
    except OSError:
        pass
    try:
        with open(seen, "w") as f:
            f.write(key)
    except OSError as e:
        log.error("cleanup queue %s: could not record that its corruption was reported: %s" % (path, e))
    return True


def read(name, repair=False):
    path = path_of(name)
    try:
        with open(path) as f:
            items = json.load(f)["items"]
        if not isinstance(items, list) or not all(isinstance(i, dict) and all(k in i for k in ITEM_KEYS) for i in items):
            raise ValueError("items are not a list of folders")
        return items
    except FileNotFoundError:
        return []
    except (ValueError, KeyError, TypeError) as e:
        if not repair:
            if _first_report(path):
                log.warning("cleanup queue %s is corrupt (%s: %s); left in place until the next cleanup moves it aside" % (path, type(e).__name__, e))
            return []
        aside = "%s.corrupt-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
        try:
            os.unlink(path + ".reported")
        except OSError:
            pass
        try:
            os.replace(path, aside)
        except OSError:
            aside = "(could not move aside)"
        log.error("cleanup queue %s is corrupt (%s: %s); moved to %s" % (path, type(e).__name__, e, aside))
        return []


def write(name, items):
    os.makedirs(os.path.dirname(path_of(name)), exist_ok=True)
    store.atomic_write(path_of(name), {"items": items})


def safe_folder(tmp):
    parts = tmp.split("/")
    if not tmp.startswith(FOLDER_ROOT) or ".." in parts or len(parts) != 3 or not parts[1].endswith(" temp") or not parts[2]:
        raise errors.GuardError("refusing to clean %r: not a folder under Downloads/<lane> temp/" % tmp)
    return tmp


def add(name, tmp, not_before, who=None):
    safe_folder(tmp)
    item = {"tmp": tmp, "since_ts": time.time(), "not_before": not_before}
    if who:
        item["who"] = who
    with store.locked(name=LOCK):
        items = read(name, repair=True)
        for old in items:
            if old["tmp"] == tmp:
                item["since_ts"] = old["since_ts"]
                if old.get("warned"):
                    item["warned"] = True
                if old.get("who") and not who:
                    item["who"] = old["who"]
        items = [i for i in items if i["tmp"] != tmp]
        items.append(item)
        write(name, items)
    log.info("cleanup queued on %s: %s" % (name, tmp))


def aged():
    out = []
    now = time.time()
    for name in sorted(pending()):
        for item in read(name):
            age = now - item["since_ts"]
            if age > AGED_S:
                out.append({"peer": name, "tmp": item["tmp"], "age_h": round(age / 3600.0, 1),
                            "note": "not cleaned yet: waiting for %s to be reachable and to show the job gone" % name})
    return out


def warn_aged(name):
    now = time.time()
    with store.locked(timeout=10.0, name=LOCK):
        items = read(name, repair=True)
        fresh = [i for i in items if now - i["since_ts"] > AGED_S and not i.get("warned")]
        if fresh:
            for i in fresh:
                i["warned"] = True
            write(name, items)
    for i in fresh:
        log.warning("cleanup on %s: %s has waited %.0f h and is still there" % (name, i["tmp"], (now - i["since_ts"]) / 3600.0))


def pending():
    out = {}
    folder = os.path.join(home.guard_home(), "peers")
    if not os.path.isdir(folder):
        return out
    for f in sorted(os.listdir(folder)):
        if f.endswith(".cleanup.json"):
            n = f[:-len(".cleanup.json")]
            out[n] = len(read(n))
    return out


def trash_folder(host, peer, tmp):
    safe_folder(tmp)
    quoted = "\"$HOME\"/" + shlex.quote(tmp)
    script = "[ ! -e %s ] || %s %s; [ ! -e %s ]" % (quoted, shlex.quote(peer["trash"]), quoted, quoted)
    rc, text = transport.ssh_capture(host, script)
    return rc == 0


def clean(name, host, tmp, grace=0.0):
    peer = peers.read_safe(name)
    if not peer or not peer.get("trash"):
        add(name, tmp, time.time() + grace)
        return False
    if trash_folder(host, peer, tmp):
        log.info("cleanup done on %s: %s" % (name, tmp))
        return True
    add(name, tmp, time.time() + grace)
    return False


def retry(name, host):
    try:
        warn_aged(name)
    except Exception as e:
        log.error("cleanup retry on %s: could not check ages: %s: %s" % (name, type(e).__name__, e))
    peer = peers.read_safe(name)
    if not peer or not peer.get("reachable") or not peer.get("trash"):
        return 0
    with store.locked(timeout=10.0, name=LOCK):
        due = [i for i in read(name, repair=True) if i["not_before"] <= time.time()]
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
    for item in due:
        try:
            done = trash_folder(host, peer, item["tmp"])
        except errors.GuardError as e:
            log.error("cleanup retry on %s: %s" % (name, e))
            continue
        if done:
            gone.append(item["tmp"])
            log.info("cleanup retry done on %s: %s" % (name, item["tmp"]))
    if gone:
        with store.locked(timeout=10.0, name=LOCK):
            write(name, [i for i in read(name, repair=True) if i["tmp"] not in gone])
    return len(gone)
