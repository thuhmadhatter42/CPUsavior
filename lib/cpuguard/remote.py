import os
import re
import shlex
import shutil
import signal
import tempfile
import threading
import time

from cpuguard import cleanup, copyback, errors, home, knobs, lanes, log, peers, say, slots, store, transport


MARK_OUTSIDE = 'my $r = abs_path(shift); for (@ARGV) { my $p = abs_path($_); print defined $p && index($p, "$r/") == 0 ? "" : "\\001", $_, "\\0" }'
PEER_PATH = "PATH=/usr/local/bin:/opt/homebrew/bin:$PATH"
PIDFILE = ".cpu-savior.pid"
PID_WRAPPER = 'echo $$ > "$1"; LC_ALL=C /bin/ps -o lstart= -p $$ >> "$1"; shift; exec "$@"'
COPY_FAILED = 74
LINK_MARK = "CPU_SAVIOR_LINK_MARK"
REFUSED_FILE = ".cpu-savior.refused"
REFUSED_RC = 75
REFUSALS = {"app": "CPU Savior is not open on %s", "lane": "could not set up the lane on %s"}


class NotStarted(errors.GuardError):
    pass


class Refused(NotStarted):
    pass


def refuse():
    mark = os.environ[LINK_MARK]
    log.error("run: CPU Savior is not open on this Mac; the linked job was not run here (%s)" % mark)
    try:
        with open(mark, "w") as f:
            f.write("app\n")
    except OSError as e:
        log.error("run: could not tell the sender the job was not run: %s: %s" % (type(e).__name__, e))
        say.tell("cpu-guard run: CPU Savior is not open on this Mac; the job was not run\n")
    return REFUSED_RC


def folder_name(lane):
    return re.sub(r"[^A-Za-z0-9._ -]", "_", lane).strip() or "lane"


def temp_folder(lane, ticket):
    return "%s/%s-%s-mbp" % (cleanup.FOLDER, folder_name(lane), ticket)


def home_path(folder):
    return '"$HOME"/' + shlex.quote(folder)


