import json
import os
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase

cg = helpers.load_cli_module()

FAKE_SYSCTL = "hw.logicalcpu=10,hw.memsize=34359738368,hw.pagesize=16384"


def run_entry(**extra):
    base = {"ticket": "t-1", "seq": 1, "lane": "R", "who": "", "label": "", "cores": 6, "pids": [4242],
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


def queue_entry(ticket, seq, lane, **extra):
    base = {"ticket": ticket, "seq": seq, "lane": lane, "who": "", "label": "", "holder": 4242, "waiter": 4243,
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


def exited(lane, kind, walls, peak=1.0):
    return [{"lane": lane, "kind": kind, "host": "h", "cores": 2, "mem_need": 2.0, "mem_peak": peak, "wall_s": w, "waited_s": 0.0, "how": "head",
             "cause": "exited", "end_ts": 100.0 + i, "delayed_head_s": 0} for i, w in enumerate(walls)]


class Env(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("CPU_GUARD_FAKE_SYSCTL")
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL
        self.config = {"pool": 8, "reserve": 2, "backfill": "safe", "lanes": {"R": {"cores": 6}, "H": {"cores": 8}, "S": {"cores": 2}, "B": {"cores": 2}}}

    def tearDown(self):
        if self.old is None:
            os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
        else:
            os.environ["CPU_GUARD_FAKE_SYSCTL"] = self.old

    def readings(self, now, running, rows=(), avail=None):
        used = sum(r["cores"] for r in running)
        idle = 100.0 * (10 - used) / 10
        r = {"cpu": {"user": 100 - idle, "system": 0.0, "idle": idle, "window_s": 0.0}, "level": 1, "now": now, "tick": 1.0, "history": list(rows)}
        if avail is not None:
            r["avail_gb"] = avail
        return r

    def state(self, running=(), queue=()):
        return {"version": 1, "seq": 9, "running": list(running), "queue": list(queue), "cpu_idle": None, "last_admit_ts": 0}

    def decide(self, st, now, ticket, rows=(), avail=None):
        return cg.admission.decide(self.config, st, self.readings(now, st["running"], rows, avail), ticket)


class Rules(Env):
    def setUp(self):
        Env.setUp(self)
        self.now = time.time()
        self.r = run_entry(since_ts=self.now - 100)

    def line(self, *entries):
        return self.state([self.r], list(entries))

    def test_rule_b_admits_a_small_job_beside_a_head_that_cannot_start_and_the_head_still_fits(self):
        st = self.line(queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "S"))
        d = self.decide(st, self.now, "t-3")
        self.assertEqual((d.head["ticket"], d.head_why), ("t-2", "cores"))
        self.assertEqual((d.admit, d.how, d.rule), ("t-3", "backfill", "b"))
        self.assertIsNone(self.decide(st, self.now, "t-2").admit)

    def test_rule_b_refuses_a_job_that_would_hold_the_head(self):
        self.config["start_fraction"] = 1.0
        st = self.line(queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "B"))
        d = self.decide(st, self.now, "t-3")
        self.assertEqual(d.head_why, "cores")
        self.assertIsNone(d.admit)
        notes = cg.admission.beside_notes(self.config, st, d.view, d.head, [], self.now)
        self.assertEqual(notes, {"t-3": "would hold t-2"})

    def test_off_is_the_strict_line(self):
        self.config["backfill"] = "off"
        st = self.line(queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "S"))
        self.assertIsNone(self.decide(st, self.now, "t-3").admit)

    def test_a_head_that_is_ready_goes_first_and_nobody_backfills_past_it(self):
        st = self.state([], [queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "S")])
        self.assertEqual(self.decide(st, self.now, "t-2").admit, "t-2")
        self.assertIsNone(self.decide(st, self.now, "t-3").admit)

    def test_a_machine_wide_hold_blocks_everyone(self):
        self.config["load_gate"] = 10
        st = self.line(queue_entry("t-2", 2, "S"), queue_entry("t-3", 3, "S"))
        d = cg.admission.decide(self.config, st, dict(self.readings(self.now, st["running"]), cpu={"user": 60.0, "system": 0.0, "idle": 40.0, "window_s": 0.0}), "t-3")
        self.assertEqual(d.head_why, "load")
        self.assertIsNone(d.admit)

    def test_one_admission_per_tick(self):
        st = self.line(queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "S"))
        st["last_admit_ts"] = self.now - 0.2
        self.assertIsNone(self.decide(st, self.now, "t-3").admit)
        st["last_admit_ts"] = self.now - 5
        self.assertEqual(self.decide(st, self.now, "t-3").admit, "t-3")

    def test_unknown_history_means_rule_a_never_fires(self):
        self.config["backfill"] = "easy"
        self.config["start_fraction"] = 1.0
        st = self.line(queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "B", kind="make"))
        self.assertIsNone(self.decide(st, self.now, "t-3").admit)
        thin = exited("B", "make", [5.0] * 4) + exited("R", None, [100.0] * 4)
        self.assertIsNone(self.decide(st, self.now, "t-3", thin).admit)

    def test_easy_admits_a_short_job_that_ends_before_the_head_could_start(self):
        self.config["start_fraction"] = 1.0
        self.config["backfill"] = "easy"
        rows = exited("R", None, [300.0] * 5) + exited("B", "make", [10.0] * 5)
        st = self.state([run_entry(since_ts=self.now - 100)], [queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "B", kind="make")])
        d = self.decide(st, self.now, "t-3", rows)
        self.assertEqual((d.admit, d.how, d.rule), ("t-3", "backfill", "a"))
        self.assertAlmostEqual(d.est_end, self.now + 12.5, places=3)

    def test_safe_does_not_use_rule_a(self):
        self.config["start_fraction"] = 1.0
        rows = exited("R", None, [300.0] * 5) + exited("B", "make", [10.0] * 5)
        st = self.state([run_entry(since_ts=self.now - 100)], [queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "B", kind="make")])
        self.assertIsNone(self.decide(st, self.now, "t-3", rows).admit)

    def test_easy_refuses_a_job_that_would_outlast_the_shadow(self):
        self.config["start_fraction"] = 1.0
        self.config["backfill"] = "easy"
        rows = exited("R", None, [300.0] * 5) + exited("B", "make", [400.0] * 5)
        st = self.state([run_entry(since_ts=self.now - 100)], [queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "B", kind="make")])
        self.assertIsNone(self.decide(st, self.now, "t-3", rows).admit)

    def test_estimates_need_five_exited_runs(self):
        self.assertIsNone(cg.history.estimates(exited("A", "k", [10.0] * 4), "A", "k"))
        e = cg.history.estimates(exited("A", "k", [10.0, 20.0, 30.0, 40.0, 50.0]), "A", "k")
        self.assertEqual((e["low"], e["mid"]), (20.0, 30.0))
        self.assertAlmostEqual(e["high"], 1.25 * 48.0)

    def test_the_head_eta_needs_every_running_job_known(self):
        st = self.line(queue_entry("t-2", 2, "H"))
        v = cg.admission.view(self.config, st, self.readings(self.now, st["running"]), self.now)
        head = st["queue"][0]
        self.assertIsNone(cg.admission.head_eta(self.config, st, v, head, [], self.now))
        rows = exited("R", None, [300.0] * 5)
        self.assertAlmostEqual(cg.admission.head_eta(self.config, st, v, head, rows, self.now) - self.now, 200.0, places=2)


