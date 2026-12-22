import json
import os
import time
import unittest

import helpers
from helpers import GuardCase, load_cli_module

cg = load_cli_module()

MBP = "hw.logicalcpu=10,hw.memsize=%d" % (32 << 30)


def fake_sysctl(logical, gb):
    return "hw.logicalcpu=%d,hw.memsize=%d" % (logical, int(gb * (1 << 30)))


class InProcess(object):
    def __init__(self, test, **env):
        self.test, self.env, self.saved = test, env, {}

    def __enter__(self):
        for k in set(self.env) | {"CPU_GUARD_HOME", "CPU_GUARD_FAKE_SYSCTL", "CPU_GUARD_FAKE_LOAD", "CPU_GUARD_FAKE_CPU", "CPU_GUARD_FAKE_MEMORY"}:
            self.saved[k] = os.environ.get(k)
        for k in ("CPU_GUARD_FAKE_SYSCTL", "CPU_GUARD_FAKE_LOAD", "CPU_GUARD_FAKE_CPU", "CPU_GUARD_FAKE_MEMORY"):
            os.environ.pop(k, None)
        os.environ["CPU_GUARD_HOME"] = self.test.home
        os.environ.update(self.env)
        cg.log.reset_logs()
        return self

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cg.log.reset_logs()


def job(ticket, lane, seq):
    return {"ticket": ticket, "lane": lane, "seq": seq, "holder": os.getpid(), "waiter": os.getpid()}


def run(ticket, lane, cores):
    return {"ticket": ticket, "lane": lane, "cores": cores, "pids": [os.getpid()], "seq": 0}


class PoolCase(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = MBP

    def enter(self, lane, env=None):
        h = self.holder()
        return h, self.cli("enter", "--lane", lane, "--holder", str(h.pid), env=env or {}, timeout=20)


class PoolMath(PoolCase):
    def calculated(self, logical, gb):
        with InProcess(self, CPU_GUARD_FAKE_SYSCTL=fake_sysctl(logical, gb)):
            return cg.knobs.calculated_pool()

    def test_calculated_is_the_min_of_logical_cpus_and_half_the_ram(self):
        self.assertEqual(self.calculated(10, 32), 10)
        self.assertEqual(self.calculated(24, 64), 24)
        self.assertEqual(self.calculated(12, 16), 8)
        self.assertEqual(self.calculated(8, 5), 2)
        self.assertEqual(self.calculated(4, 1), 1)
        self.assertEqual(self.calculated(16, 33.9), 16)

    def test_unreadable_hardware_numbers_are_an_error_never_a_guess(self):
        for fake, missing in (("hw.logicalcpu=6", "hw.memsize"), ("hw.memsize=%d" % (64 << 30), "hw.logicalcpu")):
            with InProcess(self, CPU_GUARD_FAKE_SYSCTL=fake):
                with self.assertRaises(cg.errors.GuardError) as ctx:
                    cg.knobs.calculated_pool()
                self.assertIn(missing, str(ctx.exception))
        r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_SYSCTL": "hw.logicalcpu=6"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("hw.memsize could not be read", r.stderr)

    def test_explicit_pool_wins_and_auto_clears_it(self):
        env = {"CPU_GUARD_FAKE_SYSCTL": fake_sysctl(12, 16)}
        self.assertEqual(self.cli("pool", "set", "3", env=env).returncode, 0)
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((d["pool"], d["pool_mode"], d["pool_calculated"]), (3, "set", 6))
        self.assertIn("(set)", self.cli("status", env=env).stdout)
        self.assertEqual(self.cli("pool", "auto", env=env).returncode, 0)
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((d["pool"], d["pool_mode"], d["pool_calculated"]), (6, "auto", 6))
        self.assertIn("(auto: 8 calculated, 2 reserved for J)", self.cli("status", env=env).stdout)
        self.cli("pool", "set", "5", env=env)
        self.assertEqual(self.cli("pool", "set", "auto", env=env).returncode, 0)
        self.assertEqual(json.loads(self.cli("status", "--json", env=env).stdout)["pool_mode"], "auto")
        self.assertEqual(self.cli("pool", "set", "default", env=env).returncode, 2)


class Reserve(PoolCase):
    def test_the_auto_pool_holds_the_reserve_for_j(self):
        s = self.status()
        self.assertEqual((s["pool"], s["pool_mode"], s["pool_calculated"], s["reserve"]), (8, "auto", 8, 2))
        self.assertEqual(self.cli("pool", "reserve", "0").returncode, 0)
        self.assertEqual((self.status()["pool"], self.status()["reserve"]), (10, 0))
        self.assertEqual(self.cli("pool", "reserve", "3").returncode, 0)
        self.assertEqual(self.status()["pool"], 7)
        self.assertIn("reserve set 3 (auto pool 7)", self.log_text())
        self.assertIn("(auto: 10 calculated, 3 reserved for J)", self.cli("status").stdout)

    def test_a_pool_set_by_hand_is_taken_as_given(self):
        self.cli("pool", "set", "10")
        s = self.status()
        self.assertEqual((s["pool"], s["pool_mode"], s["reserve"]), (10, "set", 2))

    def test_reserve_refusals(self):
        for bad in ("-1", "x", "1.5"):
            r = self.cli("pool", "reserve", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("0 or more", r.stderr)
        r = self.cli("pool", "reserve", "10")
        self.assertEqual(r.returncode, 1)
        self.assertIn("leaves no cores", r.stderr)
        self.assertEqual(self.status()["reserve"], 2)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"reserve": "2", "lanes": {"X": {}}}, f)
        self.assertEqual(self.status()["lanes"], [])
        self.assertIn("reserve '2'", self.log_text())
        with InProcess(self, CPU_GUARD_FAKE_SYSCTL=MBP):
            with self.assertRaises(cg.errors.GuardError) as ctx:
                cg.knobs.pool_size(dict(cg.store.default_config(), reserve=10))
            self.assertIn("leaves no cores", str(ctx.exception))


