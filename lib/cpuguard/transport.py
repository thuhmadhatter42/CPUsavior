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
RELAY_FILE = ".cpu-savior.relay.pl"
RELAY = r'''
use strict;
use warnings;
use POSIX qw(setsid WNOHANG);
use Fcntl qw(F_GETFL F_SETFL O_NONBLOCK);
my ($alive, $nonce, $script) = @ARGV;
my $LIMIT = 1048576;
pipe(my $rr, my $rw) or die "cpu-guard relay: pipe: $!\n";
my $c = fork();
die "cpu-guard relay: fork: $!\n" unless defined $c;
if ($c) {
    close $rw;
    sysread($rr, my $x, 1);
    exit 0;
}
close $rr;
setsid();
$SIG{PIPE} = "IGNORE";
$SIG{HUP} = "IGNORE";
sub refuse {
    my $m = shift;
    syswrite(STDERR, "cpu-guard relay: $m\n");
    syswrite(STDOUT, "__CPU_SAVIOR_RC_${nonce}=126\n");
    exit 0;
}
my $lstart = `/bin/ps -o lstart= -p $$ 2>/dev/null`;
$lstart =~ s/^\s+|\s+$//g;
refuse("ps could not read the relay's start time") unless length $lstart;
open(my $af, ">", $alive) or refuse("cannot write $alive: $!");
print $af "$$\n$lstart\n";
close($af) or refuse("cannot write $alive: $!");
pipe(my $or, my $ow) or refuse("pipe: $!");
pipe(my $er, my $ew) or refuse("pipe: $!");
for my $fh (\*STDOUT, \*STDERR) {
    my $fl = fcntl($fh, F_GETFL, 0);
    (defined $fl and fcntl($fh, F_SETFL, $fl | O_NONBLOCK)) or refuse("cannot make the ssh side non-blocking: $!");
}
my $pid = fork();
refuse("fork: $!") unless defined $pid;
if (!$pid) {
    close $or; close $er; close $rw;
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
syswrite($rw, "1");
close $rw;
my %in = (o => $or, e => $er);
my %sink = (o => \*STDOUT, e => \*STDERR);
my %q = (o => "", e => "");
my %drop = (o => 0, e => 0);
my %final;
my $rc;
sub pump {
    my $k = shift;
    my $n = sysread($in{$k}, my $b, 65536);
    if (!defined $n) {
        return if $!{EINTR} || $!{EAGAIN};
        $n = 0;
    }
    if ($n == 0) { close $in{$k}; delete $in{$k}; return; }
    return unless $sink{$k} && !$final{$k};
    $q{$k} .= $b;
    my $over = length($q{$k}) - $LIMIT;
    if ($over > 0) {
        substr($q{$k}, 0, $over) = "";
        $drop{$k} += $over;
    }
}
sub note {
    my $k = shift;
    return "[cpu-guard: $drop{$k} bytes of output dropped while the link was slow]\n";
}
sub flush {
    my $k = shift;
    my $w = $sink{$k} or return;
    if (!length($q{$k}) && $drop{$k}) {
        $q{$k} = note($k);
        $drop{$k} = 0;
    }
    while (length $q{$k}) {
        my $x = syswrite($w, $q{$k});
        if (!defined $x) {
            next if $!{EINTR};
            last if $!{EAGAIN};
            $sink{$k} = undef;
            $q{$k} = "";
            return;
        }
        substr($q{$k}, 0, $x) = "";
    }
    if ($final{$k} && !length $q{$k}) {
        close $w;
        $sink{$k} = undef;
    }
}
sub ready {
    my $t = shift;
    my $r = "";
    vec($r, fileno($in{$_}), 1) = 1 for keys %in;
    my $w = "";
    for my $k (qw(o e)) {
        vec($w, fileno($sink{$k}), 1) = 1 if $sink{$k} && length $q{$k};
    }
    my $n = select(my $ro = $r, my $wo = $w, undef, $t);
    return () unless defined $n && $n > 0;
    return grep { vec($ro, fileno($in{$_}), 1) } keys %in;
}
sub finish {
    my $st = shift;
    $rc = ($st & 127) ? 128 + ($st & 127) : $st >> 8;
    for (1 .. 256) {
        my @r = ready(0);
        last unless @r;
        pump($_) for @r;
    }
    for my $k (qw(o e)) {
        next unless $sink{$k};
        $q{$k} .= note($k) if $drop{$k};
        $drop{$k} = 0;
    }
    $q{o} .= "__CPU_SAVIOR_RC_${nonce}=$rc\n" if $sink{o};
    $final{o} = $final{e} = 1;
}
while (%in || !defined $rc || $sink{o} || $sink{e}) {
    if (!%in && !defined $rc) {
        waitpid($pid, 0);
        finish($?);
        next;
    }
    if (%in) {
        pump($_) for ready(0.2);
    } else {
        select(undef, undef, undef, 0.1);
    }
    flush($_) for qw(o e);
    if (!defined $rc && waitpid($pid, WNOHANG) == $pid) { finish($?); }
    flush($_) for qw(o e);
}
'''


def remote_command(script, nonce):
    return "/bin/sh -c " + shlex.quote(with_sentinel(script, nonce))


def stream_command(script, nonce, folder):
    relay = "%s/%s" % (folder, RELAY_FILE)
    return "/bin/sh -c " + shlex.quote("cat > %s || exit 126\nexec /usr/bin/perl %s %s/%s %s %s" % (relay, relay, folder, ALIVE, shlex.quote(nonce), shlex.quote(script)))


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


def marker_prefix(nonce):
    return ("__CPU_SAVIOR_RC_%s=" % nonce).encode()


def _held_back(data, prefix):
    for k in range(min(len(prefix) - 1, len(data)), 0, -1):
        if data.endswith(prefix[:k]):
            return k
    return 0


def ssh_stream(host, script, folder, out=None, abandon=None):
    out = out or sys.stdout.buffer
    nonce = new_nonce()
    prefix = marker_prefix(nonce)
    ending = re.compile(re.escape(prefix) + rb"(\d+)\n")
    argv = [ssh_bin()] + SSH_OPTIONS + [host, stream_command(script, nonce, folder)]
    child = _spawn(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        child.stdin.write(RELAY.encode())
        child.stdin.close()
    except OSError as e:
        log.error("transport: could not hand the relay to ssh %s: %s: %s" % (host, type(e).__name__, e))
    fd = child.stdout.fileno()
    rc = None
    pend = b""
    left = False
    try:
        while rc is None:
            if abandon is not None and abandon.is_set():
                left = True
                break
            if not select.select([fd], [], [], 0.5)[0]:
                continue
            chunk = os.read(fd, 65536)
            data = pend + chunk
            at = data.find(prefix)
            if at >= 0:
                m = ending.match(data, at)
                if m:
                    rc = int(m.group(1))
                    if at:
                        out.write(data[:at])
                    pend = b""
                    continue
                if at:
                    out.write(data[:at])
                pend = data[at:]
            else:
                keep = _held_back(data, prefix)
                if len(data) > keep:
                    out.write(data[:len(data) - keep])
                pend = data[len(data) - keep:]
            out.flush()
            if not chunk:
                break
        if not left:
            try:
                child.wait(timeout=WAIT_S)
            except subprocess.TimeoutExpired:
                log.error("transport: ssh to %s did not end %gs after the job's end marker; left alone, not signalled" % (host, WAIT_S))
    finally:
        child.stdout.close()
        _release(child)
    if pend and rc is None and not left:
        out.write(pend)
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