class Delay(Env):
    def setUp(self):
        Env.setUp(self)
        self.now = time.time()
        self.config["mem_reserve_gb"] = 8.0
        self.config["lanes"]["S"] = {"cores": 1}

    def grown(self):
        r = run_entry(ticket="t-1", lane="R", cores=3, mem_need=6.0, since_ts=self.now - 100, how="head")
        c = run_entry(ticket="t-4", seq=4, lane="S", cores=1, mem_need=1.0, mem_now=9.0, mem_peak=9.0, since_ts=self.now - 50, how="backfill", rule="b")
        return self.state([r, c], [queue_entry("t-2", 2, "S", mem_asked=6.0), queue_entry("t-3", 3, "S", mem_asked=0.5)])

    def test_the_delay_check_trips_when_a_backfilled_job_outgrows_its_declaration(self):
        st = self.grown()
        d = self.decide(st, self.now, "t-3", avail=20.0)
        self.assertEqual(d.head_why, "ram")
        self.assertIsNone(d.admit)
        self.assertEqual(d.change["backfill_delay"], {"head": "t-2", "since": self.now})
        self.assertTrue(d.change["notes"])
        cg.admission.settle(st, d, self.now)
        self.assertEqual(st["backfill_delay"]["head"], "t-2")
        d2 = self.decide(st, self.now + 1, "t-3", avail=20.0)
        self.assertIsNone(d2.admit)
        self.assertEqual(d2.change["notes"], [])

    def test_the_delay_is_cleared_and_counted_when_the_head_goes_in(self):
        st = self.grown()
        st["backfill_delay"] = {"head": "t-2", "since": self.now - 30}
        d = self.decide(st, self.now, "t-2", avail=40.0)
        self.assertEqual((d.admit, d.how), ("t-2", "head"))
        self.assertAlmostEqual(d.delayed_s, 30.0, places=2)
        cg.admission.settle(st, d, self.now)
        self.assertIsNone(st["backfill_delay"])

    def test_an_honest_backfill_is_not_a_delay(self):
        st = self.grown()
        st["running"][1]["mem_now"] = 1.0
        st["running"][1]["mem_peak"] = 1.0
        d = self.decide(st, self.now, "t-3", avail=14.0)
        self.assertIsNone(d.change["backfill_delay"])

    def test_a_stale_delay_for_a_head_that_left_is_dropped(self):
        st = self.grown()
        st["backfill_delay"] = {"head": "t-99", "since": self.now - 30}
        d = self.decide(st, self.now, "t-3", avail=40.0)
        self.assertIsNone(d.change["backfill_delay"])


