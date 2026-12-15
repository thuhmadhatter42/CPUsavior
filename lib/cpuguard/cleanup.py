import json
import os
import shlex
import time

from cpuguard import errors, home, log, peers, store, transport


LOCK = os.path.join("peers", "cleanup.lock")
FOLDER_ROOT = "Downloads/"


def path_of(name):
    return peers.path_of(name, ".cleanup.json")


def read(name):
    try:
        with open(path_of(name)) as f:
            return json.load(f)["items"]
    except FileNotFoundError:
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
        items = [i for i in read(name) if i["tmp"] != tmp]
        items.append(item)
        write(name, items)
    log.info("cleanup queued on %s: %s" % (name, tmp))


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
    peer = peers.read_safe(name)
    if not peer or not peer.get("reachable") or not peer.get("trash"):
        return 0
    with store.locked(timeout=10.0, name=LOCK):
        due = [i for i in read(name) if i["not_before"] <= time.time()]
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
            write(name, [i for i in read(name) if i["tmp"] not in gone])
    return len(gone)
