import os
import re
import shlex
import signal
import sys
import threading
import time

from cpuguard import cleanup, errors, knobs, lanes, log, peers, say, slots, store, transport


GLOB = re.compile(r"^[A-Za-z0-9._/*?\[\]+@%=,:-]+$")
PEER_PATH = "PATH=/usr/local/bin:/opt/homebrew/bin:$PATH"
PIDFILE = ".cpu-savior.pid"
PID_WRAPPER = 'echo $$ > "$1"; shift; exec "$@"'


class NotStarted(errors.GuardError):
    pass


def check_returns(paths):
    for p in paths:
        if not GLOB.match(p) or p.startswith("/") or ".." in p.split("/"):
            raise errors.GuardError("--return %r: a relative path or glob inside the repo, no spaces" % p)
    return list(paths)


def folder_name(lane):
    return re.sub(r"[^A-Za-z0-9._ -]", "_", lane).strip() or "lane"


def temp_folder(lane, ticket):
    return "Downloads/%s temp/%s-mbp" % (folder_name(lane), ticket)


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
        self.remote_pid = None
        self.pidfile = home_path(self.tmp + "/" + PIDFILE)
        self.transfer_s = 0.0
        self.run_s = 0.0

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
        send = 'i=0; while [ ! -s %s ] && [ $i -lt %d ]; do sleep 0.5; i=$((i+1)); done; [ -s %s ] || exit 3; p=$(cat %s 2>/dev/null) && [ -n "$p" ] && kill -%d "$p" && echo "$p"' % (pf, tries, pf, pf, signum)
        rc, text = transport.ssh_capture(self.host, send)
        if rc == 0:
            self.remote_pid = text.strip()
        if rc == 3:
            log.warning("remote: the pidfile of %s on %s did not appear within %gs; signal %d was not passed on" % (self.ticket, self.name, tries * 0.5, signum))
        elif rc != 0:
            log.error("remote: could not pass signal %d on to the job %s on %s" % (signum, self.ticket, self.name))
        if wait and not self.run_done.wait(knobs.cleanup_grace_s()):
            log.error("remote: %s on %s did not exit within %gs of signal %d; its folder is kept" % (self.ticket, self.name, knobs.cleanup_grace_s(), signum))
            log.warning("remote: job %s still running on %s (pid %s) after interrupt; left alone" % (self.ticket, self.name, self.remote_pid or "unknown"))
            self.abandon.set()

    def copy_in(self):
        job = self.assessment["job"]
        started = time.time()
        rc, _ = transport.ssh_capture(self.host, "mkdir -p %s" % home_path(self.tmp))
        if rc != 0:
            return False
        names = job.names
        ok = transport.push(self.host, job.root, names, self.tmp, self.peer.get("rsync")) == 0
        self.transfer_s += time.time() - started
        return ok

    def script(self, argv, cores):
        job = self.assessment["job"]
        where = os.path.normpath(os.path.join(self.tmp, job.rel))
        remote_lane = "mbp-" + self.lane
        guard = peers.GUARD
        return ("cd %s && %s && { %s status --json | grep -q %s || %s lane set %s --priority low >/dev/null; } && /bin/sh -c %s sh %s %s run --lane %s --who %s --label %s --cores %d -- %s"
                % (home_path(where), PEER_PATH, guard, shlex.quote('"name": "%s"' % remote_lane), guard, shlex.quote(remote_lane), shlex.quote(PID_WRAPPER), self.pidfile, guard,
                   shlex.quote(remote_lane), shlex.quote("mbp-" + self.ticket), shlex.quote(lanes.clean_label(self.label)), self.granted["remote"]["cores"],
                   " ".join(shlex.quote(a) for a in argv)))

    def run_command(self, argv):
        started = time.time()
        self.phase = "running"
        if self.signum:
            self.phase = "returning"
            self.run_done.set()
            return 0
        try:
            rc = self.stream(argv)
        finally:
            self.phase = "returning"
            self.run_done.set()
        self.run_s = time.time() - started
        return rc

    def stream(self, argv):
        try:
            return transport.ssh_stream(self.host, self.script(argv, self.granted["remote"]["cores"]), home_path(self.tmp), abandon=self.abandon)
        except transport.SetupFailed as e:
            self.not_started = True
            sys.stderr.write("CPU Savior: %s; %s is not rerun\n" % (e, self.ticket))
            return 126

    def copy_back(self, patterns):
        if not patterns:
            return True
        job = self.assessment["job"]
        started = time.time()
        where = os.path.normpath(os.path.join(self.tmp, job.rel))
        expand = "cd %s && IFS= && for g in %s; do for f in $g; do if [ -e \"$f\" ]; then printf '%%s\\n' \"$f\"; fi; done; done" % (home_path(where), " ".join(shlex.quote(p) for p in patterns))
        rc, text = transport.ssh_capture(self.host, expand)
        if rc is None:
            return False
        found = [l for l in text.splitlines() if l]
        ok = True
        if found:
            ok = transport.pull(self.host, where, found, os.path.join(job.root, job.rel), self.peer.get("rsync")) == 0
        self.transfer_s += time.time() - started
        return ok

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
        sys.stderr.write("CPU Savior: the folder of %s on %s stays until %s shows the job gone; cleanup is queued\n" % (self.ticket, self.name, self.name))
        log.error("remote: %s on %s may still be running; folder %s kept, cleanup queued" % (self.ticket, self.name, self.tmp))
        try:
            cleanup.add(self.name, self.tmp, time.time() + grace, "mbp-" + self.ticket)
        except Exception as e:
            log.error("remote: could not queue the cleanup of %s on %s: %s: %s" % (self.tmp, self.name, type(e).__name__, e))


