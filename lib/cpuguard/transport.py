import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys

from cpuguard import errors, log


SSH_FAILED = 255
SETTLE_S = 3.0
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]
_ACTIVE = []


def ssh_bin():
    return os.environ.get("CPU_GUARD_SSH") or "/usr/bin/ssh"


def rsync_bin():
    found = os.environ.get("CPU_GUARD_RSYNC") or shutil.which("rsync")
    if not found:
        raise errors.GuardError("rsync is not on PATH and CPU_GUARD_RSYNC is not set")
    return found


def ssh_command_line():
    return " ".join(shlex.quote(a) for a in [ssh_bin()] + SSH_OPTIONS)


def new_nonce():
    return secrets.token_hex(12)


def sentinel_pattern(nonce):
    return re.compile(("^__CPU_SAVIOR_RC_%s=(\\d+)$" % nonce).encode())


def with_sentinel(script, nonce):
    return "( %s\n); printf '\\n__CPU_SAVIOR_RC_%s=%%s\\n' $?" % (script, nonce)


def remote_command(script, nonce):
    return "/bin/sh -c " + shlex.quote(with_sentinel(script, nonce))


def interrupt(signum, only=None):
    for child in list(_ACTIVE):
        if only is not None and child is not only:
            continue
        try:
            child.send_signal(signum)
        except Exception:
            pass


def _spawn(argv, **kw):
    child = subprocess.Popen(argv, **kw)
    _ACTIVE.append(child)
    return child


def _release(child):
    if child in _ACTIVE:
        _ACTIVE.remove(child)


def fail(what, rc, text):
    first = (text or "").strip().splitlines()[:1]
    log.error("transport: %s failed rc=%s: %s" % (what, rc, first[0] if first else "no output"))


def _sentinel_rc(pattern, lines):
    rc = None
    for line in lines:
        m = pattern.match(line.rstrip(b"\n"))
        if m:
            rc = int(m.group(1))
    return rc


def ssh_capture(host, script):
    nonce = new_nonce()
    pattern = sentinel_pattern(nonce)
    argv = [ssh_bin()] + SSH_OPTIONS + [host, remote_command(script, nonce)]
    child = _spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = child.communicate()
    finally:
        _release(child)
    lines = out.splitlines()
    rc = _sentinel_rc(pattern, lines)
    if child.returncode == SSH_FAILED:
        rc = None
    text = b"\n".join(l for l in lines if not pattern.match(l)).decode("utf-8", "replace").rstrip("\n")
    if rc is None:
        fail("ssh %s" % host, child.returncode, err.decode("utf-8", "replace") or text)
    elif rc != 0:
        fail("remote command on %s" % host, rc, text or err.decode("utf-8", "replace"))
    return rc, text


def ssh_stream(host, script, out=None):
    out = out or sys.stdout.buffer
    nonce = new_nonce()
    pattern = sentinel_pattern(nonce)
    argv = [ssh_bin()] + SSH_OPTIONS + [host, remote_command(script, nonce)]
    child = _spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    held = None
    rc = None
    ended_it = False
    try:
        for line in child.stdout:
            m = pattern.match(line.rstrip(b"\n"))
            if m:
                rc = int(m.group(1))
                held = None
                break
            if held is not None:
                out.write(held)
                held = None
            if line == b"\n":
                held = line
                continue
            out.write(line)
            out.flush()
        try:
            child.wait(timeout=SETTLE_S if rc is not None else None)
        except subprocess.TimeoutExpired:
            ended_it = True
            interrupt(signal.SIGTERM, only=child)
            child.wait()
    finally:
        _release(child)
    if held is not None:
        out.write(held)
    out.flush()
    if child.returncode == SSH_FAILED and not ended_it:
        rc = None
    if rc is None:
        fail("ssh %s" % host, child.returncode, "no exit code came back")
    return rc


def rsync_run(argv, listing=None):
    child = _spawn(argv, stdin=subprocess.PIPE if listing is not None else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = child.communicate(listing)
    finally:
        _release(child)
    if child.returncode != 0:
        fail("rsync", child.returncode, err.decode("utf-8", "replace") or out.decode("utf-8", "replace"))
    return child.returncode


def _rsync_argv(rsync_path, source, dest):
    argv = [rsync_bin(), "-a", "-s", "--from0", "--files-from=-"]
    if rsync_path:
        argv.append("--rsync-path=" + rsync_path)
    return argv + ["-e", ssh_command_line(), source, dest]


def push(host, root, relative_files, remote_dir, rsync_path):
    listing = b"\0".join(f.encode() for f in relative_files) + (b"\0" if relative_files else b"")
    return rsync_run(_rsync_argv(rsync_path, root.rstrip("/") + "/", "%s:%s/" % (host, remote_dir)), listing)


def pull(host, remote_dir, relative_files, local_dir, rsync_path):
    listing = b"\0".join(f.encode() for f in relative_files) + (b"\0" if relative_files else b"")
    return rsync_run(_rsync_argv(rsync_path, "%s:%s/" % (host, remote_dir), local_dir.rstrip("/") + "/"), listing)