class Journey:
    def __init__(self, granted, lane, label, assessment, link):
        self.granted = granted
        self.ticket = granted["ticket"]
        self.lane = lane
        self.label = label
        self.assessment = assessment
        self.name = granted["remote"]["peer"]
        self.host = link["host"]
        self.peer = peers.read_safe(self.name)
        if not self.peer:
            raise NotStarted("the record of %s is unreadable" % self.name)
        self.tmp = temp_folder(lane, self.ticket)
        self.signum = None
        self.phase = None
        self.run_done = threading.Event()
        self.abandon = threading.Event()
        self.not_started = False
        self.no_folder = None
        self.refused = None
        self.refusal = home_path("%s/%s.%s" % (self.tmp, REFUSED_FILE, transport.new_nonce()))
        self.remote_pid = None
        self.pidfile = home_path(self.tmp + "/" + PIDFILE)
        self.transfer_s = 0.0
        self.run_s = 0.0
        self.patterns = []
        self.kept_why = None
        self.ran = False
        self.sent = {}

    def mark(self, phase, **more):
        try:
            slots.patch_remote(self.ticket, phase=phase, transfer_s=round(self.transfer_s, 2), run_s=round(self.run_s, 2), tmp=self.tmp, **more)
        except Exception as e:
            log.error("remote: could not record phase %s for %s: %s: %s" % (phase, self.ticket, type(e).__name__, e))

    def on_signal(self, signum, frame):
        first = self.signum is None
        self.signum = signum
        if self.phase == "running":
            threading.Thread(target=self.stop_remote, args=(signum, first), daemon=True).start()
        else:
            transport.interrupt(signum)

    def stop_remote(self, signum, wait):
        pf = self.pidfile
        tries = max(10, int(knobs.cleanup_grace_s() * 2))
        send = ('i=0; while [ -z "$(sed -n 2p %(pf)s 2>/dev/null)" ] && [ $i -lt %(tries)d ]; do sleep 0.5; i=$((i+1)); done; s=$(sed -n 2p %(pf)s 2>/dev/null); [ -n "$s" ] || exit 3; '
                'p=$(sed -n 1p %(pf)s); [ "$(LC_ALL=C /bin/ps -o lstart= -p "$p" 2>/dev/null)" = "$s" ] || exit 4; g=$(/bin/ps -o pgid= -p "$p" | tr -d " "); [ -n "$g" ] && kill -%(signum)d -- "-$g" && echo "$p"' % {"pf": pf, "tries": tries, "signum": signum})
        rc, text = transport.ssh_capture(self.host, send, tries * 0.5 + knobs.ssh_timeout_s())
        if rc == 0:
            self.remote_pid = text.strip()
        if rc == 3:
            log.warn("remote: the pidfile of %s on %s did not appear within %gs; signal %d was not passed on" % (self.ticket, self.name, tries * 0.5, signum))
        elif rc == 4:
            log.warn("remote: the pid recorded for %s on %s is no longer that job; signal %d was not sent" % (self.ticket, self.name, signum))
        elif rc != 0:
            log.error("remote: could not pass signal %d on to the job %s on %s" % (signum, self.ticket, self.name))
        if wait and not self.run_done.wait(knobs.cleanup_grace_s()):
            log.error("remote: %s on %s did not exit within %gs of signal %d; its folder is kept" % (self.ticket, self.name, knobs.cleanup_grace_s(), signum))
            log.warn("remote: job %s still running on %s (pid %s) after interrupt; left alone" % (self.ticket, self.name, self.remote_pid or "unknown"))
            self.abandon.set()

    def copy_in(self):
        job = self.assessment["job"]
        started = time.time()
        rc, _ = transport.ssh_capture(self.host, "mkdir -p %s" % home_path(self.tmp))
        if rc != 0:
            return False
        names = job.names
        if self.patterns:
            try:
                self.sent = copyback.snapshot(job.root, job.rel, names, self.patterns)
            except OSError as e:
                log.error("remote: could not record what %s sends: %s: %s" % (self.ticket, type(e).__name__, e))
                return False
        ok = transport.push(self.host, job.root, names, self.tmp, self.peer.get("rsync")) == 0
        self.transfer_s += time.time() - started
        return ok

    def script(self, argv, cores):
        remote_lane = "mbp-" + self.lane
        guard = peers.GUARD
        return ("trap : INT TERM HUP; %s && { %s status --json | grep -q %s || %s lane set %s --priority low >/dev/null || { echo lane > %s; exit %d; }; } && %s=%s /bin/sh -c %s sh %s %s run --lane %s --who %s --label %s --cores %d -- %s"
                % (PEER_PATH, guard, shlex.quote('"name": "%s"' % remote_lane), guard, shlex.quote(remote_lane), self.refusal, REFUSED_RC, LINK_MARK, self.refusal, shlex.quote(PID_WRAPPER), self.pidfile, guard,
                   shlex.quote(remote_lane), shlex.quote("mbp-" + self.ticket), shlex.quote(lanes.clean_label(self.label)), self.granted["remote"]["cores"],
                   " ".join(shlex.quote(a) for a in argv)))

    def why_refused(self, rc):
        if rc != REFUSED_RC:
            return None
        answered, text = transport.ssh_capture(self.host, "[ ! -e %s ] || cat %s" % (self.refusal, self.refusal))
        if answered != 0 or not text.strip():
            return None
        return REFUSALS.get(text.strip(), REFUSALS["app"]) % self.name

    def run_command(self, argv):
        started = time.time()
        self.phase = "running"
        if self.signum:
            self.phase = "returning"
            self.run_done.set()
            return 0
        self.ran = True
        try:
            rc = self.stream(argv)
            self.refused = self.why_refused(rc)
        finally:
            self.phase = "returning"
            self.run_done.set()
        self.run_s = time.time() - started
        return rc

    def stream(self, argv):
        try:
            where = os.path.normpath(os.path.join(self.tmp, self.assessment["job"].rel))
            return transport.ssh_stream(self.host, self.script(argv, self.granted["remote"]["cores"]), home_path(self.tmp), abandon=self.abandon, cwd=home_path(where))
        except transport.SetupFailed as e:
            self.not_started = True
            if e.no_folder:
                self.no_folder = str(e)
                return 126
            say.tell("CPU Savior: %s; %s is not rerun\n" % (e, self.ticket))
            return 126

    def copy_back(self, patterns):
        if not patterns:
            return True
        if self.signum:
            return False
        started = time.time()
        try:
            return self.fetch(patterns)
        except Exception as e:
            log.error("remote: copy-back of %s from %s broke: %s: %s" % (self.ticket, self.name, type(e).__name__, e))
            return False
        finally:
            self.transfer_s += time.time() - started

    def fetch(self, patterns):
        job = self.assessment["job"]
        where = os.path.normpath(os.path.join(self.tmp, job.rel))
        expand = ("cd %s || exit 1; IFS=; for g in %s; do for f in $g; do case $f in -*) f=./$f;; esac; if [ -e \"$f\" ]; then find -L \"$f\" -type f -exec /usr/bin/perl -MCwd=abs_path -e %s %s {} + || exit 1; fi; done; done"
                  % (home_path(where), " ".join(shlex.quote(p) for p in patterns), shlex.quote(MARK_OUTSIDE), home_path(self.tmp)))
        rc, text = transport.ssh_capture(self.host, expand)
        if rc != 0:
            return False
        found = sorted(set(os.path.normpath(n) for n in text.split("\0") if n))
        leaving = [n[1:] for n in found if n.startswith("\x01")]
        if leaving:
            self.kept_why = "copy-back refused %s, a link that leaves the repo" % ", ".join(leaving)
            log.error("remote: %s: %s on %s; not fetched" % (self.ticket, self.kept_why, self.name))
        found = [n for n in found if not n.startswith(("\x01", copyback.OWN_PREFIX + "."))]
        if not found:
            return not leaving
        os.makedirs(home.path_of("returns"), exist_ok=True)
        staging = tempfile.mkdtemp(prefix=self.ticket + "-", dir=home.path_of("returns"))
        try:
            if transport.pull(self.host, where, found, staging, self.peer.get("rsync")) != 0:
                return False
            for key, landed in copyback.merge(staging, job.root, job.rel, self.sent, self.name):
                say.tell("CPU Savior: %s was not overwritten; the one from %s is beside it as %s\n" % (key, self.name, landed))
            return not leaving
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def record_folder(self):
        try:
            cleanup.add(self.name, self.tmp, time.time(), "mbp-" + self.ticket, driver=os.getpid())
        except Exception as e:
            log.error("remote: could not record the folder of %s on %s: %s: %s" % (self.ticket, self.name, type(e).__name__, e))
            raise NotStarted("could not record the folder of %s for cleanup" % self.ticket)

    def owe_results(self):
        try:
            cleanup.owe(self.name, self.tmp)
        except Exception as e:
            log.error("remote: could not mark that %s on %s owes results: %s: %s" % (self.tmp, self.name, type(e).__name__, e))
            self.clean_up(0.0)
            raise NotStarted("could not record the results %s will owe" % self.ticket)

    def keep_results(self, why):
        note = cleanup.fetch_note(why, self.name, self.host, self.tmp, self.ticket)
        say.tell("CPU Savior: %s\n" % note)
        log.error("remote: %s" % note)
        try:
            cleanup.keep(self.name, self.tmp, "mbp-" + self.ticket, note)
        except Exception as e:
            log.error("remote: could not record that %s on %s is kept: %s: %s" % (self.tmp, self.name, type(e).__name__, e))

    def clean_up(self, grace):
        try:
            cleanup.clean(self.name, self.host, self.tmp, grace, "mbp-" + self.ticket)
        except Exception as e:
            log.error("remote: cleanup of %s on %s failed, the job's exit code stands: %s: %s" % (self.tmp, self.name, type(e).__name__, e))

    def queue_folder(self):
        try:
            cleanup.add(self.name, self.tmp, time.time(), None)
        except Exception as e:
            log.error("remote: could not queue the cleanup of %s on %s: %s: %s" % (self.tmp, self.name, type(e).__name__, e))

    def keep_folder(self, grace):
        say.tell("CPU Savior: the folder of %s on %s stays until %s shows the job gone; cleanup is queued\n" % (self.ticket, self.name, self.name))
        log.error("remote: %s on %s may still be running; folder %s kept, cleanup queued" % (self.ticket, self.name, self.tmp))
        try:
            cleanup.add(self.name, self.tmp, time.time() + grace, "mbp-" + self.ticket)
        except Exception as e:
            log.error("remote: could not queue the cleanup of %s on %s: %s: %s" % (self.tmp, self.name, type(e).__name__, e))