def execute(granted, argv, assessment, lane, label, returns):
    config = store.load_config()
    journey = Journey(granted, lane, label, assessment, config["links"][granted["remote"]["peer"]])
    patterns = check_returns(list(returns) + lanes.lane_option(config, lane, "offload_return"))
    old = {}
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        old[s] = signal.signal(s, journey.on_signal)
    try:
        return drive(journey, argv, patterns)
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def drive(j, argv, patterns):
    say.tell("CPU Savior: %s goes to %s (%s, %d cores): copying.\n" % (j.ticket, j.name, j.host, j.granted["remote"]["cores"]))
    j.mark("copying")
    if not j.copy_in() or j.signum:
        j.mark("cleaning")
        j.clean_up(knobs.cleanup_grace_s() if j.signum else 0.0)
        if j.signum:
            return 128 + j.signum
        raise NotStarted("could not copy %s to %s" % (j.ticket, j.name))
    j.mark("running")
    say.tell("CPU Savior: %s running on %s.\n" % (j.ticket, j.name))
    rc = j.run_command(argv)
    if j.not_started:
        j.mark("cleaning", rc=rc)
        j.queue_folder()
        return rc
    if j.signum:
        code = 128 + j.signum
        if rc is None:
            j.mark("lost")
            j.keep_folder(knobs.cleanup_grace_s())
        else:
            j.mark("cleaning", rc=rc)
            j.clean_up(0.0)
        return code
    if rc is None:
        j.mark("lost")
        sys.stderr.write("CPU Savior: lost the connection to %s during %s; not rerun\n" % (j.name, j.ticket))
        j.keep_folder(knobs.cleanup_grace_s())
        return 255
    j.mark("returning", rc=rc)
    if not j.copy_back(patterns):
        log.error("remote: copy-back from %s failed for %s" % (j.name, j.ticket))
        sys.stderr.write("CPU Savior: could not copy the results back from %s for %s\n" % (j.name, j.ticket))
    j.mark("cleaning", rc=rc)
    j.clean_up(0.0)
    return rc
