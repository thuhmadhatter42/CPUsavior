import json
import os
import shlex
import signal
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase, CLI, ROOT


class KeeperCase(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        self.keepers = set()
        self.cli("pool", "set", "8")

    def tearDown(self):
        try:
            self.keepers.update(r["keeper"]["pid"] for r in self.running() if r.get("keeper"))
        except (OSError, ValueError):
            pass
        for p in self.procs:
            if p.poll() is None:
                p.kill()
        end = time.time() + 10
        while time.time() < end and any(alive(k) for k in self.keepers):
            time.sleep(0.05)
        left = [k for k in self.keepers if alive(k)]
        for k in left:
            os.kill(k, signal.SIGKILL)
        GuardCase.tearDown(self)
        self.assertEqual(left, [], "keeper processes left running after the test")

    def state(self):
        try:
            with open(os.path.join(self.home, "state.json")) as f:
                return json.load(f)
        except FileNotFoundError:
            return {"running": []}

    def running(self):
        return self.state()["running"]

    def enter(self, holder, cores, env=None, lane="K"):
        r = self.cli("enter", "--holder", str(holder.pid), "--lane", lane, "--cores", str(cores), env=env or {})
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.ticket_of(holder.pid)

    def ticket_of(self, pid):
        return [r["ticket"] for r in self.running() if pid in r["pids"]][0]

    def keeper_of(self, ticket):
        k = [r for r in self.running() if r["ticket"] == ticket][0]["keeper"]
        self.keepers.add(k["pid"])
        return k

    def kill(self, pid):
        os.kill(pid, signal.SIGKILL)
        return time.time()

    def slot_files(self):
        d = os.path.join(self.home, "slots")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return not subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip().startswith("Z")


class CrashReclaim(KeeperCase):
    def test_a_job_killed_with_sigkill_gives_its_cores_back_within_a_second(self):
        h = self.holder()
        ticket = self.enter(h, 2)
        self.assertEqual(self.keeper_of(ticket)["mode"], "event")
        t0 = self.kill(h.pid)
        self.wait_until(lambda: not self.running(), timeout=1.0, step=0.01)
        self.assertLess(time.time() - t0, 1.0)
        self.wait_until(lambda: "release %s" % ticket in self.log_text(), timeout=5.0, step=0.01)
        self.assertIn("cause=exited", self.log_text())

    def test_a_waiter_is_admitted_by_the_release_not_by_its_poll(self):
        a = self.holder()
        ticket = self.enter(a, 8)
        b = self.popen_cli("run", "--lane", "K", "--cores", "8", "--", "true", env={"CPU_GUARD_POLL": "5"})
        self.wait_until(lambda: "queued t-2" in self.log_text())
        time.sleep(5.6)
        self.assertIsNone(b.poll())
        t0 = self.kill(a.pid)
        self.wait_until(lambda: "admit t-2" in self.log_text(), timeout=2.0, step=0.01)
        self.assertLess(time.time() - t0, 1.0)
        self.assertEqual(b.wait(timeout=10), 0)

    def test_a_crashed_keeper_is_detected_and_respawned_while_the_job_lives(self):
        h = self.holder()
        ticket = self.enter(h, 2)
        old = self.keeper_of(ticket)["pid"]
        self.kill(old)
        self.wait_until(lambda: not alive(old))
        self.assertEqual(self.status()["keepers_lost"], 1)
        new = self.wait_until(lambda: (self.running() and self.running()[0].get("keeper") or {}).get("pid"))
        self.assertNotEqual(new, old)
        self.keepers.add(new)
        self.assertEqual(self.running()[0]["ticket"], ticket)
        self.assertRegex(self.log_text(), r"WARNING.*keeper lost for %s, respawned" % ticket)
        t0 = self.kill(h.pid)
        self.wait_until(lambda: not self.running(), timeout=1.0, step=0.01)

    def test_a_crashed_keeper_and_a_dead_job_drop_the_ticket(self):
        h = self.holder()
        ticket = self.enter(h, 2)
        k = self.keeper_of(ticket)["pid"]
        self.kill(k)
        self.kill(h.pid)
        self.wait_until(lambda: not alive(k) and not alive(h.pid))
        self.assertEqual(self.status()["running"], [])
        self.assertEqual(self.status()["keepers_lost"], 1)
        self.assertIn("keeper lost and holder gone", self.log_text())
        self.assertEqual(self.slot_files(), [])

    def test_a_killed_run_with_a_live_child_keeps_its_slot_until_the_child_ends(self):
        r = self.popen_cli("run", "--lane", "K", "--cores", "2", "--", "sleep", "30")
        self.wait_until(lambda: self.running() and len(self.running()[0]["pids"]) == 2)
        ticket = self.running()[0]["ticket"]
        child = self.running()[0]["pids"][1]
        self.keeper_of(ticket)
        self.wait_until(lambda: child in helpers_pids(self.home, ticket))
        self.kill(r.pid)
        r.wait(timeout=5)
        time.sleep(0.5)
        self.assertEqual([x["ticket"] for x in self.status()["running"]], [ticket])
        t0 = self.kill(child)
        self.wait_until(lambda: not self.running(), timeout=1.0, step=0.01)

    def test_the_polling_fallback_is_shown_and_still_releases(self):
        h = self.holder()
        env = {"CPU_GUARD_NO_KQUEUE": "1", "CPU_GUARD_KEEPER_POLL": "0.2"}
        self.env.update(env)
        ticket = self.enter(h, 2)
        k = self.keeper_of(ticket)
        self.assertEqual(k["mode"], "polling")
        row = self.status()["running"][0]
        self.assertEqual(row["keeper"], "polling")
        self.assertIn("CPU_GUARD_NO_KQUEUE", row["keeper_why"])
        self.assertRegex(self.log_text(), r"WARNING.*keeper %s .*mode=polling.*kqueue unavailable" % ticket)
        t0 = self.kill(h.pid)
        self.wait_until(lambda: not self.running(), timeout=2.0, step=0.01)

    def test_a_job_started_before_keepers_existed_is_reaped_by_its_pids(self):
        h = self.holder()
        state = {"version": 1, "seq": 5, "queue": [], "cpu_idle": None, "last_admit_ts": 0,
                 "running": [{"ticket": "t-5", "seq": 5, "lane": "K", "who": "", "label": "old", "cores": 2, "pids": [h.pid],
                              "since": "2026-12-14T10:00:00-08:00", "since_ts": time.time(), "waited": 0, "adopted": False}]}
        with open(os.path.join(self.home, "state.json"), "w") as f:
            json.dump(state, f)
        row = self.status()["running"][0]
        self.assertEqual((row["keeper"], row["jobserver"]), ("polling", False))
        self.assertIn("no keeper", row["keeper_why"])
        self.kill(h.pid)
        self.wait_until(lambda: not self.status()["running"])

    def test_lock_files_left_by_a_reboot_are_cleaned(self):
        os.makedirs(os.path.join(self.home, "slots"))
        for n in ("t-9.lock", "t-9.fifo", "t-9.pids"):
            open(os.path.join(self.home, "slots", n), "w").close()
        self.status()
        self.assertEqual(self.slot_files(), [])
        self.assertIn("cleanup slot files of t-9", self.log_text())


def helpers_pids(home, ticket):
    try:
        with open(os.path.join(home, "slots", ticket + ".pids")) as f:
            return set(int(x) for x in f.read().split())
    except FileNotFoundError:
        return set()


class Sampling(KeeperCase):
    def test_the_keeper_records_the_jobs_memory_in_its_entry(self):
        self.env["CPU_GUARD_KEEPER_SAMPLE"] = "0.3"
        h = self.holder()
        self.enter(h, 2)
        row = self.wait_until(lambda: [r for r in self.running() if "mem_now" in r], timeout=5)[0]
        self.assertGreaterEqual(row["mem_peak"], row["mem_now"])


class NeverASignal(KeeperCase):
    def witness(self, seconds):
        d = os.path.join(self.work, "it's a dir")
        os.makedirs(d, exist_ok=True)
        marks = os.path.join(d, "marks")
        trap = 'echo "SIGNAL" >> %s' % shlex.quote(marks)
        body = '#!/bin/sh\ntrap %s TERM INT HUP USR1 USR2\necho up >> %s\nsleep %s\necho end >> %s\n' % (
            shlex.quote(trap), shlex.quote(marks), seconds, shlex.quote(marks))
        return self.write("job", body, 0o755), marks

    def read(self, marks):
        try:
            with open(marks) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    def test_no_job_ever_gets_a_signal_from_the_guard_or_its_keeper(self):
        script, marks = self.witness(1.5)
        r = self.cli("run", "--lane", "K", "--cores", "2", "--", script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(marks), ["up", "end"])

    def test_the_witness_records_a_signal_that_is_sent(self):
        script, marks = self.witness(1)
        p = self.spawn([script])
        self.wait_until(lambda: "up" in self.read(marks))
        os.kill(p.pid, signal.SIGTERM)
        p.wait(timeout=15)
        self.assertEqual(self.read(marks), ["up", "SIGNAL", "end"])

    def test_the_keeper_and_the_jobserver_hold_no_signal_call(self):
        for name in ("keeper.py", "jobserver.py", "wake.py"):
            with open(os.path.join(ROOT, "lib", "cpuguard", name)) as f:
                text = f.read()
            for word in ("os.kill", "killpg", "send_signal", "SIGSTOP", "SIGTERM", "SIGKILL"):
                self.assertNotIn(word, text, "%s mentions %s" % (name, word))


class KeepersWriteOnlyInTheirHome(KeeperCase):
    def test_every_file_a_keeper_makes_is_under_the_scratch_home(self):
        h = self.holder()
        ticket = self.enter(h, 3)
        self.keeper_of(ticket)
        for n in self.slot_files():
            self.assertTrue(os.path.realpath(os.path.join(self.home, "slots", n)).startswith(os.path.realpath(self.home)))
        self.kill(h.pid)
        self.wait_until(lambda: not self.running())
        self.wait_until(lambda: self.slot_files() == [])


if __name__ == "__main__":
    unittest.main()