class Strikes(Env):
    def setUp(self):
        Env.setUp(self)
        self.now = time.time()
        self.config["backfill"] = "easy"
        self.config["start_fraction"] = 1.0

    def test_an_overrun_gives_the_lane_and_kind_a_strike_and_rule_a_stops(self):
        c = run_entry(ticket="t-4", seq=4, lane="B", kind="make", cores=2, since_ts=self.now - 60, how="backfill", rule="a", est_end=self.now - 5)
        r = run_entry(ticket="t-1", lane="R", cores=4, since_ts=self.now - 100, how="head")
        st = self.state([r, c], [queue_entry("t-2", 2, "H"), queue_entry("t-5", 5, "B", kind="make")])
        d = self.decide(st, self.now, "t-5")
        self.assertEqual(d.change["struck"], ["t-4"])
        cg.admission.settle(st, d, self.now)
        self.assertEqual(st["backfill_strikes"], {"B|make": 10})
        self.assertTrue(st["running"][1]["struck"])
        rows = exited("R", None, [500.0] * 5) + exited("B", "make", [5.0] * 5)
        st2 = self.state([run_entry(ticket="t-1", lane="R", cores=6, since_ts=self.now - 100)], [queue_entry("t-2", 2, "H"), queue_entry("t-5", 5, "B", kind="make")])
        self.assertEqual(self.decide(st2, self.now, "t-5", rows).rule, "a")
        st2["backfill_strikes"] = {"B|make": 10}
        self.assertIsNone(self.decide(st2, self.now, "t-5", rows).admit)

    def test_each_run_of_the_key_counts_a_strike_down(self):
        st = self.state([], [queue_entry("t-2", 2, "B", kind="make")])
        st["backfill_strikes"] = {"B|make": 2}
        d = self.decide(st, self.now, "t-2")
        cg.admission.settle(st, d, self.now)
        self.assertEqual(st["backfill_strikes"], {"B|make": 1})
        st["queue"] = [queue_entry("t-3", 3, "B", kind="make")]
        cg.admission.settle(st, self.decide(st, self.now, "t-3"), self.now)
        self.assertEqual(st["backfill_strikes"], {})


