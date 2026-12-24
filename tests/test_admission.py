import os
import subprocess
import unittest
from unittest import mock

import helpers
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
        h = helpers.pick_head(cg, config, st, cg.knobs.pool_size(config))
        return h["ticket"] if h else None

    def test_priority_beats_arrival(self):
        c = cfg(A={"priority": "low"}, B={"priority": "normal"}, C={"priority": "high"})
        st = state(queue=[job("a", "A", 1), job("b", "B", 2), job("c", "C", 3)])
        self.assertEqual(self.head(c, st), "c")
        self.assertEqual([e["ticket"] for e in cg.admission.service_order(c, st["queue"])], ["c", "b", "a"])

    def test_fifo_within_a_priority(self):
        c = cfg(A={}, B={}, C={})
        st = state(queue=[job("late", "A", 5), job("early", "B", 2), job("mid", "C", 3)])
        self.assertEqual([e["ticket"] for e in cg.admission.service_order(c, st["queue"])], ["early", "mid", "late"])
        self.assertEqual(self.head(c, st), "early")

    def test_two_jobs_from_one_lane_run_together_when_cpu_is_free(self):
        c = cfg(A={}, B={})
        st = state(running=[run("r", "A", 4)], queue=[job("a2", "A", 1), job("b1", "B", 2)])
        self.assertEqual(helpers.pick_head(cg, c, st, 8, free=6.0)["ticket"], "a2")
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=1.9))
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=1.9), "cores")

    def test_no_jump_ahead(self):
        c = cfg(pool=8, E={"cores": 6}, F={"cores": 2}, R={"cores": 4})
        st = state(running=[run("r", "R", 4)], queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=2.9))
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][1], 8, free=2.9), None)
        self.assertEqual(cg.admission.wait_reasons(c, st, 8, free=2.9)["f"]["reason"], "behind E (e, #1)")
        st = state(queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertEqual(self.head(c, st), "e")

    def test_nothing_running_the_head_goes_in_on_a_busy_mac(self):
        c = cfg(pool=8, A={"cores": 8})
        st = state(queue=[job("a", "A", 1)])
        self.assertEqual(helpers.pick_head(cg, c, st, 8, busy=99.0, free=-2.0)["ticket"], "a")

    def test_the_ceiling_holds_the_head_whatever_the_cpu(self):
        c = cfg(pool=8, A={"cores": 4})
        self.assertEqual(cg.admission.ceiling(c, 8), 16)
        self.assertEqual(cg.knobs.CEILING_FACTOR_DEFAULT, 2.0)
        self.assertEqual(cg.admission.ceiling(dict(c, ceiling_factor=1.25), 8), 10)
        st = state(running=[run("r%d" % i, "A", 4) for i in range(3)], queue=[job("a", "A", 1), job("b", "A", 2, asked=2)])
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=8.0), None)
        st = state(running=[run("r%d" % i, "A", 4) for i in range(3)] + [run("r3", "A", 2)], queue=[job("a", "A", 1), job("b", "A", 2, asked=2)])
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=8.0), "ceiling")
        w = cg.admission.wait_reasons(c, st, 8, free=8.0)
        self.assertEqual((w["a"]["blocked_by"], w["a"]["reason"]), ("cores", "ceiling reached, needs 4 cores"))
        self.assertIsNone(cg.admission.blocked_by(c, st, st["queue"][1], 8, free=8.0))
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=8.0))

    def test_a_job_asks_for_its_own_cores(self):
        c = cfg(pool=8, A={"cores": 4})
        self.assertEqual(cg.admission.need(c, job("a", "A", 1), 8), 4)
        self.assertEqual(cg.admission.need(c, job("a", "A", 1, asked=2), 8), 2)
        self.assertEqual(cg.admission.need(c, job("a", "A", 1, asked=12), 8), 8)
        st = state(running=[run("r", "B", 1)], queue=[job("a", "A", 1, asked=2)])
        self.assertEqual(helpers.pick_head(cg, c, st, 8, free=1.0)["ticket"], "a")
        self.assertEqual(cg.admission.wait_reasons(c, st, 8, free=0.9)["a"], {"blocked_by": "cores", "reason": "0.9 free, needs 1 to start (2 cores)", "behind": None, "needs": 2, "why": "cores", "outside": None})

    def test_lane_cores_capped_at_pool(self):
        c = cfg(pool=8, big={"cores": 12})
        self.assertEqual(cg.lanes.lane_need(c, "big", 8), 8)
        st = state(queue=[job("b", "big", 1)])
        self.assertEqual(self.head(c, st), "b")
        c2 = cfg(pool=8, big={"cores": 12}, small={"cores": 1})
        st = state(running=[run("r", "small", 1)], queue=[job("b", "big", 1)])
        self.assertIsNone(helpers.pick_head(cg, c2, st, 8, free=3.9))

    def test_door_closed_waits_others_pass(self):
        c = cfg(A={"door": "closed"}, B={})
        st = state(queue=[job("a", "A", 1), job("b", "B", 2)])
        self.assertEqual(self.head(c, st), "b")
        st = state(queue=[job("a", "A", 1)])
        self.assertIsNone(self.head(c, st))
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8), "door closed")

    def test_config_change_applies_to_next_admission_only(self):
        c = cfg(A={"cores": 4})
        st = state(running=[run("r", "A", 4)])
        c["lanes"]["A"]["cores"] = 2
        self.assertEqual(st["running"][0]["cores"], 4)
        self.assertEqual(cg.lanes.lane_need(c, "A", 8), 2)

    def test_place_in_line_and_its_message(self):
        c = cfg(pool=8, A={"cores": 4}, B={"cores": 6}, Z={"door": "closed"})
        st = state(running=[run("r", "A", 4)], queue=[job("t-1096", "thekitchen", 1), job("z", "Z", 2), job("t-1097", "thekitchen", 3)])
        new = {"ticket": "~n", "seq": 10 ** 9, "lane": "A"}
        p = cg.admission.line_place(c, st, new, 8, free=1.6)
        self.assertEqual((p["position"], [e["ticket"] for e in p["ahead"]], p["needs"]), (3, ["t-1096", "t-1097"], 4))
        self.assertEqual(cg.say.place_text(p, "you're"),
                         "CPU Savior: you're #3 in line for 4 cores (2 jobs ahead: t-1096 thekitchen, t-1097 thekitchen); 1.6 free now")
        p = cg.admission.line_place(c, state(queue=[]), new, 8, free=None)
        self.assertEqual(cg.say.place_text(p, "you'll be"), "CPU Savior: you'll be #1 in line for 4 cores (nobody ahead)")
        many = state(running=[run("r", "A", 4)], queue=[job("q%d" % i, "B", i) for i in range(1, 8)])
        p = cg.admission.line_place(c, many, new, 8, free=0.0)
        self.assertIn("(7 jobs ahead: q1 B, q2 B, q3 B, q4 B, q5 B, +2 more); 0.0 free now", cg.say.place_text(p, "you're"))
        mem = state(running=[run("r", "A", 4)], queue=[])
        p = cg.admission.line_place(dict(c, memory_gate="warn"), mem, new, 8, level=2, free=6.0)
        self.assertTrue(cg.say.place_text(p, "you're").endswith("; 6.0 free now; waiting: memory pressure warn"))

    def test_the_message_names_ram_and_the_ceiling_for_the_head_and_those_behind(self):
        c = cfg(pool=8, A={"cores": 1}, B={"cores": 1})
        st = state(running=[run("r", "A", 1)], queue=[job("t-1", "A", 1)])
        low = cg.admission.Mem(1.5, {}, 24.0)
        new = {"ticket": "~n", "seq": 10 ** 9, "lane": "B"}
        p = cg.admission.line_place(c, st, st["queue"][0], 8, free=7.0, mem=low)
        self.assertEqual(cg.say.place_text(p, "you're"),
                         "CPU Savior: you're #1 in line for 1 core (nobody ahead); 7.0 free now; waiting: RAM: 1.5 GB free for jobs, needs 2 GB")
        p = cg.admission.line_place(c, st, new, 8, free=7.0, mem=low)
        self.assertTrue(cg.say.place_text(p, "you're").endswith("7.0 free now; the line waits on t-1: RAM: 1.5 GB free for jobs, needs 2 GB"))
        full = state(running=[run("r", "A", 16)], queue=[])
        p = cg.admission.line_place(c, full, new, 8, free=7.0)
        self.assertTrue(cg.say.place_text(p, "you're").endswith("7.0 free now; waiting: ceiling reached, needs 1 core"))

    def test_cores_taken_by_work_outside_the_line_are_said(self):
        c = cfg(pool=8, A={"cores": 4})
        st = state(running=[run("r", "A", 4)], queue=[job("a", "A", 1)])
        w = cg.admission.wait_reasons(c, st, 8, free=0.5, outside=6.0)["a"]
        self.assertEqual(w["reason"], "0.5 free, needs 2 to start (4 cores); 6.0 cores busy outside the line")
        p = cg.admission.line_place(c, st, st["queue"][0], 8, free=0.5, outside=6.0)
        self.assertTrue(cg.say.place_text(p, "you're").endswith("0.5 free now; 6.0 cores busy outside the line"))
        self.assertEqual(cg.admission.wait_reasons(c, st, 8, free=0.5, outside=0.4)["a"]["reason"], "0.5 free, needs 2 to start (4 cores)")

    def test_the_biggest_users_outside_the_line_are_named(self):
        c = cfg(pool=8, A={"cores": 4})
        st = state(running=[run("r", "A", 4)], queue=[job("a", "A", 1)])
        pid = st["running"][0]["pids"][0]

        def row(p, ppid, cpu, name):
            return {"state": "R", "pid": p, "ppid": ppid, "cpu": cpu, "name": name}

        rows = [row(pid, 1, 100.0, "make"), row(900001, pid, 400.0, "clang"), row(900002, 1, 210.0, "WindowServer"),
                row(900003, 1, 100.0, "Xcode"), row(900004, 1, 80.0, "Xcode"), row(900005, 1, 120.0, "python3"),
                row(900006, 1, 50.0, "mds"), row(os.getpid(), 1, 900.0, "guard"), row(900007, os.getpid(), 900.0, "ps")]
        users = cg.admission.outside_users(st, rows, 6.0)
        self.assertEqual(users, [{"name": "WindowServer", "cores": 2.1}, {"name": "Xcode", "cores": 1.8}, {"name": "python3", "cores": 1.2}])
        self.assertEqual(cg.admission.outside_users(st, None, 6.0), [])
        said = "6.0 cores busy outside the line: WindowServer 2.1, Xcode 1.8, python3 1.2"
        w = cg.admission.wait_reasons(c, st, 8, free=0.5, outside=6.0, users=users)["a"]
        self.assertEqual(w["reason"], "0.5 free, needs 2 to start (4 cores); " + said)
        p = cg.admission.line_place(c, st, st["queue"][0], 8, free=0.5, outside=6.0, users=users)
        self.assertTrue(cg.say.place_text(p, "you're").endswith(said))
        first = cg.say.line_news(None, p, None, 0.0)
        other = cg.admission.line_place(c, st, st["queue"][0], 8, free=0.5, outside=6.0, users=users[1:])
        self.assertIsNone(cg.say.line_news(first, other, None, 60.0))

    def test_names_never_add_up_to_more_than_the_figure_and_the_rest_is_said(self):
        st = state(queue=[dict(job("a", "A", 1), waiter=900010)])
        rows = [{"state": "R", "pid": p, "ppid": 1, "cpu": c, "name": n} for p, c, n in
                ((900011, 210.0, "WindowServer"), (900012, 180.0, "Xcode"), (900010, 500.0, "Python"))]
        self.assertEqual(cg.admission.outside_users(st, rows, 9.0), [{"name": "WindowServer", "cores": 2.1}, {"name": "Xcode", "cores": 1.8}])
        fitted = cg.admission.outside_users(st, rows, 2.0)
        self.assertEqual(fitted, [{"name": "WindowServer", "cores": 1.0}, {"name": "Xcode", "cores": 0.9}])
        self.assertEqual(cg.say.outside_text(2.0, fitted), "2.0 cores busy outside the line: WindowServer 1.0, Xcode 0.9")
        users = [{"name": "Xcode", "cores": 1.0}, {"name": "WindowServer", "cores": 0.6}]
        self.assertEqual(cg.say.outside_text(8.8, users),
                         "8.8 cores busy outside the line: Xcode 1.0, WindowServer 0.6; the rest is short-lived or system")
        self.assertEqual(cg.say.outside_text(8.8), "8.8 cores busy outside the line")

    def test_a_name_is_the_kernels_not_what_the_process_calls_itself(self):
        import subprocess
        p = subprocess.Popen(["worker --token=abc123 ClientName", "30"], executable="/bin/sleep")
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("CPU_GUARD_FAKE_TABLE", None)
            name = next(r["name"] for r in cg.proctable.read_table() if r["pid"] == p.pid)
        self.assertEqual(name, "sleep")

    def test_only_the_program_name_is_taken_for_a_versioned_binary(self):
        row = {"pid": 5, "name": "2.1.3"}
        with mock.patch.object(cg.proctable, "exe_path", return_value="/u/.local/share/claude/versions/2.1.3"):
            self.assertEqual(cg.proctable.program_name(row), "claude")
        with mock.patch.object(cg.proctable, "exe_path", return_value="/u/private client/2.1.3"):
            self.assertEqual(cg.proctable.program_name(row), "2.1.3")
        self.assertEqual(cg.proctable.parse_table("Ss      12     1   3.5 Google Chrome Helper\njunk\n"),
                         [{"state": "Ss", "pid": 12, "ppid": 1, "cpu": 3.5, "name": "Google Chrome Helper"}])

    def test_a_line_break_in_a_program_name_makes_no_second_process(self):
        for name in ("zz\nR 1 1 9 X", "zz\nR 1 1 9.0 abcd", "a\x0bU 1 1 9 X", "\nU  1  1  9  X"):
            rows = cg.proctable.parse_table("R      725     1   7.9 %s\nR     1050     1   0.0 next\n" % name)
            self.assertEqual([r["pid"] for r in rows], [725, 1050][name.startswith("\n"):], repr(name))

    def test_the_line_prints_a_new_place_at_once_and_a_new_reason_every_30_s_at_most(self):
        def place(why, outside=None, position=2):
            return {"position": position, "ahead": [], "holds": {"why": why, "outside": outside}}
        shown, printed = None, []
        looks = [(0, place("cores")), (2, place("ram")), (4, place("cores")), (6, place("cores", 7.0)), (30, place("ram")), (32, place("cores")),
                 (40, place("cores", 6.0, 1)), (72, place("cores", 6.4, 1)), (74, place("cores", 7.0, 1)), (76, place("cores", 6.0, 1))]
        for at, p in looks:
            news = cg.say.line_news(shown, p, None, float(at))
            if news:
                printed.append(at)
            shown = news or shown
        self.assertEqual(printed, [0, 30, 40, 74])

    def test_outside_is_what_the_mac_does_beyond_the_running_jobs(self):
        with mock.patch.object(cg.machine, "logical_cpus", lambda: 10):
            jobs = state(running=[dict(run("r", "A", 4), cores_now=1.0), run("s", "A", 2)])
            self.assertAlmostEqual(cg.admission.outside_cores(jobs, 10.0), 6.0)
            self.assertEqual(cg.admission.outside_cores(jobs, 100.0), 0.0)

    def test_wait_reasons_never_call_an_admittable_job_cores(self):
        def codes(*a, **k):
            return dict((t, w["blocked_by"]) for t, w in cg.admission.wait_reasons(*a, **k).items())
        c = cfg(pool=8, A={"cores": 4})
        self.assertEqual(codes(c, state(queue=[job("a", "A", 1)]), 8), {"a": "ready"})
        c = cfg(pool=8, H={"cores": 4}, E={"cores": 6}, F={"cores": 2})
        st = state(running=[run("h", "H", 4)], queue=[job("e", "E", 1), job("f", "F", 2)])
        self.assertEqual(codes(c, st, 8, free=2.9), {"e": "cores", "f": "cores"})
        c2 = dict(cfg(pool=8, A={"cores": 1}, B={"cores": 1}, H={"cores": 1}), load_gate=40)
        st = state(running=[run("h", "H", 1)], queue=[job("a", "A", 1), job("b", "B", 2)])
        self.assertEqual(codes(c2, st, 8, busy=50.0), {"a": "load", "b": "load"})
        self.assertEqual(codes(dict(c2, load_gate=None), st, 8, busy=50.0), {"a": "ready", "b": "ready"})
        c3 = cfg(pool=8, A={"cores": 1}, B={"cores": 1, "door": "closed"}, C={"cores": 1})
        st = state(running=[run("r", "A", 1)], queue=[job("a2", "A", 1), job("b", "B", 2), job("c", "C", 3)])
        w = cg.admission.wait_reasons(c3, st, 8, free=5.0)
        self.assertEqual(dict((t, (x["blocked_by"], x["reason"])) for t, x in w.items()),
                         {"a2": ("ready", "ready"), "b": ("door closed", "door closed"), "c": ("ready", "behind A (a2, #1)")})
        import json
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "status-schema.json")) as f:
            allowed = json.load(f)["properties"]["queue"]["items"]["properties"]["blocked_by"]["enum"]
        for why in ("door closed", "cores", "load", "memory", "ready"):
            self.assertIn(why, allowed)


