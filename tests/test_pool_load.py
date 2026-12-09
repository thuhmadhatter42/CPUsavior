"""Calculated pool and the load gate (PLAN section 9): pool math with a fake sysctl, load gate order, no jump-ahead."""
import json
import os
import time
import unittest

from helpers import GuardCase, load_cli_module

cg = load_cli_module()


def fake_sysctl(logical, gb):
    return "hw.logicalcpu=%d,hw.memsize=%d" % (logical, int(gb * (1 << 30)))


class SysctlEnv(object):
    """Sets CPU_GUARD_FAKE_SYSCTL / HOME for in-process tests, restores after."""

    def __init__(self, test, sysctl=None):
        self.test, self.sysctl = test, sysctl
        self.saved = {}

    def __enter__(self):
        for k in ("CPU_GUARD_FAKE_SYSCTL", "CPU_GUARD_HOME", "CPU_GUARD_FAKE_LOAD"):
            self.saved[k] = os.environ.get(k)
        if self.sysctl is not None:
            os.environ["CPU_GUARD_FAKE_SYSCTL"] = self.sysctl
        os.environ["CPU_GUARD_HOME"] = self.test.home
        cg.reset_logs()
        return self

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cg.reset_logs()


def job(ticket, lane, seq):
    return {"ticket": ticket, "lane": lane, "seq": seq, "holder": os.getpid(), "waiter": os.getpid()}


def run(ticket, lane, cores):
    return {"ticket": ticket, "lane": lane, "cores": cores, "pids": [os.getpid()], "seq": 0}


class PoolMath(GuardCase):
    def pool(self, logical, gb, config=None):
        with SysctlEnv(self, fake_sysctl(logical, gb)):
            return cg.pool_size(config or {"pool": None, "lanes": {}})

    def test_min_of_logical_cpus_and_half_the_ram(self):
        self.assertEqual(self.pool(10, 32), 10)      # MBP: 10 threads, 32 GB -> 10
        self.assertEqual(self.pool(24, 64), 24)      # Sofia: 24 threads, 64 GB -> 24
        self.assertEqual(self.pool(12, 16), 8)       # RAM is the limit: 16 GB / 2
        self.assertEqual(self.pool(8, 5), 2)         # floor(5 / 2)
        self.assertEqual(self.pool(4, 1), 1)         # floor(0.5) = 0, never below 1
        self.assertEqual(self.pool(16, 33.9), 16)    # floor(33.9 / 2) = 16

    def test_unreadable_hardware_numbers_are_an_error_never_a_guess(self):
        # RAM unreadable used to mean pool = logical CPUs; logical CPUs unreadable, os.cpu_count() or 4
        for fake, missing in (("hw.logicalcpu=6", "hw.memsize"), ("hw.memsize=%d" % (64 << 30), "hw.logicalcpu")):
            with SysctlEnv(self, fake):
                with self.assertRaises(cg.GuardError) as ctx:
                    cg.default_pool()
                self.assertIn(missing, str(ctx.exception))
        r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_SYSCTL": "hw.logicalcpu=6"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("hw.memsize could not be read", r.stderr)

    def test_explicit_pool_wins_and_auto_clears_it(self):
        self.assertEqual(self.pool(10, 32, {"pool": 3, "lanes": {}}), 3)
        env = {"CPU_GUARD_FAKE_SYSCTL": fake_sysctl(12, 16)}
        self.assertEqual(self.cli("pool", "set", "3", env=env).returncode, 0)
        s = self.cli("status", "--json", env=env)
        d = json.loads(s.stdout)
        self.assertEqual((d["pool"], d["pool_mode"]), (3, "set"))
        self.assertEqual(d["pool_calculated"], 8)  # the calculated value is there while the pool is set by hand
        self.assertIn("(set)", self.cli("status", env=env).stdout)
        self.assertEqual(self.cli("pool", "auto", env=env).returncode, 0)
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((d["pool"], d["pool_mode"], d["pool_calculated"]), (8, "auto", 8))
        self.assertIn("(auto)", self.cli("status", env=env).stdout)
        self.cli("pool", "set", "5", env=env)
        self.assertEqual(self.cli("pool", "set", "auto", env=env).returncode, 0)  # set auto = the same thing
        self.assertEqual(json.loads(self.cli("status", "--json", env=env).stdout)["pool_mode"], "auto")
        self.assertEqual(self.cli("pool", "set", "default", env=env).returncode, 2)  # one spelling: auto (0.1.0's "default" is gone)


