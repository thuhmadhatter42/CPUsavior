import json
import os
import re
import unittest

import helpers
from helpers import start_cost
from test_pool_load import InProcess, PoolCase, cg, job, run


def pressure_file(case, level):
    path = os.path.join(case.work, "pressure")
    staged = path + ".new"
    with open(staged, "w") as f:
        f.write(str(level))
    os.replace(staged, path)
    return path


def stays_queued(case, env, tickets, polls=3):
    for _ in range(polls):
        queue = json.loads(case.cli("status", "--json", env=env).stdout)["queue"]
        case.assertEqual([q["ticket"] for q in queue], tickets)


class MemoryReading(PoolCase):
    def test_the_real_reading_is_a_known_level(self):
        with InProcess(self):
            r = cg.machine.memory_reading()
        self.assertIn(r["level"], (1, 2, 4))
        self.assertEqual(r["pressure"], {1: "normal", 2: "warn", 4: "critical"}[r["level"]])

    def test_status_sends_the_pressure_and_the_gate(self):
        for level, name in ((1, "normal"), (2, "warn"), (4, "critical")):
            s = json.loads(self.cli("status", "--json", env={"CPU_GUARD_FAKE_MEMORY": str(level)}).stdout)
            self.assertEqual(s["memory"], {"pressure": name, "level": level})
            self.assertEqual(s["memory_limit"], "warn")
        out = self.cli("status", env={"CPU_GUARD_FAKE_MEMORY": "2"}).stdout
        self.assertIn("memory pressure warn (level 2) · memory gate holds new jobs at warn", out)

    def test_an_unreadable_reading_is_an_error_never_a_pass(self):
        for bad in ("lots", "3", "0", ""):
            r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_MEMORY": bad})
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("kern.memorystatus_vm_pressure_level", r.stderr)
            with InProcess(self, CPU_GUARD_FAKE_MEMORY=bad):
                with self.assertRaises(cg.errors.GuardError):
                    cg.machine.memory_reading()
        self.assertIn("status failed: GuardError", self.log_text())

    def test_a_waiter_whose_readings_fail_is_still_admitted_and_logs_once(self):
        self.cli("pool", "set-memory", "critical")
        h = self.holder()
        for name, env in (("memory level", {"CPU_GUARD_FAKE_MEMORY": "lots"}),
                          ("cpu", {"CPU_GUARD_FAKE_CPU": "x,y"}),
                          ("available memory", {"CPU_GUARD_FAKE_MEM_AVAIL": "lots"})):
            r = self.cli("enter", "--lane", "only", "--holder", str(h.pid), env=env, timeout=20)
            self.assertEqual(r.returncode, 0, (name, r.stderr))
            self.assertIn("CPU_GUARD_TICKET", r.stdout, name)
            self.assertNotIn("letting the job through ungated", self.log_text())
            self.assertEqual(self.log_text().count("%s reading unreadable, treated as unknown with no hold" % name), 1, name)
            self.cli("leave", "--ticket", re.search(r"CPU_GUARD_TICKET=\W*(t-\d+)", r.stdout).group(1))

    def test_a_warning_is_logged_once_while_a_reading_stays_bad(self):
        self.addCleanup(cg.admission._unreadable.clear)
        with InProcess(self, CPU_GUARD_FAKE_MEMORY="lots"):
            config = cg.store.load_config()
            for _ in range(3):
                self.assertIsNone(cg.admission.read_machine(config)[1])
        self.assertEqual(self.log_text().count("memory level reading unreadable"), 1)


