import os
import re
import shlex
import signal
import sys
import time

from cpuguard import cleanup, errors, knobs, lanes, log, peers, say, slots, store, transport


GLOB = re.compile(r"^[A-Za-z0-9._/*?\[\]+@%=,:-]+$")
PEER_PATH = "PATH=/usr/local/bin:/opt/homebrew/bin:$PATH"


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
        self.peer = peers.read(self.name)
        self.tmp = temp_folder(lane, self.ticket)
        self.signum = None
        self.transfer_s = 0.0
        self.run_s = 0.0

    def mark(self, phase, **more):
        slots.patch_remote(self.ticket, phase=phase, transfer_s=round(self.transfer_s, 2), run_s=round(self.run_s, 2), tmp=self.tmp, **more)

    def on_signal(self, signum, frame):
        self.signum = signum
        transport.interrupt(signum)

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
        return ("cd %s && %s && { %s status --json | grep -q %s || %s lane set %s --priority low >/dev/null; } && %s run --lane %s --who %s --label %s --cores %d -- %s"
                % (home_path(where), PEER_PATH, guard, shlex.quote('"name": "%s"' % remote_lane), guard, shlex.quote(remote_lane), guard,
                   shlex.quote(remote_lane), shlex.quote("mbp-" + self.ticket), shlex.quote(lanes.clean_label(self.label)), self.granted["remote"]["cores"],
                   " ".join(shlex.quote(a) for a in argv)))

    def run_command(self, argv):
        started = time.time()
        rc = transport.ssh_stream(self.host, self.script(argv, self.granted["remote"]["cores"]))
        self.run_s = time.time() - started
        return rc

    def copy_back(self, patterns):
        if not patterns:
            return True
        job = self.assessment["job"]
        started = time.time()
        where = os.path.normpath(os.path.join(self.tmp, job.rel))
        expand = "cd %s && for g in %s; do for f in $g; do [ -e \"$f\" ] && printf '%%s\\n' \"$f\"; done; done" % (home_path(where), " ".join(patterns))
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
        cleanup.clean(self.name, self.host, self.tmp, grace)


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
    if rc is None:
        j.mark("lost")
        sys.stderr.write("CPU Savior: lost the connection to %s during %s; not rerun\n" % (j.name, j.ticket))
        j.clean_up(knobs.cleanup_grace_s())
        return 128 + j.signum if j.signum else 255
    if j.signum:
        j.mark("cleaning", rc=rc)
        j.clean_up(knobs.cleanup_grace_s())
        return 128 + j.signum
    j.mark("returning", rc=rc)
    if not j.copy_back(patterns):
        log.error("remote: copy-back from %s failed for %s" % (j.name, j.ticket))
        sys.stderr.write("CPU Savior: could not copy the results back from %s for %s\n" % (j.name, j.ticket))
    j.mark("cleaning", rc=rc)
    j.clean_up(0.0)
    return rc
