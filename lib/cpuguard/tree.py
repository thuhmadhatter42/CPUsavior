import os
import subprocess

from cpuguard import errors


GIT = "/usr/bin/git"


def _git(root, *args):
    out = subprocess.run([GIT, "-C", root] + list(args), capture_output=True, timeout=30)
    if out.returncode != 0:
        raise errors.GuardError("git %s failed in %s: %s" % (" ".join(args), root, out.stderr.decode("utf-8", "replace").strip()[:200]))
    return out.stdout


def root_of(cwd):
    if not os.path.isdir(cwd):
        return None
    probe = subprocess.run([GIT, "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
    if probe.returncode != 0:
        return None
    return os.path.realpath(probe.stdout.strip())


def files(root):
    names = [n.decode() for n in _git(root, "ls-files", "-co", "--exclude-standard", "-z").split(b"\0") if n]
    return sorted(set(n for n in names if os.path.lexists(os.path.join(root, n))))


def size_bytes(root, names):
    total = 0
    for n in names:
        try:
            total += os.lstat(os.path.join(root, n)).st_size
        except OSError:
            pass
    return total
