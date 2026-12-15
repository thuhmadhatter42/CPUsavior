import os
import re
import secrets
import select
import shlex
import shutil
import subprocess
import sys

from cpuguard import errors, log


SSH_FAILED = 255
WAIT_S = 30.0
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


STREAM_WRAPPER = (
    'f=%(dir)s/.cpu-savior.out; e=%(dir)s/.cpu-savior.err; d=%(dir)s/.cpu-savior.done; : >"$f" && : >"$e" && [ ! -e "$d" ] || exit 1; '
    'cp_() { n=$(wc -c <"$1"); if [ "$n" -gt "$o" ]; then tail -c +$((o+1)) "$1" | head -c $((n-o)) >&"$2"; o=$n; fi; }; '
    'rd() { o=0; while [ ! -e "$d" ]; do cp_ "$1" "$2"; sleep 0.2; done; cp_ "$1" "$2"; }; '
    'rd "$f" 1 & r1=$!; rd "$e" 2 & r2=$!; '
    '( %(script)s\n) >>"$f" 2>>"$e" </dev/null; rc=$?; : >"$d"; wait $r1 $r2; : >"$f"; : >"$e"; '
    "printf '\\n__CPU_SAVIOR_RC_%(nonce)s=%%s\\n' $rc"
)


def remote_command(script, nonce):
    return "/bin/sh -c " + shlex.quote(with_sentinel(script, nonce))


def stream_command(script, nonce, spool):
    return "/bin/sh -c " + shlex.quote(STREAM_WRAPPER % {"dir": spool, "script": script, "nonce": nonce})


def interrupt(signum):
    for child in list(_ACTIVE):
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


def _lines(buf, final):
    parts = buf.split(b"\n")
    rest = parts.pop()
    out = [p + b"\n" for p in parts]
    if final and rest:
        out.append(rest)
        rest = b""
    return out, rest


def ssh_stream(host, script, spool, out=None, abandon=None):
    out = out or sys.stdout.buffer
    nonce = new_nonce()
    pattern = sentinel_pattern(nonce)
    argv = [ssh_bin()] + SSH_OPTIONS + [host, stream_command(script, nonce, spool)]
    child = _spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    fd = child.stdout.fileno()
    held = None
    rc = None
    buf = b""
    left = False
    try:
        eof = False
        while not eof and rc is None:
            if abandon is not None and abandon.is_set():
                left = True
                break
            if not select.select([fd], [], [], 0.5)[0]:
                continue
            chunk = os.read(fd, 65536)
            eof = not chunk
            buf += chunk
            lines, buf = _lines(buf, eof)
            for line in lines:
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
        if not left:
            try:
                child.wait(timeout=WAIT_S)
            except subprocess.TimeoutExpired:
                log.error("transport: ssh to %s did not end %gs after the job's end marker; left alone, not signalled" % (host, WAIT_S))
    finally:
        child.stdout.close()
        _release(child)
    if held is not None:
        out.write(held)
    out.flush()
    if left:
        log.warning("transport: stopped waiting on ssh to %s; it and the job are left alone" % host)
        return None
    if child.returncode == SSH_FAILED:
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