class LoadGate(GuardCase):
    def head(self, config, st, load1):
        h = cg.pick_head(config, st, cg.pool_size(config), load1)
        return h["ticket"] if h else None

    def cfg(self, **extra):
        c = {"pool": 8, "load_limit": 5, "lanes": {}}
        c.update(extra)
        return c

    def test_load_only_counts_while_a_job_is_running(self):
        c = self.cfg()
        q = [job("a", "A", 1)]
        idle = {"seq": 9, "running": [], "queue": list(q)}
        busy = {"seq": 9, "running": [run("r", "B", 2)], "queue": list(q)}
        # (a) load 50, nothing running: the head goes in (the line can never starve on outside load)
        self.assertEqual(self.head(c, idle, 50.0), "a")
        self.assertIsNone(cg.blocked_by(c, idle, job("a", "A", 1), 8, 50.0))
        # (b) load 50, one job running: the head waits, and says why
        self.assertIsNone(self.head(c, busy, 50.0))
        self.assertEqual(cg.blocked_by(c, busy, job("a", "A", 1), 8, 50.0), "load")
        # (c) that job leaves: the head goes in even at load 50
        busy["running"] = []
        self.assertEqual(self.head(c, busy, 50.0), "a")
        # (d) a job running but the load is under the limit: normal admission; at or over it waits
        busy["running"] = [run("r", "B", 2)]
        self.assertEqual(self.head(c, busy, 4.99), "a")
        self.assertIsNone(self.head(c, busy, 5.0))
        self.assertEqual(self.head(c, busy, None), "a")  # gate not applied

    def test_nobody_jumps_ahead_while_load_holds_the_head(self):
        c = self.cfg(lanes={"E": {"cores": 4}, "F": {"cores": 2}, "R": {"cores": 2}})
        st = {"seq": 9, "running": [run("r", "R", 2)], "queue": [job("e", "E", 1), job("f", "F", 2)]}
        self.assertIsNone(self.head(c, st, 9.0))   # F would fit, but E (the head) is held by load
        self.assertEqual(self.head(c, st, 1.0), "e")
        st["queue"] = [job("f", "F", 2)]
        self.assertEqual(self.head(c, st, 1.0), "f")
        self.assertIsNone(self.head(c, st, 6.0))

    def test_blocked_by_load_comes_last(self):
        c = self.cfg(lanes={"A": {"door": "closed"}})
        st = {"seq": 9, "running": [run("r", "B", 2)], "queue": []}
        pool = 8
        self.assertEqual(cg.blocked_by(c, st, job("x", "A", 1), pool, 9.0), "door closed")
        self.assertEqual(cg.blocked_by(c, st, job("x", "B", 1), pool, 9.0), "lane busy")
        c["lanes"]["C"] = {"cores": 8}
        self.assertEqual(cg.blocked_by(c, st, job("x", "C", 1), pool, 9.0), "cores")
        self.assertEqual(cg.blocked_by(c, st, job("x", "D", 1), pool, 9.0), "load")
        self.assertIsNone(cg.blocked_by(c, st, job("x", "D", 1), pool, 1.0))
        self.assertIsNone(cg.blocked_by(c, st, job("x", "D", 1), pool))
        # load alone puts nobody "ahead"
        self.assertEqual(cg.ahead_of(c, {"seq": 1, "running": [run("r", "B", 2)], "queue": []}, job("n", "D", 1), pool, 9.0), 0)

    def test_auto_limit_is_logical_cpus_plus_one(self):
        with SysctlEnv(self, "hw.logicalcpu=4,hw.memsize=%d" % (64 << 30)):
            c = {"pool": None, "lanes": {"A": {"cores": 1}}}
            self.assertEqual(cg.load_limit(c), 5)
            self.assertFalse(cg.load_limit_is_set(c))
            st = {"seq": 9, "running": [run("r", "B", 1)], "queue": [job("a", "A", 1)]}
            self.assertEqual(self.head(c, st, 4.9), "a")
            self.assertIsNone(self.head(c, st, 5.0))
            c["load_limit"] = 12.5
            self.assertEqual(cg.load_limit(c), 12.5)
            with self.assertRaises(ValueError):  # nonsense never reads as auto: the file is refused at load
                cg._check_config({"load_limit": 0.2})

    def test_one_load_reading_for_admission_status_and_procs(self):
        # status shows the very load the line is judged by (it read os.getloadavg a second time, so a fake never showed)
        for env in ({"CPU_GUARD_FAKE_LOAD": "50"}, {"CPU_GUARD_FAKE_LOAD": "50", "CPU_GUARD_FAKE_PS": self.write("ps.txt", "1 0 0.0 100 1:00 launchd\t/sbin/launchd")}):
            out = self.cli("procs" if "CPU_GUARD_FAKE_PS" in env else "status", "--json", env=env).stdout
            self.assertEqual(json.loads(out)["load"], [50.0, 50.0, 50.0], out)
        # a fake that is not a number is a broken setup: it fails loud, never a quiet switch to the real load
        r = self.cli("status", "--json", env={"CPU_GUARD_FAKE_LOAD": "lots"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not convert", r.stderr)

    def test_set_load_cli(self):
        env = {"CPU_GUARD_FAKE_SYSCTL": fake_sysctl(10, 32)}
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((d["load_limit"], d["load_limit_mode"], d["logical_cpus"]), (11, "auto", 10))
        self.assertEqual(self.cli("pool", "set-load", "3", env=env).returncode, 0)
        d = json.loads(self.cli("status", "--json", env=env).stdout)
        self.assertEqual((d["load_limit"], d["load_limit_mode"]), (3, "set"))
        self.assertEqual(self.cli("pool", "set-load", "7.5", env=env).returncode, 0)
        self.assertEqual(json.loads(self.cli("status", "--json", env=env).stdout)["load_limit"], 7.5)
        self.assertEqual(self.cli("pool", "set-load", "auto", env=env).returncode, 0)
        self.assertEqual(json.loads(self.cli("status", "--json", env=env).stdout)["load_limit_mode"], "auto")
        for bad in ("0", "x", "-3", "99999"):
            self.assertNotEqual(self.cli("pool", "set-load", bad, env=env).returncode, 0, bad)

    def start_waiter(self, env, lane="L"):
        h = self.holder()
        return h, self.popen_cli("enter", "--lane", lane, "--holder", str(h.pid), "--who", "abcd1234", "--label", "x", env=env)

    def test_idle_machine_at_load_50_still_admits(self):
        env = {"CPU_GUARD_FAKE_LOAD": "50", "CPU_GUARD_FAKE_SYSCTL": fake_sysctl(10, 32)}
        h = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h.pid), env=env, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("export CPU_GUARD_TICKET=", r.stdout)
        self.assertNotIn("Machine load", r.stderr)

    def test_waiter_holds_for_load_while_a_job_runs_then_goes_in(self):
        loadfile = os.path.join(self.work, "load")
        with open(loadfile, "w") as f:
            f.write("50")
        env = {"CPU_GUARD_FAKE_LOAD": "@" + loadfile, "CPU_GUARD_FAKE_SYSCTL": fake_sysctl(10, 32)}
        first = self.holder()
        r = self.cli("enter", "--lane", "first", "--holder", str(first.pid), env=env, timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)  # in at load 50: nothing was running
        h, p = self.start_waiter(env)

        def queued():
            d = json.loads(self.cli("status", "--json", env=env).stdout)
            return d["queue"] and d
        d = self.wait_until(queued)
        self.assertEqual(d["queue"][0]["blocked_by"], "load")
        time.sleep(0.8)
        self.assertIsNone(p.poll(), "must still be waiting while the load is high and a job runs")
        with open(loadfile, "w") as f:
            f.write("0.5")
        out, err = p.communicate(timeout=15)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("export CPU_GUARD_TICKET=", out)
        self.assertIn("Machine load 50.0 is over 11.0", err)

    def test_waiter_goes_in_when_the_running_job_leaves_even_at_load_50(self):
        env = {"CPU_GUARD_FAKE_LOAD": "50", "CPU_GUARD_FAKE_SYSCTL": fake_sysctl(10, 32)}
        first = self.holder()
        r = self.cli("enter", "--lane", "first", "--holder", str(first.pid), env=env, timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)
        h, p = self.start_waiter(env)
        d = self.wait_until(lambda: (lambda x: x["queue"] and x)(json.loads(self.cli("status", "--json", env=env).stdout)))
        self.assertEqual(d["queue"][0]["blocked_by"], "load")
        time.sleep(0.6)
        self.assertIsNone(p.poll())
        self.assertEqual(self.cli("leave", "--ticket", "t-1", env=env).returncode, 0)
        out, err = p.communicate(timeout=15)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("export CPU_GUARD_TICKET=", out)