class LoadGate(PoolCase):
    def test_off_by_default_and_never_holds_a_job_with_free_cores(self):
        s = self.status()
        self.assertEqual((s["load_limit"], s["load_limit_mode"]), (None, "off"))
        c = dict(cg.store.default_config(), pool=8)
        st = {"seq": 9, "running": [run("r", "B", 4)], "queue": [job("a", "A", 1)]}
        for busy in (None, 0.0, 99.9, 100.0):
            self.assertIsNone(cg.admission.blocked_by(c, st, job("a", "A", 1), 8, busy))
            self.assertEqual(helpers.pick_head(cg, c, st, 8, busy)["ticket"], "a")

    def test_set_load_takes_off_auto_or_a_busy_percent(self):
        self.assertEqual(self.cli("pool", "set-load", "70").returncode, 0)
        s = self.status()
        self.assertEqual((s["load_limit"], s["load_limit_mode"]), (70, "set"))
        self.assertEqual(self.cli("pool", "set-load", "72.5").returncode, 0)
        self.assertEqual(self.status()["load_limit"], 72.5)
        self.assertEqual(self.cli("pool", "set-load", "auto").returncode, 0)
        s = self.status()
        self.assertEqual((s["load_limit"], s["load_limit_mode"]), (80, "auto"))
        self.assertEqual(self.cli("pool", "set-load", "off").returncode, 0)
        s = self.status()
        self.assertEqual((s["load_limit"], s["load_limit_mode"]), (None, "off"))
        self.assertIn("load gate off", self.cli("status").stdout)
        for bad in ("0", "101", "x", "-3", "1000"):
            r = self.cli("pool", "set-load", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("1 to 100", r.stderr)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"load_gate": 250, "lanes": {"X": {}}}, f)
        self.assertEqual(self.status()["lanes"], [])
        self.assertIn("load_gate 250", self.log_text())

    def test_the_gate_reads_cpu_busy_only_while_a_job_runs(self):
        c = dict(cg.store.default_config(), pool=8, load_gate=70)
        idle = {"seq": 9, "running": [], "queue": [job("a", "A", 1)]}
        busy = {"seq": 9, "running": [run("r", "B", 2)], "queue": [job("a", "A", 1)]}
        self.assertIsNone(cg.admission.blocked_by(c, idle, job("a", "A", 1), 8, 99.0))
        self.assertEqual(cg.admission.blocked_by(c, busy, job("a", "A", 1), 8, 70.0), "load")
        self.assertIsNone(cg.admission.blocked_by(c, busy, job("a", "A", 1), 8, 69.9))
        self.assertIsNone(cg.admission.blocked_by(c, busy, job("a", "A", 1), 8, None))
        self.assertEqual(cg.admission.wait_reasons(c, busy, 8, 90.0)["a"]["blocked_by"], "load")
        self.assertEqual(cg.admission.wait_reasons(c, busy, 8, 90.0)["a"]["reason"], "CPU 90% busy, the load gate waits at 70%")
        p = cg.admission.line_place(c, {"seq": 9, "running": [run("r", "B", 2)], "queue": []}, job("n", "D", 2), 8, 90.0)
        self.assertEqual((p["position"], p["ahead"]), (1, []))
        self.assertTrue(cg.say.place_text(p, "you're").endswith("(nobody ahead); waiting: CPU 90% busy, the load gate waits at 70%"))

    def test_nobody_jumps_ahead_while_the_gate_holds_the_head(self):
        c = dict(cg.store.default_config(), pool=8, load_gate=50, lanes={"E": {"cores": 4}, "F": {"cores": 2}, "R": {"cores": 2}})
        st = {"seq": 9, "running": [run("r", "R", 2)], "queue": [job("e", "E", 1), job("f", "F", 2)]}
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, 60.0))
        self.assertEqual(helpers.pick_head(cg, c, st, 8, 10.0)["ticket"], "e")

    def test_a_waiter_holds_for_cpu_busy_then_goes_in(self):
        cpu = os.path.join(self.work, "cpu")
        with open(cpu, "w") as f:
            f.write("60,30,100")
        env = {"CPU_GUARD_FAKE_CPU": "@" + cpu}
        self.cli("pool", "set-load", "70")
        h1, r = self.enter("first", env)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)
        h2 = self.holder()
        p = self.popen_cli("enter", "--lane", "second", "--holder", str(h2.pid), env=env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual(d["queue"][0]["blocked_by"], "load")
        time.sleep(0.6)
        self.assertIsNone(p.poll())
        with open(cpu + ".new", "w") as f:
            f.write("20,10,100")
        os.replace(cpu + ".new", cpu)
        out, err = p.communicate(timeout=15)
        self.assertIn("export CPU_GUARD_TICKET=t-2", out)
        self.assertIn("waiting: CPU 90% busy, the load gate waits at 70%", err)

    def test_set_ceiling_takes_1_to_3_and_is_kept(self):
        s = self.status()
        self.assertEqual((s["ceiling_factor"], s["ceiling"]), (2.0, 16))
        for good, want, cap in (("1.0", 1.0, 8), ("2.5", 2.5, 20), ("3", 3.0, 24)):
            r = self.cli("pool", "set-ceiling", good)
            self.assertEqual(r.returncode, 0, r.stderr)
            s = self.status()
            self.assertEqual((s["ceiling_factor"], s["ceiling"]), (want, cap))
            self.assertIn("ceiling set %g x pool (%d)" % (want, cap), self.log_text())
        for bad in ("0.9", "3.1", "x", "-1"):
            r = self.cli("pool", "set-ceiling", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("a factor from 1 to 3", r.stderr)
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertEqual(json.load(f)["ceiling_factor"], 3.0)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"ceiling_factor": 9, "lanes": {"X": {}}}, f)
        self.assertEqual(self.status()["lanes"], [])
        self.assertIn("ceiling_factor 9", self.log_text())

    def test_set_start_fraction_takes_half_to_whole_and_is_kept(self):
        self.assertEqual(self.status()["start_fraction"], 0.5)
        for good, want in (("1.0", 1.0), ("0.75", 0.75), ("0.5", 0.5)):
            r = self.cli("pool", "set-start-fraction", good)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.status()["start_fraction"], want)
            self.assertIn("start fraction set %g" % want, self.log_text())
        for bad in ("0.4", "1.1", "x", "0", "-1"):
            r = self.cli("pool", "set-start-fraction", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("a fraction from 0.5 to 1", r.stderr)
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertEqual(json.load(f)["start_fraction"], 0.5)
        self.assertIn("a job starts with 0.5 of its cores free", self.cli("status").stdout)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"start_fraction": 0.2, "lanes": {"X": {}}}, f)
        self.assertEqual(self.status()["lanes"], [])
        self.assertIn("start_fraction 0.2", self.log_text())

    def test_the_gate_on_still_admits_when_nothing_runs(self):
        self.cli("pool", "set-load", "10")
        h, r = self.enter("only", {"CPU_GUARD_FAKE_CPU": "90,9,1"})
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)

    def test_the_old_load_average_limit_is_retired_once_and_logged(self):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"pool": 8, "load_limit": 1000, "lanes": {"artemis": {"cores": 4}}}, f)
        s = self.status()
        self.assertEqual((s["load_limit_mode"], s["pool"], s["lanes"][0]["name"]), ("off", 8, "artemis"))
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertNotIn("load_limit", json.load(f))
        self.status()
        self.assertEqual(self.log_text().count("retired load_limit=1000"), 1)