class MemoryGate(PoolCase):
    def test_default_is_warn_and_set_memory_takes_off_warn_or_critical(self):
        self.assertEqual(self.status()["memory_limit"], "warn")
        for mode in ("critical", "off", "warn"):
            self.assertEqual(self.cli("pool", "set-memory", mode).returncode, 0)
            self.assertEqual(self.status()["memory_limit"], mode)
            self.assertIn("memory gate set %s" % mode, self.log_text())
        self.cli("pool", "set-memory", "off")
        self.assertIn("memory gate off", self.cli("status").stdout)
        for bad in ("on", "auto", "70", "3"):
            r = self.cli("pool", "set-memory", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("invalid choice", r.stderr)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"memory_gate": "loud", "lanes": {"X": {}}}, f)
        self.assertEqual(self.status()["lanes"], [])
        self.assertIn("memory_gate 'loud'", self.log_text())

    def test_normal_pressure_admits(self):
        c = dict(cg.store.default_config(), pool=8)
        st = {"seq": 9, "running": [run("r", "B", 4)], "queue": [job("a", "A", 1)]}
        self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, 1))
        self.assertEqual(helpers.pick_head(cg, c, st, 8, None, 1)["ticket"], "a")
        self.assertEqual(cg.admission.wait_reasons(c, st, 8, None, 1)["a"]["blocked_by"], "ready")
        h1 = self.holder()
        r1 = self.cli("enter", "--lane", "first", "--holder", str(h1.pid), timeout=20)
        h2 = self.holder()
        r2 = self.cli("enter", "--lane", "second", "--holder", str(h2.pid), timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-1", r1.stdout)
        self.assertIn("CPU_GUARD_TICKET=t-2", r2.stdout)

    def test_warn_holds_new_jobs_with_the_reason(self):
        c = dict(cg.store.default_config(), pool=8)
        st = {"seq": 9, "running": [run("r", "B", 4)], "queue": [job("a", "A", 1)]}
        for level in (2, 4):
            self.assertEqual(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, level), "memory")
            self.assertIsNone(helpers.pick_head(cg, c, st, 8, None, level))
            w = cg.admission.wait_reasons(c, st, 8, None, level)["a"]
            self.assertEqual((w["blocked_by"], w["reason"]), ("memory", "memory pressure %s" % cg.machine.MEMORY_LEVELS[level]))
        self.assertEqual(cg.admission.line_place(c, {"seq": 9, "running": [run("r", "B", 4)], "queue": []}, job("n", "D", 2), 8, None, 2)["position"], 1)
        self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, None))
        env = {"CPU_GUARD_FAKE_MEMORY": "@" + pressure_file(self, 2)}
        h1 = self.holder()
        self.cli("enter", "--lane", "first", "--holder", str(h1.pid), env=env, timeout=20)
        h2 = self.holder()
        p = self.popen_cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual(d["queue"][0]["blocked_by"], "memory")
        self.assertIn("(memory pressure warn)", self.cli("status", env=env).stdout)
        stays_queued(self, env, ["t-2"])
        self.assertIsNone(p.poll())
        pressure_file(self, 1)
        out, err = p.communicate(timeout=15)
        self.assertIn("export CPU_GUARD_TICKET=t-2", out)
        self.assertIn("; waiting: memory pressure warn. t-2, lane second.", err)

    def test_the_critical_gate_admits_at_warn_and_holds_at_critical(self):
        c = dict(cg.store.default_config(), pool=8, memory_gate="critical")
        st = {"seq": 9, "running": [run("r", "B", 4)], "queue": [job("a", "A", 1)]}
        self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, 1))
        self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, 2))
        self.assertEqual(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, 4), "memory")
        self.cli("pool", "set-memory", "critical")
        path = pressure_file(self, 2)
        env = {"CPU_GUARD_FAKE_MEMORY": "@" + path}
        h1 = self.holder()
        self.cli("enter", "--lane", "first", "--holder", str(h1.pid), env=env, timeout=20)
        h2 = self.holder()
        r = self.cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env, timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-2", r.stdout)
        pressure_file(self, 4)
        self.cli("leave", "--ticket", "t-2", env=env)
        h3 = self.holder()
        p = self.popen_cli("enter", "--lane", "third", "--holder", str(h3.pid), env=env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual(d["queue"][0]["blocked_by"], "memory")
        pressure_file(self, 2)
        out, err = p.communicate(timeout=15)
        self.assertIn("export CPU_GUARD_TICKET=t-3", out)

    def test_off_never_holds(self):
        c = dict(cg.store.default_config(), pool=8, memory_gate="off")
        st = {"seq": 9, "running": [run("r", "B", 4)], "queue": [job("a", "A", 1)]}
        for level in (None, 1, 2, 4):
            self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, level))
        self.assertIsNone(cg.knobs.gate_memory(c))
        self.cli("pool", "set-memory", "off")
        env = {"CPU_GUARD_FAKE_MEMORY": "4"}
        h1 = self.holder()
        self.cli("enter", "--lane", "first", "--holder", str(h1.pid), env=env, timeout=20)
        h2 = self.holder()
        r = self.cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env, timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-2", r.stdout)

    def test_nothing_running_goes_in_at_any_pressure(self):
        c = dict(cg.store.default_config(), pool=8)
        st = {"seq": 9, "running": [], "queue": [job("a", "A", 1)]}
        self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, None, 4))
        h = self.holder()
        r = self.cli("enter", "--lane", "only", "--holder", str(h.pid), env={"CPU_GUARD_FAKE_MEMORY": "4"}, timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)

    def test_a_held_waiter_keeps_its_place_and_nobody_jumps_ahead(self):
        c = dict(cg.store.default_config(), pool=8, lanes={"E": {"cores": 4}, "F": {"cores": 2}, "R": {"cores": 2}})
        st = {"seq": 9, "running": [run("r", "R", 2)], "queue": [job("e", "E", 1), job("f", "F", 2)]}
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, None, 2))
        self.assertEqual(dict((t, w["blocked_by"]) for t, w in cg.admission.wait_reasons(c, st, 8, None, 2).items()), {"e": "memory", "f": "memory"})
        self.assertEqual(helpers.pick_head(cg, c, st, 8, None, 1)["ticket"], "e")
        k = max(1.0, start_cost() / 0.05)
        env = {"CPU_GUARD_FAKE_MEMORY": "@" + pressure_file(self, 2)}
        h1 = self.holder()
        self.cli("enter", "--lane", "first", "--holder", str(h1.pid), env=env, timeout=20 * k)
        h2, h3 = self.holder(), self.holder()
        p2 = self.popen_cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env)
        self.wait_until(lambda: len(json.loads(self.cli("status", "--json", env=env).stdout)["queue"]) == 1, timeout=15 * k)
        p3 = self.popen_cli("enter", "--lane", "third", "--holder", str(h3.pid), env=env)
        d = self.wait_until(lambda: (lambda x: len(x["queue"]) == 2 and x)(json.loads(self.cli("status", "--json", env=env).stdout)), timeout=15 * k)
        self.assertEqual([(q["ticket"], q["position"], q["blocked_by"]) for q in d["queue"]], [("t-2", 1, "memory"), ("t-3", 2, "memory")])
        stays_queued(self, env, ["t-2", "t-3"])
        self.assertEqual((p2.poll(), p3.poll()), (None, None))
        pressure_file(self, 1)
        out2, _ = p2.communicate(timeout=15 * k)
        self.assertIn("export CPU_GUARD_TICKET=t-2", out2)
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual([(q["ticket"], q["position"], q["blocked_by"]) for q in d["queue"]], [("t-3", 1, "cores")])
        self.assertIsNone(p3.poll())

    def test_running_jobs_are_never_touched(self):
        env = {"CPU_GUARD_FAKE_MEMORY": "@" + pressure_file(self, 1)}
        h1 = self.holder()
        self.cli("enter", "--lane", "first", "--holder", str(h1.pid), env=env, timeout=20)
        before = [(r["ticket"], r["pids"], r["cores"]) for r in self.status()["running"]]
        pressure_file(self, 4)
        h2 = self.holder()
        p = self.popen_cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env)
        self.wait_until(lambda: json.loads(self.cli("status", "--json", env=env).stdout)["queue"])
        stays_queued(self, env, ["t-2"])
        after = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual([(r["ticket"], r["pids"], r["cores"]) for r in after["running"]], before)
        self.assertIsNone(h1.poll())
        self.assertIsNone(p.poll())


if __name__ == "__main__":
    unittest.main()
