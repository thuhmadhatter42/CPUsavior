import json
import os
import time
import unittest

from helpers import GuardCase

MBP = "hw.logicalcpu=10,hw.memsize=%d" % (32 << 30)


class CoresCase(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = MBP

    def enter(self, lane, holder=None, **kw):
        h = holder or self.holder()
        r = self.cli("enter", "--lane", lane, "--holder", str(h.pid), timeout=kw.pop("timeout", 20), **kw)
        return h, r

    def dead_pid(self):
        p = self.spawn(["true"])
        p.wait()
        return p.pid


class RunningLaneCores(CoresCase):
    def test_cores_change_while_running_is_recorded_and_waits_for_the_next_run(self):
        h, r = self.enter("artemis")
        self.assertIn("CPU_GUARD_JOBS=4", r.stdout)
        r = self.cli("lane", "set", "artemis", "--cores", "2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("t-1 keeps 4 cores until it ends; its next run gets 2", r.stdout)
        run = self.status()["running"][0]
        self.assertEqual((run["cores"], run["lane_cores"], run["cores_changed"]), (4, 2, True))
        self.assertIn("t-1 keeps 4 cores until it ends; its next run gets 2", self.log_text())
        self.assertIsNone(h.poll())
        self.cli("leave", "--ticket", "t-1")
        h2, r = self.enter("artemis")
        self.assertIn("CPU_GUARD_JOBS=2", r.stdout)
        run = self.status()["running"][0]
        self.assertEqual((run["cores"], run["lane_cores"], run["cores_changed"]), (2, 2, False))


class NextRunCores(CoresCase):
    def test_the_next_run_never_shows_more_cores_than_the_pool(self):
        self.enter("artemis")
        self.cli("lane", "set", "artemis", "--cores", "8")
        self.cli("pool", "set", "3")
        self.assertIn("(next run 3)", self.cli("status").stdout)


class RoutedJobCores(CoresCase):
    def test_a_job_sent_to_the_linked_mac_is_never_marked_changed(self):
        h, r = self.enter("artemis")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        path = os.path.join(self.home, "state.json")
        with open(path) as f:
            st = json.load(f)
        st["running"][0].update(cores=0, host="sofia", how="peer",
                                remote={"peer": "sofia", "cores": 4, "mem_gb": 8.0, "mem_source": "default", "phase": "running", "tmp": None, "rc": None})
        with open(path, "w") as f:
            json.dump(st, f)
        r = self.cli("lane", "set", "artemis", "--cores", "2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("keeps", r.stdout)
        self.assertNotIn("keeps", self.log_text())
        run = self.status()["running"][0]
        self.assertEqual((run["ticket"], run["cores"], run["cores_changed"]), ("t-1", 0, False))
        self.assertNotIn("next run", self.cli("status").stdout)


class Adopt(CoresCase):
    def test_adopt_counts_a_running_process_against_the_pool_and_never_touches_it(self):
        b = self.holder(60)
        r = self.cli("adopt", str(b.pid), "--lane", "artemis", "--label", "agent build")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("t-1", r.stdout)
        s = self.status()
        run = s["running"][0]
        self.assertEqual((run["lane"], run["cores"], run["pids"], run["adopted"], run["label"]), ("artemis", 4, [b.pid], True, "agent build"))
        self.assertEqual(s["cores_in_use"], 4)
        self.assertIn("adopt t-1 lane=artemis pid=%d cores=4" % b.pid, self.log_text())
        h, r2 = self.enter("kitchen")
        self.assertIn("CPU_GUARD_TICKET=t-2", r2.stdout)
        h3 = self.holder()
        p = self.popen_cli("enter", "--lane", "third", "--holder", str(h3.pid))
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(self.status()))
        self.assertEqual(d["queue"][0]["blocked_by"], "cores")
        self.cli("leave", "--ticket", "t-1")
        out, _ = p.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-3", out)
        self.assertIsNone(b.poll())

    def test_an_adopted_process_that_ends_is_reaped(self):
        b = self.holder(60)
        self.cli("adopt", str(b.pid), "--lane", "x")
        b.kill()
        b.wait()
        self.assertEqual(self.status()["running"], [])

    def test_adopt_refusals(self):
        b = self.holder(60)
        for args, code, why in ((["0", "--lane", "x"], 2, "a process id"), (["1", "--lane", "x"], 2, "a process id"),
                                (["abc", "--lane", "x"], 2, "a process id"), ([str(self.dead_pid()), "--lane", "x"], 1, "is not running"),
                                ([str(b.pid)], 2, "--lane")):
            r = self.cli("adopt", *args)
            self.assertEqual(r.returncode, code, (args, r.stderr))
            self.assertIn(why, r.stderr)
        self.assertEqual(self.cli("adopt", str(b.pid), "--lane", "x").returncode, 0)
        r = self.cli("adopt", str(b.pid), "--lane", "y")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already held by t-1", r.stderr)
        c = self.holder(60)
        r = self.cli("adopt", str(c.pid), "--lane", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["lane"] for x in self.status()["running"]], ["x", "x"])


class StderrClosed(CoresCase):
    def test_a_waiter_whose_stderr_closes_stays_in_line_and_never_runs_ungated(self):
        h1, r = self.enter("first")
        self.cli("lane", "set", "second", "--cores", "8")
        h2 = self.holder()
        p = self.popen_cli("enter", "--lane", "second", "--holder", str(h2.pid), env={"CPU_GUARD_FAKE_CPU": "90,5,5"})
        p.stderr.close()
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(0.6)
        self.assertIsNone(p.poll())
        self.cli("leave", "--ticket", "t-1")
        out = p.stdout.read()
        p.wait(timeout=15)
        self.assertIn("export CPU_GUARD_TICKET=t-2", out)
        self.assertIn("stderr closed", self.log_text())
        self.assertNotIn("enter failed", self.log_text())


class Tonight(CoresCase):
    def test_load_average_176_never_gates_the_kitchen_goes_in_on_free_cores(self):
        env = {"CPU_GUARD_FAKE_LOAD": "176", "CPU_GUARD_FAKE_CPU": "0,0,100"}
        a, r = self.enter("artemis", env=env)
        self.assertIn("CPU_GUARD_JOBS=4", r.stdout)
        t0 = time.time()
        k, r = self.enter("thekitchen", env=env)
        self.assertLess(time.time() - t0, 3)
        self.assertIn("CPU_GUARD_TICKET=t-2", r.stdout)
        self.assertIn("CPU_GUARD_JOBS=4", r.stdout)
        self.assertNotIn("waiting", r.stderr)
        s = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((s["pool"], s["reserve"], s["cores_in_use"], s["queue"], s["load"][0]), (8, 2, 8, [], 176.0))
        h3 = self.holder()
        p = self.popen_cli("enter", "--lane", "third", "--holder", str(h3.pid), env=env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual((d["queue"][0]["blocked_by"], d["queue"][0]["reason"]), ("cores", "0.0 free, needs 2 to start (4 cores)"))
        self.assertIsNone(p.poll())

    def test_the_mac_really_busy_holds_the_kitchen(self):
        env = {"CPU_GUARD_FAKE_LOAD": "0", "CPU_GUARD_FAKE_CPU": "31,44,25"}
        self.enter("artemis", env=env)
        h = self.holder()
        p = self.popen_cli("enter", "--lane", "thekitchen", "--holder", str(h.pid), env=env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual(d["queue"][0]["reason"], "0.0 free, needs 2 to start (4 cores)")
        self.assertEqual((d["cores_busy"], d["cores_free"]), (7.5, -3.5))
        self.assertIsNone(p.poll())


if __name__ == "__main__":
    unittest.main()
