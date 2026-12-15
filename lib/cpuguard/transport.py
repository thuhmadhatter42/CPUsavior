import os
import re
import secrets
import select
import shlex
import shutil
import subprocess
import sys
import threading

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


ALIVE = ".cpu-savior.alive"
RELAY = r'''
use POSIX qw(setsid WNOHANG);
my ($alive, $nonce, $script) = @ARGV;
my $c = fork();
defined $c or die "fork: $!";
if ($c) { open(my $f, ">", $alive) or exit 1; print $f $c; close $f; exit 0; }
setsid();
$SIG{PIPE} = "IGNORE";
$SIG{HUP} = "IGNORE";
pipe(my $or, my $ow) or die "pipe: $!";
pipe(my $er, my $ew) or die "pipe: $!";
my $pid = fork();
defined $pid or die "fork: $!";
if (!$pid) {
    close $or; close $er;
    open(STDIN, "<", "/dev/null");
    open(STDOUT, ">&", $ow);
    open(STDERR, ">&", $ew);
    close $ow; close $ew;
    $SIG{PIPE} = "DEFAULT";
    $SIG{HUP} = "DEFAULT";
    exec("/bin/sh", "-c", $script);
    exit 127;
}
close $ow; close $ew;
my %in = (o => $or, e => $er);
my %out = (o => \*STDOUT, e => \*STDERR);
my $rc;
sub pump {
    my $k = shift;
    my $n = sysread($in{$k}, my $b, 65536);
    if (!$n) { close $in{$k}; delete $in{$k}; return; }
    my $w = $out{$k} or return;
    my $off = 0;
    while ($off < $n) {
        my $x = syswrite($w, $b, $n - $off, $off);
        if (!defined $x) { next if $!{EINTR}; $out{$k} = undef; last; }
        $off += $x;
    }
}
sub ready {
    my $t = shift;
    return () unless %in;
    my $r = "";
    vec($r, fileno($in{$_}), 1) = 1 for keys %in;
    my $n = select(my $o = $r, undef, undef, $t);
    return () unless $n > 0;
    return grep { vec($o, fileno($in{$_}), 1) } keys %in;
}
sub finish {
    my $st = shift;
    $rc = ($st & 127) ? 128 + ($st & 127) : $st >> 8;
    for (1 .. 256) { my @r = ready(0); last unless @r; pump($_) for @r; }
    syswrite(STDOUT, "\n__CPU_SAVIOR_RC_${nonce}=$rc\n") if $out{o};
    close STDOUT; close STDERR;
    $out{o} = $out{e} = undef;
}
while (%in || !defined $rc) {
    if (!%in) { waitpid($pid, 0); finish($?); next; }
    pump($_) for ready(0.2);
    if (!defined $rc && waitpid($pid, WNOHANG) == $pid) { finish($?); }
}
'''


def remote_command(script, nonce):
    return "/bin/sh -c " + shlex.quote(with_sentinel(script, nonce))


def stream_command(script, nonce, folder):
    return "/bin/sh -c " + shlex.quote("exec /usr/bin/perl -e %s %s/%s %s %s" % (shlex.quote(RELAY), folder, ALIVE, shlex.quote(nonce), shlex.quote(script)))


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


def ssh_stream(host, script, folder, out=None, abandon=None):
    out = out or sys.stdout.buffer
    nonce = new_nonce()
    pattern = sentinel_pattern(nonce)
    argv = [ssh_bin()] + SSH_OPTIONS + [host, stream_command(script, nonce, folder)]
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
        threading.Thread(target=child.wait, daemon=True).start()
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