def execute(granted, argv, assessment, lane, label):
    config = store.load_config()
    journey = Journey(granted, lane, label, assessment, config["links"][granted["remote"]["peer"]])
    patterns = assessment["returns"]
    old = {}
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        old[s] = signal.signal(s, journey.on_signal)
    try:
        return drive(journey, argv, patterns)
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def drive(j, argv, patterns):
    j.patterns = patterns
    say.tell("CPU Savior: %s goes to %s (%s, %d cores): copying.\n" % (j.ticket, j.name, j.host, j.granted["remote"]["cores"]))
    j.record_folder()
    j.mark("copying")
    if not j.copy_in() or j.signum:
        j.mark("cleaning")
        j.clean_up(knobs.cleanup_grace_s() if j.signum else 0.0)
        if j.signum:
            return 128 + j.signum
        raise NotStarted("could not copy %s to %s" % (j.ticket, j.name))
    if patterns:
        j.owe_results()
    j.mark("running")
    say.tell("CPU Savior: %s running on %s.\n" % (j.ticket, j.name))
    rc = j.run_command(argv)
    interrupted = j.signum is not None
    if j.no_folder:
        j.mark("cleaning")
        j.clean_up(0.0)
        raise NotStarted(j.no_folder)
    if j.refused and not interrupted:
        j.mark("cleaning")
        j.clean_up(0.0)
        raise Refused(j.refused)
    if j.not_started:
        j.mark("cleaning", rc=rc)
        j.queue_folder()
        return rc
    if interrupted:
        code = 128 + j.signum
        if rc is None:
            j.mark("lost")
        else:
            j.mark("cleaning", rc=rc)
        if patterns and j.ran:
            j.keep_results("interrupted")
        elif rc is None:
            j.keep_folder(knobs.cleanup_grace_s())
        else:
            j.clean_up(0.0)
        return code
    if rc is None:
        j.mark("lost")
        say.tell("CPU Savior: lost the connection to %s during %s; not rerun\n" % (j.name, j.ticket))
        if patterns:
            j.keep_results("connection lost")
        else:
            j.keep_folder(knobs.cleanup_grace_s())
        return 255
    j.mark("returning", rc=rc)
    if not j.copy_back(patterns):
        j.mark("cleaning", rc=rc)
        j.keep_results("copy-back interrupted" if j.signum else j.kept_why or "copy-back failed")
        return rc or COPY_FAILED
    j.mark("cleaning", rc=rc)
    j.clean_up(0.0)
    return rc