class Timeline(Env):
    def simulate(self, backfill, ends, spoil=None):
        self.config["backfill"] = backfill
        now = 1000.0
        st = self.state([run_entry(ticket="t-1", lane="R", cores=6, since_ts=now - 100)], [queue_entry("t-2", 2, "H"), queue_entry("t-3", 3, "S")])
        end_at = {"t-1": now + ends["t-1"]}
        admitted = {}
        real = cg.admission.fits_beside
        if spoil:
            cg.admission.fits_beside = lambda *a: True
        try:
            for step in range(200):
                t = now + step
                for r in list(st["running"]):
                    if end_at[r["ticket"]] <= t:
                        st["running"].remove(r)
                for q in list(st["queue"]):
                    d = cg.admission.decide(self.config, st, self.readings(t, st["running"]), q["ticket"])
                    if d.admit:
                        cg.admission.settle(st, d, t)
                        st["queue"].remove(q)
                        st["running"].append(run_entry(ticket=q["ticket"], lane=q["lane"], seq=q["seq"], cores=cg.admission.need(self.config, q, 8), since_ts=t - 31, how=d.how, rule=d.rule))
                        st["last_admit_ts"] = t
                        end_at[q["ticket"]] = t + ends[q["ticket"]]
                        admitted[q["ticket"]] = step
                        break
        finally:
            cg.admission.fits_beside = real
        return admitted

    def test_the_head_goes_in_at_the_same_tick_with_and_without_backfill(self):
        ends = {"t-1": 20, "t-2": 5, "t-3": 100}
        off = self.simulate("off", ends)
        safe = self.simulate("safe", ends)
        self.assertEqual(off["t-2"], safe["t-2"])
        self.assertLess(safe["t-3"], safe["t-2"])
        self.assertGreater(off["t-3"], off["t-2"])

    def test_the_twin_test_can_fail(self):
        self.config["start_fraction"] = 1.0
        ends = {"t-1": 20, "t-2": 5, "t-3": 100}
        off = self.simulate("off", ends)
        spoiled = self.simulate("safe", ends, spoil=True)
        self.assertGreater(spoiled["t-2"], off["t-2"])
        safe = self.simulate("safe", ends)
        self.assertEqual(off["t-2"], safe["t-2"])


class History(GuardCase):
    def rows(self):
        with open(os.path.join(self.home, "history.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_a_finished_job_writes_one_line(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--cores", "2", "--kind", "swift", "--mem", "3")
        ticket = r.stdout.split("CPU_GUARD_TICKET=")[1].split()[0]
        self.assertEqual(self.cli("leave", "--ticket", ticket).returncode, 0)
        (row,) = self.rows()
        self.assertEqual((row["lane"], row["kind"], row["cores"], row["mem_need"], row["how"], row["cause"]), ("A", "swift", 2, 3.0, "head", "exited"))
        self.assertGreaterEqual(row["wall_s"], 0)

    def test_the_file_is_trimmed_to_fifty_per_lane_and_kind_past_two_thousand_lines(self):
        cg_local = helpers.load_cli_module()
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            with open(os.path.join(self.home, "history.jsonl"), "w") as f:
                for i in range(1999):
                    f.write(json.dumps(exited("A", "k", [1.0])[0] | {"end_ts": float(i)} if False else dict(exited("A", "k", [1.0])[0], end_ts=float(i))) + "\n")
            entry = run_entry(lane="A", kind="k", cores=1, since_ts=time.time() - 3)
            cg_local.history.record(entry, time.time(), "exited", "h")
            self.assertEqual(len(self.rows()), 2000)
            cg_local.history.record(entry, time.time(), "exited", "h")
            self.assertEqual(len(self.rows()), 50)
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)

    def test_a_corrupt_history_is_moved_aside_and_backfill_goes_on_without_it(self):
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            with open(os.path.join(self.home, "history.jsonl"), "w") as f:
                f.write("not json\n")
            self.assertEqual(cg.history.load(), [])
            self.assertFalse(os.path.exists(os.path.join(self.home, "history.jsonl")))
            self.assertTrue([n for n in os.listdir(self.home) if n.startswith("history.jsonl.corrupt-")])
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)

    def test_adopted_jobs_leave_no_history(self):
        h = self.holder()
        r = self.cli("adopt", str(h.pid), "--lane", "A")
        ticket = r.stdout.strip()
        self.cli("leave", "--ticket", ticket)
        self.assertFalse(os.path.exists(os.path.join(self.home, "history.jsonl")))


