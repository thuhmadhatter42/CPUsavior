import glob
import hashlib
import os
import shutil
import stat
import tempfile

from cpuguard import log


OWN_PREFIX = ".cpu-savior"


def fingerprint(path):
    try:
        st = os.stat(path)
    except OSError:
        return False if os.path.lexists(path) else None
    if not stat.S_ISREG(st.st_mode):
        return False
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return (st.st_size, st.st_mtime_ns, digest.hexdigest(), stat.S_IMODE(st.st_mode))


def same_content(a, b):
    return bool(a) and bool(b) and (a[0], a[2]) == (b[0], b[2])


def files_under(path):
    if not os.path.isdir(path):
        return [path]
    return [os.path.join(top, n) for top, _, names in os.walk(path) for n in names]


def snapshot(root, rel, sent, patterns):
    base = os.path.join(root, rel)
    names = set(sent)
    for pattern in patterns:
        for hit in glob.glob(os.path.join(glob.escape(base), pattern)):
            names.update(os.path.relpath(f, root) for f in files_under(hit))
    prints = {}
    for name in names:
        key = os.path.normpath(name)
        found = fingerprint(os.path.join(root, key))
        if found is not None:
            prints[key] = found
    return prints


def inside(root, path):
    real = os.path.realpath(path)
    return real == root or real.startswith(root + os.sep)


def place(root, key, peer):
    parts = key.split(os.sep)
    current = root
    moved = False
    for i, part in enumerate(parts):
        step = os.path.join(current, part)
        last = i == len(parts) - 1
        escapes = os.path.islink(step) and not inside(root, step)
        blocks = not last and os.path.lexists(step) and not os.path.isdir(step)
        if escapes or blocks:
            aside = "%s.from-%s" % (step, peer)
            n = 1
            while os.path.lexists(aside) and (os.path.islink(aside) or (not last and not os.path.isdir(aside))):
                n += 1
                aside = "%s.from-%s-%d" % (step, peer, n)
            current, moved = aside, True
        else:
            current = os.path.realpath(step) if os.path.islink(step) else step
    return current, moved


def create(temp, target):
    try:
        os.link(temp, target)
    except FileExistsError:
        return False
    except OSError:
        if os.path.lexists(target):
            return False
        os.rename(temp, target)
    return True


def create_beside(temp, target, peer):
    landed = "%s.from-%s" % (target, peer)
    n = 1
    while not create(temp, landed):
        n += 1
        landed = "%s.from-%s-%d" % (target, peer, n)
    return landed


def land(staged, got, root, key, was, peer):
    target, moved = place(root, key, peer)
    now = None if moved else fingerprint(os.path.join(root, key))
    if same_content(now, got):
        return None
    os.makedirs(os.path.dirname(target), exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=OWN_PREFIX + "-", dir=os.path.dirname(target))
    os.close(fd)
    try:
        shutil.copy2(staged, temp)
        if not moved and was and now == was:
            os.replace(temp, target)
            return None
        if not moved and was is None and now is None and create(temp, target):
            return None
        if moved and create(temp, target):
            return target
        return create_beside(temp, target, peer)
    finally:
        if os.path.lexists(temp):
            os.unlink(temp)


def merge(staging, root, rel, sent, peer):
    beside = []
    for top, _, names in os.walk(staging):
        for name in sorted(names):
            staged = os.path.join(top, name)
            key = os.path.normpath(os.path.join(rel, os.path.relpath(staged, staging)))
            got = fingerprint(staged)
            was = sent.get(key)
            if same_content(got, was):
                continue
            landed = land(staged, got, root, key, was, peer)
            if landed:
                shown = os.path.relpath(landed, root)
                log.warn("copy-back: %s was not overwritten; the one from %s is %s" % (key, peer, shown))
                beside.append((key, shown))
    return beside
