"""Admission rule (PLAN section 1): priority, FIFO, one lane one job, no jump-ahead, dead-holder cleanup, cap at pool."""
import os
import subprocess
import unittest

from helpers import GuardCase, load_cli_module

cg = load_cli_module()


def cfg(pool=8, **lanes):
    return {"pool": pool, "lanes": dict((k, dict(v)) for k, v in lanes.items())}


def job(ticket, lane, seq, **extra):
    d = {"ticket": ticket, "lane": lane, "seq": seq, "holder": os.getpid(), "waiter": os.getpid()}
    d.update(extra)
    return d


def run(ticket, lane, cores, pids=None):
    return {"ticket": ticket, "lane": lane, "cores": cores, "pids": pids or [os.getpid()], "seq": 0}


def state(running=(), queue=()):
    return {"seq": 99, "running": list(running), "queue": list(queue)}


class Admission(unittest.TestCase):
    def head(self, config, st):
        h = cg.pick_head(config, st, cg.pool_size(config))
        return h["ticket"] if h else None

    def test_priority_beats_arrival(self):
        c = cfg(A={"priority": "low"}, B={"priority": "normal"}, C={"priority": "high"})
        st = state(queue=[job("a", "A", 1), job("b", "B", 2), job("c", "C", 3)])
        self.assertEqual(self.head(c, st), "c")
        self.assertEqual([e["ticket"] for e in cg.service_order(c, st["queue"])], ["c", "b", "a"])

    def test_fifo_within_a_priority(self):
        c = cfg(A={}, B={}, C={})
        st = state(queue=[job("late", "A", 5), job("early", "B", 2), job("mid", "C", 3)])
        self.assertEqual([e["ticket"] for e in cg.service_order(c, st["queue"])], ["early", "mid", "late"])
        self.assertEqual(self.head(c, st), "early")

    def test_one_job_per_lane(self):
        c = cfg(A={}, B={})
        st = state(running=[run("r", "A", 4)], queue=[job("a2", "A", 1), job("b1", "B", 2)])
        self.assertEqual(self.head(c, st), "b1")  # a2 skipped (lane A busy), b1 fits
        st = state(running=[run("r", "A", 4)], queue=[job("a2", "A", 1)])
        self.assertIsNone(self.head(c, st))

    def test_no_jump_ahead(self):
        c = cfg(pool=8, E={"cores": 6}, F={"cores": 2}, R={"cores": 4})
        st = state(running=[run("r", "R", 4)], queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertIsNone(self.head(c, st))  # E needs 6, 4 free; F fits but must wait behind E
        st = state(queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertEqual(self.head(c, st), "e")

    def test_busy_lane_is_skipped_not_head(self):
        # the blocked lane's job does not hold the line: the next lane's job may go if it fits
        c = cfg(pool=8, A={"cores": 4}, B={"cores": 4})
        st = state(running=[run("r", "A", 4)], queue=[job("a2", "A", 1), job("b", "B", 2)])
        self.assertEqual(self.head(c, st), "b")

    def test_lane_cores_capped_at_pool(self):
        c = cfg(pool=8, big={"cores": 12})
        self.assertEqual(cg.lane_need(c, "big", 8), 8)
        st = state(queue=[job("b", "big", 1)])
        self.assertEqual(self.head(c, st), "b")  # needs 8 of 8, goes
        c2 = cfg(pool=8, big={"cores": 12}, small={"cores": 1})
        st = state(running=[run("r", "small", 1)], queue=[job("b", "big", 1)])
        self.assertIsNone(self.head(c2, st))  # 7 free < 8

    def test_door_closed_waits_others_pass(self):
        c = cfg(A={"door": "closed"}, B={})
        st = state(queue=[job("a", "A", 1), job("b", "B", 2)])
        self.assertEqual(self.head(c, st), "b")
        st = state(queue=[job("a", "A", 1)])
        self.assertIsNone(self.head(c, st))
        self.assertEqual(cg.blocked_by(c, st, st["queue"][0], 8), "door closed")

    def test_config_change_applies_to_next_admission_only(self):
        c = cfg(A={"cores": 4})
        st = state(running=[run("r", "A", 4)])
        c["lanes"]["A"]["cores"] = 2
        self.assertEqual(st["running"][0]["cores"], 4)  # the running one is untouched
        self.assertEqual(cg.lane_need(c, "A", 8), 2)  # the next one gets the new number

    def test_blocked_by_and_ahead(self):
        c = cfg(pool=8, A={"cores": 4}, B={"cores": 6})
        st = state(running=[run("r", "A", 4)], queue=[job("a2", "A", 1), job("b", "B", 2)])
        self.assertEqual(cg.blocked_by(c, st, st["queue"][0], 8), "lane busy")
        self.assertEqual(cg.blocked_by(c, st, st["queue"][1], 8), "cores")
        self.assertEqual(cg.ahead_of(c, st, st["queue"][0], 8), 1)  # the running one
        self.assertEqual(cg.ahead_of(c, st, st["queue"][1], 8), 2)  # a2 ahead + blocked by running
        new = {"ticket": "~n", "seq": 10 ** 9, "lane": "A"}
        self.assertEqual(cg.ahead_of(c, state(queue=[]), new, 8), 0)

    def test_wait_reasons_never_call_an_admittable_job_cores(self):
        # alone and free: it goes in at the next poll, so the line says ready (it used to say "cores")
        c = cfg(pool=8, A={"cores": 4})
        self.assertEqual(cg.wait_reasons(c, state(queue=[job("a", "A", 1)]), 8), {"a": "ready"})
        # a head that does not fit holds the line: the one behind it, which would fit, shows the head's reason
        c = cfg(pool=8, H={"cores": 4}, E={"cores": 6}, F={"cores": 2})
        st = state(running=[run("h", "H", 4)], queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertEqual(cg.wait_reasons(c, st, 8), {"e": "cores", "f": "cores"})
        # a head held by the load: the line behind it waits on load, not cores
        c2 = cfg(pool=8, A={"cores": 1}, B={"cores": 1}, H={"cores": 1})
        st = state(running=[run("h", "H", 1)], queue=[job("a", "A", 1), job("b", "B", 2)])
        self.assertEqual(cg.wait_reasons(c2, st, 8, load1=50.0), {"a": "load", "b": "load"})
        # lane busy / door closed ahead never hold the others; the first free job is the head, and it is ready
        c3 = cfg(pool=8, A={"cores": 1}, B={"cores": 1, "door": "closed"}, C={"cores": 1})
        st = state(running=[run("r", "A", 1)], queue=[job("a2", "A", 1), job("b", "B", 2), job("c", "C", 3)])
        self.assertEqual(cg.wait_reasons(c3, st, 8), {"a2": "lane busy", "b": "door closed", "c": "ready"})
        # every reason it gives is a value the schema allows
        import json
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "status-schema.json")) as f:
            allowed = json.load(f)["properties"]["queue"]["items"]["properties"]["blocked_by"]["enum"]
        for why in ("lane busy", "door closed", "cores", "load", "ready"):
            self.assertIn(why, allowed)

    def test_default_pool_is_calculated_from_this_mac(self):
        # live values: min(logical CPUs, floor(RAM GB / 2)), computed from sysctl here in the test
        logical = int(subprocess.run(["sysctl", "-n", "hw.logicalcpu"], capture_output=True, text=True).stdout)
        mem = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
        want = max(1, min(logical, (mem >> 30) // 2))
        self.assertEqual(cg.default_pool(), want)
        self.assertEqual(cg.pool_size({"pool": None, "lanes": {}}), want)
        self.assertEqual(cg.pool_size({"pool": 3, "lanes": {}}), 3)

    def test_lane_defaults(self):
        d = cg.lane_cfg({"lanes": {}}, "x")
        self.assertEqual(d, {"cores": 4, "priority": "normal", "door": "open"})


class Cleanup(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        os.environ["CPU_GUARD_HOME"] = self.home
        cg.reset_logs()

    def tearDown(self):
        cg.reset_logs()
        os.environ.pop("CPU_GUARD_HOME", None)
        GuardCase.tearDown(self)

    def dead_pid(self):
        p = subprocess.Popen(["true"])
        p.wait()
        return p.pid

    def test_dead_holder_and_dead_waiter_are_cleared_and_logged(self):
        dead = self.dead_pid()
        live = os.getpid()
        st = state(running=[run("r-dead", "A", 4, [dead]), run("r-live", "B", 4, [dead, live])],
                   queue=[job("q-dead-holder", "C", 1, holder=dead), job("q-dead-waiter", "D", 2, waiter=dead), job("q-live", "E", 3)])
        changed = cg.reap(st)
        self.assertTrue(changed)
        self.assertEqual([r["ticket"] for r in st["running"]], ["r-live"])  # any live pid keeps the slot
        self.assertEqual([q["ticket"] for q in st["queue"]], ["q-live"])
        log = self.log_text()
        for t in ("r-dead", "q-dead-holder", "q-dead-waiter"):
            self.assertIn(t, log)
        self.assertEqual(log.count("cleanup"), 3)

    def test_quiet_reap_logs_nothing(self):
        st = state(running=[run("r-dead", "A", 4, [self.dead_pid()])])
        cg.reap(st, quiet=True)
        self.assertEqual(st["running"], [])
        self.assertEqual(self.log_text(), "")

    def test_dead_holder_frees_the_slot_for_the_next_job(self):
        h1 = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h1.pid))
        self.assertIn("export CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        self.assertEqual(self.status()["lanes"][0]["running"], 1)
        h1.kill()
        h1.wait()  # the holder dies without leaving (no trap ran)
        h2 = self.holder()
        r2 = self.cli("enter", "--lane", "L", "--holder", str(h2.pid))  # lane L would be busy if t-1 were alive
        self.assertIn("export CPU_GUARD_TICKET=t-2", r2.stdout, r2.stderr)
        self.assertIn("cleanup running t-1", self.log_text())
        self.cli("leave", "--ticket", "t-2")

    def test_a_dead_holder_cannot_get_in(self):
        r = self.cli("enter", "--lane", "L", "--holder", str(self.dead_pid()))
        self.assertEqual((r.returncode, r.stdout), (0, ""))  # fails open: prints nothing
        self.assertEqual(self.status()["running"], [])


if __name__ == "__main__":
    unittest.main()