class CpuMeter(PoolCase):
    def test_status_sends_the_measured_cpu(self):
        env = {"CPU_GUARD_FAKE_CPU": "52.04,23.4,24.56"}
        s = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual(s["cpu"], {"user": 52.0, "system": 23.4, "idle": 24.6, "window_s": 0.0})
        self.assertIn("CPU 52% user, 23% system, 25% idle", self.cli("status", env=env).stdout)
        r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_CPU": "lots"})
        self.assertEqual(r.returncode, 1)

    def test_the_real_reading_is_short_and_adds_up(self):
        with InProcess(self):
            t0 = time.time()
            c = cg.machine.cpu_reading()
            took = time.time() - t0
        self.assertLess(took, cg.machine.CPU_WINDOW_MAX + 0.5)
        self.assertGreaterEqual(c["window_s"], cg.machine.CPU_WINDOW - 0.05)
        for k in ("user", "system", "idle"):
            self.assertTrue(0 <= c[k] <= 100, c)
        self.assertAlmostEqual(c["user"] + c["system"] + c["idle"], 100, delta=0.5)

    def test_ticks_that_have_not_moved_yet_are_read_again_never_an_error(self):
        samples = iter([[10, 10, 10, 0], [10, 10, 10, 0], [10, 10, 10, 0], [16, 12, 12, 0]])
        saved = cg.machine.cpu_ticks
        cg.machine.cpu_ticks = lambda: next(samples)
        try:
            with InProcess(self):
                c = cg.machine.cpu_reading()
        finally:
            cg.machine.cpu_ticks = saved
        self.assertEqual((c["user"], c["system"], c["idle"]), (60.0, 20.0, 20.0))

    def test_ticks_that_never_move_are_an_error(self):
        saved = cg.machine.cpu_ticks
        cg.machine.cpu_ticks = lambda: [10, 10, 10, 0]
        try:
            with InProcess(self):
                with self.assertRaises(cg.errors.GuardError):
                    cg.machine.cpu_reading()
        finally:
            cg.machine.cpu_ticks = saved

    def test_one_load_reading_for_status_and_procs(self):
        for env in ({"CPU_GUARD_FAKE_LOAD": "50"}, {"CPU_GUARD_FAKE_LOAD": "50", "CPU_GUARD_FAKE_PS": self.write("ps.txt", "1 0 0.0 100 1:00 launchd\t/sbin/launchd")}):
            out = self.cli("procs" if "CPU_GUARD_FAKE_PS" in env else "status", "--json", env=env).stdout
            self.assertEqual(json.loads(out)["load"], [50.0, 50.0, 50.0], out)
        r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_LOAD": "lots"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not convert", r.stderr)


if __name__ == "__main__":
    unittest.main()
