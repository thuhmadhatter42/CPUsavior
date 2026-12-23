import os
import re
import secrets
import select
import shlex
import shutil
import subprocess
import threading

from cpuguard import errors, knobs, log, say


SSH_FAILED = 255
NOT_STARTED = "__CPU_SAVIOR_NOT_STARTED"
WAIT_S = 30.0
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]
_ACTIVE = []


def ssh_bin():
    return os.environ.get("CPU_GUARD_SSH") or "/usr/bin/ssh"


_KEEPS_NAMES = {}
RSYNC_PLACES = ("/opt/homebrew/bin/rsync", "/usr/local/bin/rsync", "/usr/bin/rsync")


def keeps_names(path):
    if path not in _KEEPS_NAMES:
        try:
            _KEEPS_NAMES[path] = subprocess.run([path, "-s", "--version"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired) as e:
            log.error("transport: could not ask %s about -s: %s: %s" % (path, type(e).__name__, e))
            _KEEPS_NAMES[path] = False
    return _KEEPS_NAMES[path]


def rsync_bin():
    named = os.environ.get("CPU_GUARD_RSYNC")
    for path in [named] if named else [shutil.which("rsync")] + list(RSYNC_PLACES):
        if path and os.path.exists(path) and keeps_names(path):
            return path
    raise errors.GuardError("no rsync on this Mac keeps names with spaces (-s)")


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
use POSIX qw(setsid setpgid WNOHANG);
use Fcntl qw(F_GETFL F_SETFL O_NONBLOCK);
use Config;
my ($alive, $script, $cwd) = @ARGV;
my $LIMIT = 1048576;
my %keep = map { $_ => 1 } qw(ZERO KILL STOP CHLD CLD CONT ABRT ILL FPE SEGV BUS TRAP SYS EMT IOT);
my @catchable = grep { !$keep{$_} && !/^(NUM|RT)/ } split ' ', $Config{sig_name};
sub no_start {
    my ($why, $m) = @_;
    syswrite(STDERR, "cpu-guard relay: $m\n");
    syswrite(STDOUT, "__CPU_SAVIOR_NOT_STARTED$why\n");
    exit 0;
}
pipe(my $rr, my $rw) or no_start("", "pipe: $!");
my $c = fork();
no_start("", "fork: $!") unless defined $c;
if ($c) {
    close $rw;
    while (1) {
        my $n = sysread($rr, my $x, 1);
        last if defined $n ? $n == 0 : !$!{EINTR};
    }
    exit 0;
}
close $rr;
setsid();
$SIG{$_} = "IGNORE" for @catchable;
$SIG{CONT} = sub { };
my $lstart = `/bin/ps -o lstart= -p $$ 2>/dev/null`;
$lstart =~ s/^\s+|\s+$//g;
no_start("", "ps could not read the relay's start time") unless length $lstart;
chdir($cwd) or no_start(" cwd", "cannot enter $cwd: $!");
open(my $af, ">", $alive) or no_start("", "cannot write $alive: $!");
print $af "$$\n$lstart\n";
close($af) or no_start("", "cannot write $alive: $!");
pipe(my $or, my $ow) or no_start("", "pipe: $!");
pipe(my $er, my $ew) or no_start("", "pipe: $!");
for my $fh (\*STDOUT, \*STDERR) {
    my $fl = fcntl($fh, F_GETFL, 0);
    (defined $fl and fcntl($fh, F_SETFL, $fl | O_NONBLOCK)) or no_start("", "cannot make the ssh side non-blocking: $!");
}
syswrite(STDOUT, "__CPU_SAVIOR_OK_${nonce}\n") or no_start("", "cannot report the setup: $!");
my $pid = fork();
die "cpu-guard relay: fork: $!\n" unless defined $pid;
if (!$pid) {
    close $or; close $er; close $rw;
    setpgid(0, 0);
    open(STDIN, "<", "/dev/null");
    open(STDOUT, ">&", $ow);
    open(STDERR, ">&", $ew);
    close $ow; close $ew;
    $SIG{$_} = "DEFAULT" for @catchable, "CONT";
    exec("/bin/sh", "-c", $script);
    exit 127;
}
close $ow; close $ew;
my %in = (o => $or, e => $er);
my %sink = (o => \*STDOUT, e => \*STDERR);
my %q = (o => [], e => []);
my %len = (o => 0, e => 0);
my %atline = (o => 1, e => 1);
my %final;
my $rc;
sub note_text {
    my ($k, $n) = @_;
    return ($atline{$k} ? "" : "\n") . "[cpu-guard: $n bytes of output dropped while the link was slow]\n";
}
sub shed {
    my ($k, $need) = @_;
    my $r = $q{$k};
    my $at = 0;
    if (@$r && exists $r->[0]{n} && $r->[0]{w}) { $at = 1; }
    if (!$at && @$r && exists $r->[0]{d} && !$atline{$k}) {
        my $s = $r->[$at]{d};
        my $nl = index($s, "\n");
        if ($nl >= 0) {
            if ($nl + 1 < length $s) {
                $r->[$at]{d} = substr($s, 0, $nl + 1);
                splice(@$r, $at + 1, 0, { d => substr($s, $nl + 1) });
            }
            $at++;
        }
    }
    my $gap;
    if (@$r > $at && exists $r->[$at]{n} && !$r->[$at]{w}) {
        $gap = $r->[$at];
    } else {
        $gap = { n => 0, w => 0 };
        splice(@$r, $at, 0, $gap);
    }
    while ($need > 0 && @$r > $at + 1 && exists $r->[$at + 1]{d}) {
        my $s = $r->[$at + 1]{d};
        my $cut = $need;
        if ($cut >= length $s) {
            $cut = length $s;
        } else {
            my $nl = index($s, "\n", $cut - 1);
            $cut = $nl + 1 if $nl >= 0;
        }
        substr($s, 0, $cut) = "";
        $gap->{n} += $cut;
        $len{$k} -= $cut;
        $need -= $cut;
        if (length $s) { $r->[$at + 1]{d} = $s; } else { splice(@$r, $at + 1, 1); }
    }
}
sub pump {
    my $k = shift;
    my $n = sysread($in{$k}, my $b, 65536);
    if (!defined $n) {
        return if $!{EINTR} || $!{EAGAIN};
        $n = 0;
    }
    if ($n == 0) { close $in{$k}; delete $in{$k}; return; }
    return unless $sink{$k} && !$final{$k};
    my $r = $q{$k};
    if (@$r && exists $r->[-1]{d}) { $r->[-1]{d} .= $b; } else { push @$r, { d => $b, w => 0 }; }
    $len{$k} += $n;
    shed($k, $len{$k} - $LIMIT) if $len{$k} > $LIMIT;
}
sub flush {
    my $k = shift;
    my $w = $sink{$k} or return;
    my $r = $q{$k};
    while (@$r) {
        my $rec = $r->[0];
        my $text;
        if (exists $rec->{n}) {
            $rec->{t} = note_text($k, $rec->{n}) unless defined $rec->{t};
            $text = $rec->{t};
        } else {
            $text = exists $rec->{d} ? $rec->{d} : $rec->{t};
        }
        my $x = syswrite($w, $text);
        if (!defined $x) {
            next if $!{EINTR};
            last if $!{EAGAIN};
            $sink{$k} = undef;
            $q{$k} = [];
            return;
        }
        $rec->{w} = 1;
        $atline{$k} = substr($text, $x - 1, 1) eq "\n" if $x > 0;
        if ($x < length $text) {
            if (exists $rec->{d}) { $rec->{d} = substr($text, $x); $len{$k} -= $x; }
            else { $rec->{t} = substr($text, $x); }
            last;
        }
        $len{$k} -= $x if exists $rec->{d};
        shift @$r;
    }
    if ($final{$k} && !@$r) {
        close $w;
        $sink{$k} = undef;
    }
}
sub ready {
    my $t = shift;
    my $rd = "";
    vec($rd, fileno($in{$_}), 1) = 1 for keys %in;
    my $wr = "";
    for my $k (qw(o e)) {
        vec($wr, fileno($sink{$k}), 1) = 1 if $sink{$k} && @{$q{$k}};
    }
    my $n = select(my $ro = $rd, my $wo = $wr, undef, $t);
    return () unless defined $n && $n > 0;
    return grep { vec($ro, fileno($in{$_}), 1) } keys %in;
}
sub finish {
    my $st = shift;
    $rc = ($st & 127) ? 128 + ($st & 127) : $st >> 8;
    if (open(my $df, ">>", $alive)) { print $df "done " . time() . "\n"; close $df; }
    for (1 .. 256) {
        my @r = ready(0);
        last unless @r;
        pump($_) for @r;
    }
    push @{$q{o}}, { t => "__CPU_SAVIOR_RC_${nonce}=$rc\n" } if $sink{o};
    $final{o} = $final{e} = 1;
}
while (%in || !defined $rc || $sink{o} || $sink{e}) {
    pump($_) for ready(0.2);
    flush($_) for qw(o e);
    if (!defined $rc && waitpid($pid, WNOHANG) == $pid) { finish($?); }
    flush($_) for qw(o e);
    if ($rw && !$sink{o} && !$sink{e}) { close $rw; undef $rw; }
}
'''


def remote_command(script, nonce):
    return "/bin/sh -c " + shlex.quote(with_sentinel(script, nonce))


def stream_command(script, folder, cwd):
    relay = "%s/%s" % (folder, RELAY_FILE)
    return "/bin/sh -c " + shlex.quote("cat > %s && [ -x /usr/bin/perl ] || { printf '%s\\n'; exit 126; }\nexec /usr/bin/perl %s %s/%s %s %s" % (relay, NOT_STARTED, relay, folder, ALIVE, shlex.quote(script), cwd))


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


def ssh_capture(host, script, timeout=None):
    nonce = new_nonce()
    pattern = sentinel_pattern(nonce)
    argv = [ssh_bin()] + SSH_OPTIONS + [host, remote_command(script, nonce)]
    child = _spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    limit = knobs.ssh_timeout_s() if timeout is None else timeout
    try:
        out, err = child.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        hung_probe = child
        hung_probe.kill()
        child.stdout.close()
        child.stderr.close()
        child.wait()
        fail("ssh %s" % host, child.returncode, "no answer within %gs" % limit)
        return None, ""
    finally:
        _release(child)
    lines = out.split(b"\n")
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


def ok_record(nonce):
    return ("__CPU_SAVIOR_OK_%s\n" % nonce).encode()


class SetupFailed(errors.GuardError):
    def __init__(self, text, no_folder):
        errors.GuardError.__init__(self, text)
        self.no_folder = no_folder


def _held_back(data, prefix):
    for k in range(min(len(prefix) - 1, len(data)), 0, -1):
        if data.endswith(prefix[:k]):
            return k
    return 0


def _tee_stderr(stream, first):
    try:
        while True:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                return
            if not first:
                line = chunk.decode("utf-8", "replace").strip().splitlines()[:1]
                if line:
                    first.append(line[0])
            say.put("stderr", chunk)
    except (OSError, ValueError):
        return


def ssh_stream(host, script, folder, out=None, abandon=None, cwd=None):
    out = out or say.Relay("stdout")
    nonce = new_nonce()
    prefix = marker_prefix(nonce)
    ok = ok_record(nonce)
    ending = re.compile(re.escape(prefix) + rb"(\d+)\n")
    argv = [ssh_bin()] + SSH_OPTIONS + [host, stream_command(script, folder, cwd or folder)]
    child = _spawn(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    first = []
    tee = threading.Thread(target=_tee_stderr, args=(child.stderr, first), daemon=True)
    tee.start()
    try:
        child.stdin.write(('my $nonce = "%s";\n' % nonce).encode() + RELAY.encode())
        child.stdin.close()
    except OSError as e:
        log.error("transport: could not hand the relay to ssh %s: %s: %s" % (host, type(e).__name__, e))
    fd = child.stdout.fileno()
    rc = None
    started = False
    unknown = False
    refused = None
    nope = NOT_STARTED.encode()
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
            if not started and not unknown:
                if data.startswith(ok):
                    started = True
                    data = data[len(ok):]
                elif data.startswith(nope) and b"\n" in data:
                    refused = data.split(b"\n", 1)[0][len(nope):]
                    pend = b""
                    break
                elif chunk and (ok.startswith(data) or nope.startswith(data) or data.startswith(nope)):
                    pend = data
                    continue
                else:
                    unknown = True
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
    if pend and rc is None and started:
        out.write(pend)
    out.flush()
    if left:
        threading.Thread(target=child.wait, daemon=True).start()
        log.warn("transport: stopped waiting on ssh to %s; it and the job are left alone" % host)
        return None
    tee.join(2.0)
    if refused is not None:
        reason = first[0] if first else "the peer refused before starting it"
        log.error("transport: could not start the job on %s: %s" % (host, reason))
        raise SetupFailed("could not start the job on %s: %s" % (host, reason), refused == b" cwd")
    if not started:
        log.error("transport: no start record from %s (ssh code %s); the job may be running" % (host, child.returncode))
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


def _rsync_argv(rsync_path, source, dest, extra=()):
    argv = [rsync_bin(), "-a", "-s", "--from0", "--files-from=-"] + list(extra)
    if rsync_path:
        argv.append("--rsync-path=" + rsync_path)
    return argv + ["-e", ssh_command_line(), source, dest]


def push(host, root, relative_files, remote_dir, rsync_path):
    listing = b"\0".join(f.encode() for f in relative_files) + (b"\0" if relative_files else b"")
    return rsync_run(_rsync_argv(rsync_path, root.rstrip("/") + "/", "%s:%s/" % (host, remote_dir)), listing)


def pull(host, remote_dir, relative_files, local_dir, rsync_path):
    listing = b"\0".join(f.encode() for f in relative_files) + (b"\0" if relative_files else b"")
    return rsync_run(_rsync_argv(rsync_path, "%s:%s/" % (host, remote_dir), local_dir.rstrip("/") + "/", ["-L"]), listing)