class OldCodeHead(GuardCase):
    def seed(self, since_ago, told=False):
        h = self.holder(60)
        now = time.time()
        state = {"version": 1, "seq": 1, "running": [], "cpu_idle": None, "last_admit_ts": 0,
                 "queue": [{"ticket": "t-1", "seq": 1, "lane": "OLD", "who": "", "label": "old head", "holder": h.pid, "waiter": h.pid, "since": "2026-12-14T17:00:00-08:00", "since_ts": now - 60}],
                 "head_ready": {"ticket": "t-1", "since": now - since_ago, "told": told}}
        with open(os.path.join(self.home, "state.json"), "w") as f:
            json.dump(state, f)

    def test_a_ready_head_that_never_takes_its_slot_is_passed_over_and_logged_once(self):
        self.seed(11)
        h = self.holder()
        r = self.cli("enter", "--lane", "NEW", "--holder", str(h.pid), "--cores", "1", timeout=30)
        self.assertIn("CPU_GUARD_TICKET=t-2", r.stdout, r.stderr)
        self.assertEqual(self.log_text().count("passed over t-1"), 1)
        s = self.status()
        self.assertEqual([q["ticket"] for q in s["queue"]], ["t-1"])
        self.assertEqual(s["running"][0]["how"], "head")

    def test_a_head_that_has_only_just_become_ready_is_waited_for(self):
        self.seed(1)
        h = self.holder()
        w = self.popen_cli("enter", "--lane", "NEW", "--holder", str(h.pid), "--cores", "1")
        time.sleep(1.5)
        self.assertIsNone(w.poll())
        self.assertNotIn("passed over", self.log_text())

    def test_the_pure_rule(self):
        cfg = {"pool": 8, "reserve": 2, "lanes": {}}
        old = os.environ.get("CPU_GUARD_FAKE_SYSCTL")
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL
        try:
            now = time.time()
            st = {"version": 1, "seq": 9, "running": [], "cpu_idle": None, "last_admit_ts": 0,
                  "queue": [queue_entry("t-1", 1, "OLD"), queue_entry("t-2", 2, "NEW")], "head_ready": {"ticket": "t-1", "since": now - 9.0, "told": False}}
            rd = {"cpu": {"user": 0.0, "system": 0.0, "idle": 100.0, "window_s": 0.0}, "level": 1, "now": now, "tick": 1.0}
            self.assertIsNone(cg.admission.decide(cfg, st, rd, "t-2").admit)
            st["head_ready"]["since"] = now - 10.5
            d = cg.admission.decide(cfg, st, rd, "t-2")
            self.assertEqual((d.admit, d.how), ("t-2", "head"))
            self.assertEqual(len(d.change["notes"]), 1)
            st["head_ready"]["told"] = True
            self.assertEqual(cg.admission.decide(cfg, st, rd, "t-2").change["notes"], [])
            self.assertEqual(cg.admission.decide(cfg, st, rd, "t-1").admit, "t-1")
        finally:
            if old is None:
                os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
            else:
                os.environ["CPU_GUARD_FAKE_SYSCTL"] = old


class Cli(GuardCase):
    def test_set_backfill_and_status(self):
        self.assertEqual(self.status()["backfill"], "safe")
        self.assertEqual(self.cli("pool", "set-backfill", "easy").returncode, 0)
        self.assertEqual(self.status()["backfill"], "easy")
        self.assertEqual(self.cli("pool", "set-backfill", "off").returncode, 0)
        self.assertNotEqual(self.cli("pool", "set-backfill", "wild").returncode, 0)

    def test_a_small_job_goes_in_beside_a_head_and_says_so(self):
        self.env["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL
        self.env["CPU_GUARD_FAKE_CPU"] = "60,0,40"
        self.cli("pool", "set", "8")
        h = self.holder()
        r = self.cli("enter", "--lane", "R", "--holder", str(h.pid), "--cores", "6")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        path = os.path.join(self.home, "state.json")
        with open(path) as f:
            st = json.load(f)
        st["running"][0]["since_ts"] -= 100
        with open(path, "w") as f:
            json.dump(st, f)
        h2 = self.holder()
        head = self.popen_cli("enter", "--lane", "H", "--holder", str(h2.pid), "--cores", "8")
        self.wait_until(lambda: self.status()["queue"])
        h3 = self.holder()
        small = self.popen_cli("enter", "--lane", "S", "--holder", str(h3.pid), "--cores", "2")
        out, err = small.communicate(timeout=30)
        self.assertIn("CPU_GUARD_TICKET=t-3", out, err)
        self.assertIn("you're in beside the line (backfill), t-3", err)
        s = self.status()
        self.assertEqual([x["how"] for x in s["running"]], ["head", "backfill"])
        self.assertEqual([q["ticket"] for q in s["queue"]], ["t-2"])
        self.assertIsNone(head.poll())


if __name__ == "__main__":
    unittest.main()
