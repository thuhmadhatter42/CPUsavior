import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase, PY, load_cli_module

cg = load_cli_module()

LOCKER = "import fcntl,os,sys\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT,0o644)\nfcntl.flock(fd,fcntl.LOCK_EX)\nprint('held',flush=True)\nsys.stdin.read()"
SPINNER = "import os,time\nos.nice(19)\nend=time.time()+%d\nwhile time.time()<end: pass"
LONGER_THAN_THE_LIMITS = 13
LOAD_LOOPS, LOAD_SECONDS = (8, 180) if helpers.TEST_LONG else (2, 20)


class Line(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        for args in (("pool", "set", "1"), ("pool", "set-ceiling", "1.0")):
            r = self.cli(*args)
            self.assertEqual(r.returncode, 0, r.stderr)

    def quiet_cli(self, *args, **kw):
        return self.popen_cli(*args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.work, **kw)

    def state(self):
        with open(os.path.join(self.home, "state.json")) as f:
            return json.load(f)

    def queued(self):
        return [q["ticket"] for q in self.state()["queue"]]

    def hog(self):
        p = self.quiet_cli("run", "--cores", "1", "--lane", "hog", "--", "sleep", "600")
        self.wait_until(lambda: self.status()["running"], timeout=60)
        return p

    def marker(self, name):
        return os.path.join(self.work, name)

    def job(self, name, **kw):
        before = set(self.queued())
        p = self.quiet_cli("run", "--cores", "1", "--lane", "repo", "--", "touch", self.marker(name), **kw)
        self.wait_until(lambda: set(self.queued()) - before, timeout=60)
        return p

    def lock_elsewhere(self):
        p = self.spawn([PY, "-c", LOCKER, os.path.join(self.home, "lock")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    def unlock(self, p):
        p.stdin.close()
        p.wait(timeout=30)

    def end(self, p):
        p.terminate()
        p.wait(timeout=60)

    def all_ran(self, names):
        self.wait_until(lambda: all(os.path.exists(self.marker(n)) for n in names), timeout=90)

    def assert_no_ghost(self):
        self.wait_until(lambda: not self.status()["running"] and not self.status()["queue"], timeout=60)


class BusyLock(Line):
    def test_a_run_waiter_keeps_its_place_and_the_jobs_behind_get_their_turn(self):
        hog = self.hog()
        self.job("first")
        ticket = self.queued()[0]
        lock = self.lock_elsewhere()
        time.sleep(LONGER_THAN_THE_LIMITS)
        self.assertFalse(os.path.exists(self.marker("first")), self.log_text())
        self.unlock(lock)
        self.assertEqual(self.queued(), [ticket], self.log_text())
        for name in ("b", "c", "d"):
            self.job(name)
        self.end(hog)
        self.all_ran(["first", "b", "c", "d"])
        self.assert_no_ghost()
        self.assertNotIn("running ungated", self.log_text())
        self.assertIn("keeps its place", self.log_text())

    def test_an_enter_waiter_keeps_its_place_and_the_jobs_behind_get_their_turn(self):
        hog = self.hog()
        holder = self.holder(600)
        waiter = self.popen_cli("enter", "--holder", str(holder.pid), "--cores", "1", "--lane", "shell", cwd=self.work, stderr=subprocess.DEVNULL)
        self.wait_until(lambda: len(self.queued()) == 1, timeout=60)
        ticket = self.queued()[0]
        lock = self.lock_elsewhere()
        time.sleep(LONGER_THAN_THE_LIMITS)
        self.assertIsNone(waiter.poll(), self.log_text())
        self.unlock(lock)
        self.assertEqual(self.queued(), [ticket], self.log_text())
        for name in ("b", "c", "d"):
            self.job(name)
        self.end(hog)
        out = waiter.communicate(timeout=90)[0]
        self.assertIn("CPU_GUARD_TICKET=%s " % ticket, out)
        self.end(holder)
        self.all_ran(["b", "c", "d"])
        self.assert_no_ghost()

    def test_a_job_that_goes_ungated_while_the_lock_is_busy_leaves_the_line(self):
        hog = self.hog()
        app = self.write("app-there", "")
        self.quiet_cli("run", "--cores", "1", "--lane", "gone", "--", "sh", "-c", "touch %s; exec sleep 600" % shlex.quote(self.marker("ungated")),
                       env={"CPU_GUARD_APP": "file:" + app})
        self.wait_until(lambda: len(self.queued()) == 1, timeout=60)
        lock = self.lock_elsewhere()
        os.unlink(app)
        self.wait_until(lambda: os.path.exists(self.marker("ungated")), timeout=60)
        self.unlock(lock)
        self.job("behind")
        self.end(hog)
        self.all_ran(["behind"])
        self.wait_until(lambda: not self.status()["queue"], timeout=30)

    def test_a_release_that_finds_the_lock_busy_still_frees_the_slot(self):
        holder = self.holder(600)
        r = self.cli("enter", "--holder", str(holder.pid), "--cores", "1", "--lane", "shell")
        self.assertEqual(r.returncode, 0, r.stderr)
        ticket = self.state()["running"][0]["ticket"]
        lock = self.lock_elsewhere()
        r = self.cli("leave", "--ticket", ticket)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.unlock(lock)
        self.assertIsNone(holder.poll())
        self.assertEqual(self.status()["running"], [], self.log_text())
        self.assertEqual(self.status()["running"], [])
        self.assertEqual(self.log_text().count("release %s lane=shell held=" % ticket), 1, self.log_text())
        self.assertEqual(os.listdir(os.path.join(self.home, "line")), [])


class InProcess(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        cg.savior.reset()

    def entry(self, ticket, seq):
        return {"ticket": ticket, "seq": seq, "lane": "a", "who": "", "label": "", "holder": os.getpid(), "waiter": os.getpid(), "since": "x", "since_ts": time.time()}

    def state_with(self, *entries):
        state = cg.store.default_state()
        state["seq"] = len(entries)
        state["queue"] = list(entries)
        return state

    def test_an_entry_whose_live_waiter_stopped_waiting_leaves_the_line(self):
        state = self.state_with(self.entry("t-1", 1), self.entry("t-2", 2), self.entry("t-3", 3))
        stopped = cg.claim.waiting("t-1")
        waiting = cg.claim.waiting("t-2")
        self.addCleanup(os.close, waiting)
        os.close(stopped)
        cg.slots.reap(state)
        self.assertEqual([q["ticket"] for q in state["queue"]], ["t-2", "t-3"])
        self.assertIn("no longer waits", self.log_text())

    def locks_free(self, seen):
        def probe(*a):
            try:
                with cg.store.locked(timeout=0.2):
                    seen.append(True)
            except cg.errors.GuardError:
                seen.append(False)
            return "somebody"
        return probe

    def test_a_keeper_is_respawned_only_after_the_lock_is_free(self):
        run = {"ticket": "t-1", "lane": "a", "cores": 1, "pids": [os.getpid()], "keeper": {"pid": 999999}}
        seen = []
        cg.slotfiles.ensure()
        with mock.patch.object(cg.keeper, "spawn", self.locks_free(seen)):
            with cg.store.locked():
                self.assertEqual(cg.keeper.settle(cg.store.default_state(), run, False), "respawned")
        self.assertEqual(seen, [True])

    def test_the_owner_of_a_reniced_process_is_looked_up_after_the_lock_is_free(self):
        seen, said = [], []
        with mock.patch.object(cg.meter, "who_of", self.locks_free(seen)):
            with cg.store.locked():
                cg.meter.log_with_owner(said.append, 5, "by ", ".")
        self.assertEqual((seen, said), ([True], ["by somebody."]))

    def test_the_machine_size_is_read_without_starting_a_process(self):
        os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
        expect = [int(subprocess.check_output(["/usr/sbin/sysctl", "-n", n], timeout=60)) for n in ("hw.logicalcpu", "hw.memsize")]
        cg.machine._HW.clear()
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a process was started")):
            got = [cg.machine.sysctl_int(n) for n in ("hw.logicalcpu", "hw.memsize")]
        self.assertEqual(got, expect)

    def queue_me(self):
        with cg.store.locked():
            cg.store.atomic_write(cg.home.path_of("state.json"), self.state_with(self.entry("t-1", 1)))

    def test_a_resume_of_a_ticket_under_another_waiter_leaves_it_in_the_line(self):
        with cg.store.locked():
            cg.store.atomic_write(cg.home.path_of("state.json"), self.state_with(dict(self.entry("t-1", 1), waiter=os.getppid())))
        with self.assertRaises(cg.errors.GuardError):
            cg.slots.acquire("a", "", "", os.getpid(), resume="t-1")
        self.assertEqual([q["ticket"] for q in cg.store.load_state()["queue"]], ["t-1"])

    def test_a_resumed_waiter_that_finds_the_lock_busy_keeps_its_place(self):
        self.queue_me()
        real, calls = cg.store.locked, []

        def busy_twice(*a, **kw):
            calls.append(1)
            if len(calls) <= 2:
                raise cg.errors.Busy("lock busy")
            return real(*a, **kw)
        os.environ["CPU_GUARD_POLL"] = "0.01"
        with mock.patch.object(cg.store, "locked", busy_twice), mock.patch.object(cg.keeper, "launch", lambda run: run):
            granted = cg.slots.acquire("a", "", "", os.getpid(), resume="t-1")
        self.assertEqual(granted["ticket"], "t-1")

    def test_no_waiting_proof_is_left_to_judge_while_the_waiter_reexecs(self):
        self.queue_me()
        stamps = iter(["old", "new", "new", "new"])
        proof = cg.claim.path("t-1", cg.claim.WAIT)
        seen = []

        def reexec(ticket, stamp):
            seen.append(os.path.exists(proof))
            return True
        with mock.patch.object(cg.reload, "code_stamp", lambda: next(stamps, "new")), mock.patch.object(cg.reload, "reexec", reexec), \
                mock.patch.object(cg.keeper, "launch", lambda run: run), mock.patch.object(cg.admission, "paced", lambda *a: len(seen) == 0):
            os.environ["CPU_GUARD_POLL"] = "0.01"
            cg.slots.acquire("a", "", "", os.getpid(), resume="t-1")
        self.assertEqual(seen, [False])


class Soak(Line):
    poll = "2"
    WAITERS = 30

    def test_thirty_waiters_under_cpu_load_lose_no_place_and_leave_no_ghost(self):
        limit = mock.patch.object(helpers, "SPAWN_LIMIT_SECONDS", LOAD_SECONDS + 300)
        limit.start()
        self.addCleanup(limit.stop)
        hog = self.hog()
        names = ["w%d" % i for i in range(self.WAITERS)]
        for name in names:
            self.job(name)
        line = self.queued()
        end = time.time() + LOAD_SECONDS
        loops = [self.spawn([PY, "-c", SPINNER % LOAD_SECONDS]) for _ in range(LOAD_LOOPS)]
        while True:
            lock = self.lock_elsewhere()
            time.sleep(LONGER_THAN_THE_LIMITS)
            self.unlock(lock)
            time.sleep(max(1, min(30, end - time.time())))
            self.assertEqual(self.queued(), line, self.log_text()[-3000:])
            if time.time() >= end:
                break
        for p in loops:
            helpers.reap(p)
        self.end(hog)
        self.wait_until(lambda: all(os.path.exists(self.marker(n)) for n in names), timeout=240)
        self.assert_no_ghost()
        text = self.log_text()
        for bad in ("running ungated", "no longer waits", "vanished"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