class RealUse(unittest.TestCase):
    def setUp(self):
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"

    def tearDown(self):
        os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)

    def running(self, ticket, cores, age, now):
        return dict(run(ticket, "A", cores), since_ts=now - age)

    def test_a_near_idle_running_job_does_not_block_a_new_one(self):
        now = 1000.0
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        st = state(running=[self.running("r", 4, 600, now)], queue=[job("a", "A", 1)])
        free = cg.admission.free_cores(c, st, 92.0, now)
        self.assertAlmostEqual(free, 7.2)
        self.assertEqual(helpers.pick_head(cg, c, st, 8, free=free)["ticket"], "a")

    def test_a_job_admitted_5_s_ago_counts_its_full_size(self):
        now = 1000.0
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        st = state(running=[self.running("r", 4, 5, now)], queue=[job("a", "A", 1)])
        self.assertAlmostEqual(cg.admission.free_cores(c, st, 100.0, now), 4.0)
        st = state(running=[self.running("r", 4, 5, now), self.running("r2", 3, 5, now)], queue=[job("a", "A", 1)])
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=cg.admission.free_cores(c, st, 100.0, now)))
        old = state(running=[self.running("r", 4, cg.admission.RAMP_S + 1, now)])
        self.assertAlmostEqual(cg.admission.free_cores(c, old, 100.0, now), 8.0)

    def test_the_reserve_for_j_is_never_handed_out(self):
        now = 1000.0
        for reserve in (0, 2, 3):
            c = dict(cfg(pool=8, A={"cores": 8}), reserve=reserve, start_fraction=1.0)
            st = state(running=[self.running("r", 1, 600, now)], queue=[job("a", "A", 1, asked=10 - reserve)])
            free = cg.admission.free_cores(c, st, 100.0, now)
            self.assertAlmostEqual(free, 10 - reserve)
            self.assertIsNone(helpers.pick_head(cg, c, st, 12, free=free - 0.1))
            self.assertEqual(helpers.pick_head(cg, c, st, 12, free=free)["ticket"], "a")

    def test_the_idle_reading_is_smoothed_across_calls(self):
        st = state()
        self.assertEqual(cg.admission.smooth_idle(st, {"idle": 30.0}, 100.0), 30.0)
        st["cpu_idle"] = {"idle": 30.0, "at": 100.0}
        self.assertEqual(cg.admission.smooth_idle(st, {"idle": 90.0}, 100.0), 30.0)
        one = cg.admission.smooth_idle(st, {"idle": 90.0}, 102.0)
        self.assertTrue(30.0 < one < 60.0, one)
        self.assertAlmostEqual(cg.admission.smooth_idle(st, {"idle": 90.0}, 100.0 + 10 * cg.admission.IDLE_TAU_S), 90.0, places=2)
        idle, at = 30.0, 100.0
        for i in range(1, 6):
            st["cpu_idle"] = {"idle": idle, "at": at}
            idle, at = cg.admission.smooth_idle(st, {"idle": 8.0 if i % 2 else 32.0}, at + 2.0), at + 2.0
        self.assertTrue(12.0 < idle < 28.0, idle)

    def test_a_job_starts_when_half_its_cores_are_free(self):
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        self.assertEqual(cg.knobs.start_fraction(c), cg.knobs.START_FRACTION_DEFAULT)
        self.assertEqual(cg.knobs.START_FRACTION_DEFAULT, 0.5)
        st = state(running=[self.running("r", 4, 600, 1000.0)], queue=[job("a", "A", 1)])
        self.assertEqual(helpers.pick_head(cg, c, st, 8, free=2.0)["ticket"], "a")
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=1.9))
        full = dict(c, start_fraction=1.0)
        self.assertIsNone(helpers.pick_head(cg, full, st, 8, free=3.9))
        self.assertEqual(helpers.pick_head(cg, full, st, 8, free=4.0)["ticket"], "a")
        self.assertEqual(cg.admission.wait_reasons(full, st, 8, free=3.0)["a"]["reason"], "3.0 free, needs 4 to start (4 cores)")

    def test_the_17_41_line_lets_the_head_in(self):
        now = 1000.0
        c = dict(cfg(pool=8, Artemis={"cores": 4}, thekitchen={"cores": 4}), reserve=2)
        st = state(running=[self.running("t-1094", 4, 1200, now), self.running("t-1095", 4, 900, now)],
                   queue=[job("t-1096", "thekitchen", 1), job("t-1097", "Artemis", 2)])
        free = cg.admission.free_cores(c, st, 58.0, now)
        self.assertAlmostEqual(free, 3.8)
        self.assertEqual(helpers.pick_head(cg, c, st, 8, free=free)["ticket"], "t-1096")
        self.assertIsNone(helpers.pick_head(cg, dict(c, start_fraction=1.0), st, 8, free=free))

    def test_four_4_core_jobs_running_meet_the_ceiling(self):
        now = 1000.0
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        st = state(running=[self.running("r%d" % i, 4, 600, now) for i in range(4)], queue=[job("a", "A", 1)])
        free = cg.admission.free_cores(c, st, 90.0, now)
        self.assertAlmostEqual(free, 7.0)
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=free), "ceiling")
        self.assertEqual(cg.admission.wait_reasons(c, st, 8, free=free)["a"]["reason"], "ceiling reached, needs 4 cores")
        self.assertEqual(helpers.pick_head(cg, dict(c, ceiling_factor=2.5), st, 8, free=free)["ticket"], "a")

    def settled(self, ticket, cores, peak, now=1000.0, age=600, **extra):
        return dict(self.running(ticket, cores, age, now), cores_now=peak, cores_peak=peak, cpu_at=now, **extra)

    def test_settled_jobs_that_use_little_do_not_fill_the_ceiling(self):
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        st = state(running=[self.settled("r1", 6, 0.4), self.settled("r2", 6, 0.4), self.settled("r3", 4, 0.4)], queue=[job("a", "A", 1)])
        self.assertEqual(sum(r["cores"] for r in st["running"]), 16)
        self.assertEqual(cg.admission.booked(st), 3.0)
        self.assertIsNone(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=2.0))
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, free=1.9), "cores")

    def test_a_job_counts_in_full_while_new_unread_or_busy(self):
        counted = cg.admission.counted_cores
        self.assertEqual(counted(self.settled("r", 6, 0.4, age=119)), 6)
        self.assertEqual(counted(self.settled("r", 6, 0.4, age=120)), 1.0)
        self.assertEqual(counted(dict(self.settled("r", 6, 0.4), cores_now=None)), 6)
        self.assertEqual(counted(self.running("r", 6, 600, 1000.0)), 6)
        self.assertEqual(counted(self.settled("r", 6, 2.0)), 3.0)
        self.assertEqual(counted(self.settled("r", 6, 5.0)), 6)
        self.assertEqual(counted(dict(self.settled("r", 6, 0.4), cores_now=3.0)), 4.5)
        self.assertEqual(counted(dict(self.settled("r", 0, 0.4), remote={"peer": "p"})), 0)

    def test_a_clock_stepped_back_never_stalls_the_line(self):
        now = 1000.0
        c = dict(cfg(pool=8, A={"cores": 4}), reserve=2)
        future = state(running=[self.running("r", 4, -3600, now)], queue=[job("a", "A", 1)])
        self.assertEqual(cg.admission.ramping(future, now), [])
        self.assertAlmostEqual(cg.admission.free_cores(c, future, 100.0, now), 8.0)
        st = state()
        st["last_admit_ts"] = now + 3600
        self.assertFalse(cg.admission.paced(st, now, 2.0))
        st["cpu_idle"] = {"idle": 5.0, "at": now + 3600}
        self.assertEqual(cg.admission.smooth_idle(st, {"idle": 80.0}, now), 80.0)

    def test_one_admission_per_tick(self):
        st = state()
        st["last_admit_ts"] = 100.0
        self.assertTrue(cg.admission.paced(st, 101.0, 2.0))
        self.assertFalse(cg.admission.paced(st, 102.0, 2.0))
        self.assertFalse(cg.admission.paced(state(), 1000.0, 2.0))

    def test_default_pool_is_calculated_from_this_mac(self):
        del os.environ["CPU_GUARD_FAKE_SYSCTL"]
        logical = int(subprocess.run(["sysctl", "-n", "hw.logicalcpu"], capture_output=True, text=True, timeout=60).stdout)
        mem = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=60).stdout)
        want = max(1, min(logical, (mem >> 30) // 2))
        self.assertEqual(cg.knobs.calculated_pool(), want)
        self.assertEqual(cg.knobs.pool_size(dict(cg.store.default_config(), reserve=0)), want)
        self.assertEqual(cg.knobs.pool_size(cg.store.default_config()), want - cg.knobs.RESERVE_DEFAULT)
        self.assertEqual(cg.knobs.pool_size({"pool": 3, "lanes": {}}), 3)

    def test_lane_defaults(self):
        d = cg.lanes.lane_cfg({"lanes": {}}, "x")
        self.assertEqual(d, {"cores": 4, "priority": "normal", "door": "open"})


class Cleanup(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        os.environ["CPU_GUARD_HOME"] = self.home
        cg.log.reset_logs()

    def tearDown(self):
        cg.log.reset_logs()
        os.environ.pop("CPU_GUARD_HOME", None)
        GuardCase.tearDown(self)

    def dead_pid(self):
        p = self.spawn(["true"])
        p.wait()
        return p.pid

    def test_dead_holder_and_dead_waiter_are_cleared_and_logged(self):
        dead = self.dead_pid()
        live = os.getpid()
        st = state(running=[run("r-dead", "A", 4, [dead]), run("r-live", "B", 4, [dead, live])],
                   queue=[job("q-dead-holder", "C", 1, holder=dead), job("q-dead-waiter", "D", 2, waiter=dead), job("q-live", "E", 3)])
        changed = cg.slots.reap(st)
        self.assertTrue(changed)
        self.assertEqual([r["ticket"] for r in st["running"]], ["r-live"])
        self.assertEqual([q["ticket"] for q in st["queue"]], ["q-live"])
        log = self.log_text()
        for t in ("r-dead", "q-dead-holder", "q-dead-waiter"):
            self.assertIn(t, log)
        self.assertEqual(log.count("cleanup"), 3)

    def test_quiet_reap_logs_nothing(self):
        st = state(running=[run("r-dead", "A", 4, [self.dead_pid()])])
        cg.slots.reap(st, quiet=True)
        self.assertEqual(st["running"], [])
        self.assertEqual(self.log_text(), "")

    def test_dead_holder_frees_the_slot_for_the_next_job(self):
        h1 = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h1.pid))
        self.assertIn("export CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        self.assertEqual(self.status()["lanes"][0]["running"], 1)
        h1.kill()
        h1.wait()
        h2 = self.holder()
        r2 = self.cli("enter", "--lane", "L", "--holder", str(h2.pid))
        self.assertIn("export CPU_GUARD_TICKET=t-2", r2.stdout, r2.stderr)
        self.assertIn("release t-1", self.log_text())
        self.cli("leave", "--ticket", "t-2")

    def test_a_zombie_holder_is_dead(self):
        z = self.spawn(["true"])
        self.wait_until(lambda: helpers.ps_field(z.pid, "stat").startswith("Z"))
        st = state(running=[run("t-465", "tmp", 4, [z.pid])])
        self.assertTrue(cg.slots.reap(st))
        self.assertEqual(st["running"], [])
        z.wait()

    def test_another_users_process_is_alive_and_a_gone_pid_is_dead(self):
        rows = [l.split(None, 2) for l in subprocess.run(["/bin/ps", "-axo", "pid=,uid=,comm="], capture_output=True, text=True, timeout=60).stdout.splitlines()]
        root = next(int(p) for p, uid, comm in rows if uid == "0" and comm == "/usr/libexec/logd")
        self.assertEqual(cg.proctable.live_pids([root, self.dead_pid(), os.getpid()]), {root, os.getpid()})
        self.assertEqual(cg.proctable.live_pids([]), set())

    def test_a_process_table_that_cannot_be_read_is_an_error_never_a_guess(self):
        saved = cg.proctable.LIBPROC, list(cg.proctable._LIBPROC)
        cg.proctable.LIBPROC = "/nonexistent/libproc.dylib"
        del cg.proctable._LIBPROC[:]
        try:
            with self.assertRaises(cg.errors.GuardError):
                cg.proctable.live_pids([os.getpid()])
        finally:
            cg.proctable.LIBPROC = saved[0]
            cg.proctable._LIBPROC[:] = saved[1]

    def test_every_status_read_reaps_a_dead_holder(self):
        h = self.holder()
        self.cli("enter", "--lane", "tmp", "--holder", str(h.pid))
        self.assertEqual(len(self.status()["running"]), 1)
        h.kill()
        h.wait()
        s = self.status()
        self.assertEqual((s["running"], s["cores_in_use"]), ([], 0))
        self.assertIn("release t-1", self.log_text())

    def test_a_dead_holder_cannot_get_in(self):
        r = self.cli("enter", "--lane", "L", "--holder", str(self.dead_pid()))
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.status()["running"], [])


if __name__ == "__main__":
    unittest.main()
