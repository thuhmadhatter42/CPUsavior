import json
import os
import subprocess
import sys
import time
import unittest

import helpers
from helpers import GuardCase, validate

cg = helpers.load_cli_module()

FAKE_SYSCTL = "hw.logicalcpu=10,hw.memsize=34359738368,hw.pagesize=16384"


def run_entry(**extra):
    base = {"ticket": "t-1", "seq": 1, "lane": "L", "who": "", "label": "", "cores": 2, "pids": [4242],
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


def queue_entry(**extra):
    base = {"ticket": "t-2", "seq": 2, "lane": "L", "who": "", "label": "", "holder": 4242, "waiter": 4243,
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


def hist_rows(lane, kind, peaks):
    return [{"lane": lane, "kind": kind, "host": "h", "cores": 2, "mem_need": 4.0, "mem_peak": p, "wall_s": 30.0, "waited_s": 0.0, "how": "head",
             "cause": "exited", "end_ts": 100.0 + i, "delayed_head_s": 0} for i, p in enumerate(peaks)]


class Env(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("CPU_GUARD_FAKE_SYSCTL")
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL

    def tearDown(self):
        if self.old is None:
            os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
        else:
            os.environ["CPU_GUARD_FAKE_SYSCTL"] = self.old

    def readings(self, avail=None, idle=100.0, now=None, rows=()):
        r = {"cpu": {"user": 100 - idle, "system": 0.0, "idle": idle, "window_s": 0.0}, "level": 1, "now": now or time.time(), "tick": 2.0, "history": list(rows)}
        if avail is not None:
            r["avail_gb"] = avail
        return r

    def state(self, running=(), queue=()):
        return {"version": 1, "seq": 9, "running": list(running), "queue": list(queue), "cpu_idle": None, "last_admit_ts": 0}


class NeedSource(Env):
    def mem(self, learned=None):
        return cg.admission.Mem(100.0, learned or {}, 24.0)

    def test_asked_beats_lane_beats_learned_beats_default(self):
        c = {"pool": 8, "lanes": {"L": {"cores": 4, "mem_gb": 6.0}}}
        e = queue_entry(mem_asked=3.0, kind="make")
        learned = {"L|make": 9.0}
        self.assertEqual(cg.admission.mem_need(c, e, 4, self.mem(learned)), (3.0, "asked"))
        e = queue_entry(kind="make")
        self.assertEqual(cg.admission.mem_need(c, e, 4, self.mem(learned)), (6.0, "lane"))
        c["lanes"]["L"].pop("mem_gb")
        self.assertEqual(cg.admission.mem_need(c, e, 4, self.mem(learned)), (9.0, "learned"))
        self.assertEqual(cg.admission.mem_need(c, e, 4, self.mem({})), (8.0, "default"))
        self.assertEqual(cg.admission.mem_need(c, queue_entry(), 3, self.mem({})), (6.0, "default"))

    def test_a_job_bigger_than_all_ram_is_capped_at_total_minus_reserve(self):
        c = {"pool": 8, "lanes": {}}
        self.assertEqual(cg.admission.mem_need(c, queue_entry(mem_asked=500.0), 4, self.mem()), (24.0, "asked"))

    def test_learned_needs_three_finished_runs_and_is_p90_times_1_2(self):
        two = cg.history.learned_mem(hist_rows("L", "make", [5.0, 5.0]))
        self.assertEqual(two, {})
        three = cg.history.learned_mem(hist_rows("L", "make", [5.0, 5.0, 5.0]))
        self.assertEqual(three, {"L|make": 6.0})
        mixed = cg.history.learned_mem(hist_rows("L", "make", [1.0, 2.0, 3.0, 4.0, 10.0]))
        self.assertAlmostEqual(mixed["L|make"], round(cg.history.percentile([1.0, 2.0, 3.0, 4.0, 10.0], 0.9) * 1.2, 3))
        self.assertEqual(cg.history.learned_mem(hist_rows("L", "make", [0.0, 0.0, 0.0])), {})


class Headroom(Env):
    def test_headroom_and_charge(self):
        r = run_entry(cores=4, mem_need=8.0, mem_now=3.0, mem_peak=3.0)
        self.assertEqual((cg.admission.charge(r), cg.admission.headroom(r), cg.admission.returned(r)), (8.0, 5.0, 8.0))
        grown = run_entry(cores=4, mem_need=8.0, mem_now=9.0, mem_peak=9.0)
        self.assertAlmostEqual(cg.admission.charge(grown), 10.8)
        self.assertAlmostEqual(cg.admission.headroom(grown), 1.8)
        self.assertAlmostEqual(cg.admission.returned(grown), 10.8)
        old = run_entry(cores=3)
        self.assertEqual((cg.admission.charge(old), cg.admission.headroom(old)), (6.0, 6.0))

    def settled(self, **extra):
        return run_entry(**dict(dict(cores=4, mem_need=8.0, mem_source="default", mem_now=0.18, mem_peak=0.18, mem_unread=0, since_ts=1000.0, mem_at=2200.0), **extra))

    def test_a_default_guess_follows_the_measured_peak_after_settling(self):
        self.assertEqual((cg.admission.charge(self.settled()), cg.admission.returned(self.settled())), (1.0, 1.0))
        self.assertAlmostEqual(cg.admission.headroom(self.settled()), 0.82)
        self.assertEqual(cg.admission.charge(self.settled(mem_at=1119.0)), 8.0)
        self.assertAlmostEqual(cg.admission.charge(self.settled(mem_now=3.0, mem_peak=3.0)), 3.6)
        self.assertAlmostEqual(cg.admission.charge(self.settled(mem_peak=10.0)), 12.0)

    def test_a_stated_figure_or_an_unmeasured_tree_keeps_the_full_charge(self):
        for source in ("asked", "lane", "learned"):
            self.assertEqual(cg.admission.charge(self.settled(mem_source=source)), 8.0, source)
        self.assertEqual(cg.admission.charge(self.settled(mem_unread=1)), 8.0)
        self.assertEqual(cg.admission.charge(self.settled(mem_peak=0.0)), 8.0)

    def test_the_room_a_small_job_does_not_use_lets_the_next_one_in(self):
        c = cg.store.default_config()
        now = time.time()
        st = self.state([self.settled(lane="A", since_ts=now - 1200, mem_at=now)], [queue_entry(lane="B", cores=1, asked=1)])
        d = cg.admission.decide(c, st, self.readings(5.0, now=now), "t-2")
        self.assertEqual((d.admit, d.head_why), ("t-2", None))

    def test_free_for_jobs_is_avail_minus_reserve_minus_growth_room(self):
        c = cg.store.default_config()
        now = time.time()
        r = run_entry(cores=4, mem_need=8.0, mem_now=3.0, mem_peak=3.0, since_ts=now - 100)
        v = cg.admission.view(c, self.state([r]), self.readings(20.0, now=now), now)
        self.assertEqual((v.mem_total_gb, v.mem_reserve_gb, v.mem_avail_gb), (32.0, 2.0, 20.0))
        self.assertAlmostEqual(v.mem_free_gb, 20.0 - 2.0 - 5.0)
        t = v.take(2, 4.0)
        self.assertAlmostEqual(t.mem_free_gb, v.mem_free_gb - 4.0)
        self.assertAlmostEqual(t.give(r).mem_free_gb, v.mem_free_gb - 4.0 + 8.0)

    def test_the_reserve_is_a_sixteenth_of_ram_unless_set(self):
        self.assertEqual(cg.knobs.mem_reserve_gb({}), 2.0)
        self.assertEqual(cg.knobs.mem_reserve_gb({"mem_reserve_gb": 12.0}), 12.0)
        self.assertEqual(cg.knobs.mem_reserve_gb({"mem_reserve_gb": None}), 2.0)

    def test_available_memory_is_smoothed_like_idle(self):
        now = time.time()
        st = self.state()
        st["mem_avail"] = {"gb": 10.0, "at": now - 6.0}
        got = cg.admission.smooth_mem(st, 20.0, now)
        self.assertAlmostEqual(got, 10.0 + (1 - 2.718281828 ** -1) * 10.0, places=2)
        self.assertEqual(cg.admission.smooth_mem(self.state(), 20.0, now), 20.0)


class Gate(Env):
    def setUp(self):
        Env.setUp(self)
        self.c = {"pool": 8, "reserve": 2, "mem_reserve_gb": 8.0, "lanes": {"A": {"cores": 2}, "B": {"cores": 2}}}

    def mem(self, free):
        return cg.admission.Mem(free, {}, 24.0)

    def test_blocked_by_ram_when_the_need_does_not_fit(self):
        st = self.state([run_entry(lane="A", cores=2)], [queue_entry(lane="B")])
        self.assertEqual(cg.admission.blocked_by(self.c, st, st["queue"][0], 8, free=6.0, mem=self.mem(3.9)), "ram")
        self.assertIsNone(cg.admission.blocked_by(self.c, st, st["queue"][0], 8, free=6.0, mem=self.mem(4.0)))
        self.assertIsNone(cg.admission.blocked_by(self.c, st, st["queue"][0], 8, free=6.0, mem=None))

    def test_ram_comes_after_cores_and_before_load(self):
        c = dict(self.c, load_gate=50)
        st = self.state([run_entry(lane="A", cores=2)], [queue_entry(lane="B")])
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, busy=99.0, free=6.0, mem=self.mem(1.0)), "ram")
        self.assertEqual(cg.admission.blocked_by(c, st, st["queue"][0], 8, busy=99.0, free=0.5, mem=self.mem(1.0)), "cores")

    def test_nothing_running_the_head_goes_in_whatever_the_ram(self):
        st = self.state([], [queue_entry(lane="B")])
        self.assertIsNone(cg.admission.blocked_by(self.c, st, st["queue"][0], 8, free=0.0, mem=self.mem(-5.0)))

    def test_the_strict_line_holds_behind_a_head_blocked_on_ram(self):
        c = dict(self.c, lanes={"A": {"cores": 2}, "B": {"cores": 2}, "S": {"cores": 1, "mem_gb": 1.0}})
        st = self.state([run_entry(lane="A", cores=2)], [queue_entry(ticket="t-2", seq=2, lane="B", mem_asked=10.0), queue_entry(ticket="t-3", seq=3, lane="S")])
        mem = self.mem(3.0)
        self.assertIsNone(helpers.pick_head(cg, c, st, 8, free=6.0, mem=mem))
        self.assertIsNone(cg.admission.blocked_by(c, st, st["queue"][1], 8, free=6.0, mem=mem))
        w = cg.admission.wait_reasons(c, st, 8, free=6.0, mem=mem)
        self.assertEqual((w["t-2"]["blocked_by"], w["t-2"]["reason"]), ("ram", "RAM: 3.0 GB free for jobs, needs 10 GB"))
        self.assertEqual(w["t-3"]["blocked_by"], "ram")
        self.assertEqual(w["t-3"]["behind"], "t-2")

    def test_decide_waits_on_ram_and_goes_when_it_frees(self):
        now = time.time()
        st = self.state([run_entry(lane="A", cores=2, mem_need=4.0, mem_now=4.0, mem_peak=4.0, since_ts=now - 100)], [queue_entry(lane="B", mem_asked=6.0)])
        d = cg.admission.decide(self.c, st, self.readings(14.0, now=now), "t-2")
        self.assertEqual((d.admit, d.head_why), (None, "ram"))
        d = cg.admission.decide(self.c, st, self.readings(20.0, now=now), "t-2")
        self.assertEqual((d.admit, d.head_why, d.how), ("t-2", None, "head"))


class Measured(Env):
    def table(self):
        return {4242: {"ppid": 1, "uid": 501}}

    def patched(self, fn):
        real = cg.proctable.rusage
        cg.proctable.rusage = fn
        return real

    def test_an_unreadable_footprint_counts_zero_and_says_so(self):
        real = self.patched(lambda pid: None)
        try:
            got = cg.usage.mem_update(run_entry(), cg.usage.sample_job(run_entry(), self.table(), now=5.0), 5.0)
        finally:
            cg.proctable.rusage = real
        self.assertEqual(got["mem_unread"], 1)
        self.assertNotIn("mem_now", got)
        self.assertEqual(cg.admission.charge(run_entry(cores=3)), 6.0)

    def test_a_sample_writes_now_and_peak_and_only_moves_past_five_percent(self):
        gb = 1 << 30
        try:
            real = self.patched(lambda pid: {"cpu_ns": 0, "child_ns": 0, "footprint": 2 * gb})
            first = cg.usage.mem_update(run_entry(), cg.usage.sample_job(run_entry(), self.table(), now=5.0), 5.0)
            self.assertEqual((first["mem_now"], first["mem_peak"]), (2.0, 2.0))
            cg.proctable.rusage = lambda pid: {"cpu_ns": 0, "child_ns": 0, "footprint": int(2.05 * gb)}
            near = cg.usage.mem_update(run_entry(mem_now=2.0, mem_peak=2.0), cg.usage.sample_job(run_entry(), self.table(), now=10.0), 10.0)
            self.assertNotIn("mem_now", near)
            self.assertEqual(near["mem_peak"], 2.05)
            cg.proctable.rusage = lambda pid: {"cpu_ns": 0, "child_ns": 0, "footprint": 1 * gb}
            down = cg.usage.mem_update(run_entry(mem_now=2.0, mem_peak=2.0), cg.usage.sample_job(run_entry(), self.table(), now=10.0), 10.0)
            self.assertEqual(down["mem_now"], 1.0)
            self.assertNotIn("mem_peak", down)
        finally:
            cg.proctable.rusage = real

    def test_a_first_sample_of_nothing_still_writes_a_peak(self):
        got = cg.usage.mem_update(run_entry(), {"mem_now": 0.0, "unread": 0}, 5.0)
        self.assertEqual((got["mem_now"], got["mem_peak"]), (0.0, 0.0))

    def test_available_memory_reads_the_host_and_is_plausible(self):
        os.environ.pop("CPU_GUARD_FAKE_MEM_AVAIL", None)
        os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
        got = cg.machine.mem_avail_gb()
        self.assertGreater(got, 0.1)
        self.assertLess(got, cg.machine.ram_gb())


def watched(run, use, start=10.0, end=400.0, step=10.0, unread=0):
    at = start
    while at <= end:
        run.update(cg.usage.mem_update(run, {"mem_now": use(at), "unread": unread}, run["since_ts"] + at))
        at += step
    return run


def peaked(high, low, until=60.0):
    return lambda at: high if at <= until else low


class PastPeak(Env):
    def job(self, **extra):
        return run_entry(**dict(dict(cores=4, mem_need=8.0, mem_source="learned", since_ts=1000.0), **extra))

    def test_a_job_that_fell_under_half_its_peak_lets_go(self):
        for source in ("learned", "asked", "lane"):
            r = watched(self.job(mem_source=source), peaked(6.0, 2.0))
            self.assertAlmostEqual(cg.admission.charge(r), 2.4, msg=source)
            self.assertAlmostEqual(cg.admission.headroom(r), 0.4)
        self.assertEqual(cg.admission.charge(watched(self.job(), peaked(6.0, 0.1))), 1.0)

    def test_the_low_use_has_to_last_the_whole_settle_time(self):
        self.assertEqual(cg.admission.charge(watched(self.job(), peaked(6.0, 0.2), end=180.0)), 8.0)
        self.assertEqual(cg.admission.charge(watched(self.job(), peaked(6.0, 0.2), end=190.0)), 1.0)

    def test_a_peak_under_70_percent_or_a_use_over_half_keeps_the_booking(self):
        self.assertEqual(cg.admission.charge(watched(self.job(), peaked(5.5, 0.2))), 8.0)
        self.assertEqual(cg.admission.charge(watched(self.job(), peaked(6.0, 3.0))), 8.0)

    def test_the_charge_is_never_more_than_before(self):
        self.assertEqual(cg.admission.charge(watched(self.job(mem_need=0.5, mem_source="asked"), peaked(0.4, 0.1))), 0.5)
        self.assertAlmostEqual(cg.admission.charge(watched(self.job(mem_peak_by_s=50.0), lambda at: 9.0)), 10.8)

    def test_past_the_usual_peak_time_the_charge_follows_the_recent_use(self):
        flat = lambda at: 3.0
        self.assertEqual(cg.admission.charge(watched(self.job(), flat)), 8.0)
        self.assertAlmostEqual(cg.admission.charge(watched(self.job(mem_peak_by_s=200.0), flat)), 3.6)
        self.assertEqual(cg.admission.charge(watched(self.job(mem_peak_by_s=900.0), flat)), 8.0)
        r = watched(self.job(mem_peak_by_s=200.0), flat)
        watched(r, lambda at: 5.0, start=410.0, end=410.0)
        self.assertAlmostEqual(cg.admission.charge(r), 6.0)
        watched(r, lambda at: 1.0, start=420.0, end=540.0)
        self.assertAlmostEqual(cg.admission.charge(r), 1.2)

    def test_unreadable_missing_or_jumped_samples_keep_the_booking(self):
        r = watched(self.job(), peaked(6.0, 0.2))
        for drop in ("mem_window", "mem_at"):
            self.assertEqual(cg.admission.charge(dict((k, v) for k, v in r.items() if k != drop)), 8.0, drop)
        self.assertEqual(cg.admission.charge(dict(r, mem_at=r["mem_at"] + 5)), 8.0)
        watched(r, lambda at: 0.2, start=410.0, end=410.0, unread=1)
        self.assertEqual(cg.admission.charge(r), 8.0)
        watched(r, lambda at: 0.2, start=420.0, end=430.0)
        self.assertEqual(cg.admission.charge(r), 8.0)
        for jump in (4000.0, 100.0):
            r = watched(self.job(mem_peak_by_s=200.0), lambda at: 3.0)
            watched(r, lambda at: 3.0, start=jump, end=jump + 200.0)
            self.assertEqual((cg.admission.charge(r), r["mem_jumped"]), (8.0, True), jump)

    def test_a_window_an_older_writer_stepped_past_or_left_for_over_a_minute_starts_again(self):
        for gap, stepped in ((10.0, 405.0), (100.0, None)):
            r = watched(self.job(), peaked(6.0, 0.2))
            if stepped:
                r["mem_at"] = r["since_ts"] + stepped
            watched(r, lambda at: 0.2, start=400.0 + gap, end=400.0 + gap)
            self.assertEqual((r["mem_window"]["from"], cg.admission.charge(r)), (r["since_ts"] + 400.0 + gap, 8.0), gap)

    def test_a_break_before_the_first_sample_turns_the_usual_time_rule_off(self):
        r = watched(self.job(mem_peak_by_s=300.0), lambda at: 0.5, start=3600.0, end=3730.0)
        self.assertEqual((r["mem_jumped"], cg.admission.charge(r)), (True, 8.0))

    def test_a_sample_too_old_to_trust_brings_the_booking_back(self):
        c = cg.store.default_config()
        for source in ("learned", "default"):
            r = watched(self.job(mem_source=source), peaked(6.0, 0.2))
            low = cg.admission.charge(r)
            self.assertLess(low, 8.0)
            for age, want in ((50.0, low), (700.0, 8.0), (-5.0, 8.0), (50.0, low)):
                cg.admission.view(c, self.state([r]), self.readings(20.0, now=r["mem_at"] + age), r["mem_at"] + age)
                self.assertEqual(cg.admission.charge(r), want, (source, age))

    def test_a_tree_with_nothing_left_to_read_keeps_the_booking(self):
        r = watched(self.job(), peaked(6.0, 3.5), end=60.0)
        for at in range(70, 400, 10):
            sample = cg.usage.sample_job(r, {}, now=r["since_ts"] + at)
            r.update(cg.usage.mem_update(r, sample, r["since_ts"] + at))
        self.assertEqual((r["mem_unread"], r["mem_now"], cg.admission.charge(r), cg.admission.headroom(r)), (1, 0.0, 8.0, 8.0))

    def test_a_peak_second_left_behind_by_an_older_keeper_is_not_learned(self):
        r = watched(self.job(), lambda at: 2.0, end=30.0)
        self.assertEqual(cg.history.entry_row(r, 2000.0, "exited", "h")["mem_peak_s"], 10.0)
        r["mem_peak"] = 6.0
        self.assertIsNone(cg.history.entry_row(r, 2000.0, "exited", "h")["mem_peak_s"])
        watched(r, lambda at: 2.0, start=40.0, end=60.0)
        self.assertIsNone(cg.history.entry_row(r, 2000.0, "exited", "h")["mem_peak_s"])

    def test_status_shows_the_charge_and_the_booking_apart(self):
        r = watched(self.job(), peaked(6.0, 0.2))
        got = cg.status.running_mem({}, r)
        self.assertEqual((got["mem_need_gb"], got["mem_booked_gb"]), (1.0, 8.0))

    def test_the_second_of_the_peak_is_recorded_and_learned_like_the_peak(self):
        r = watched(self.job(), lambda at: 6.0 if at == 50.0 else 1.0)
        self.assertEqual(r["mem_peak_s"], 50.0)
        self.assertEqual(cg.history.entry_row(r, 2000.0, "exited", "h")["mem_peak_s"], 50.0)
        rows = [dict(row, mem_peak_s=s) for row, s in zip(hist_rows("L", "make", [5.0] * 3), (10.0, 20.0, 30.0))]
        self.assertEqual(cg.history.learned_peak_s(rows), {"L|make": 33.6})
        self.assertEqual(cg.history.learned_peak_s(rows[:2]), {})
        self.assertEqual(cg.history.learned_peak_s(hist_rows("L", "make", [5.0] * 3)), {})
        self.assertFalse(cg.history.row_ok(dict(rows[0], mem_peak_s="x")))

    def test_the_new_fields_pass_the_state_check_and_bad_ones_do_not(self):
        r = watched(self.job(mem_peak_by_s=200.0, mem_jumped=True), lambda at: 3.0)
        cg.store._check_state(dict(cg.store.default_state(), running=[r]))
        for extra in ({"mem_window": {"from": 1}}, {"mem_window": {"from": 1, "at": 2, "high": []}}, {"mem_peak_s": -1}, {"mem_jumped": 1}):
            with self.assertRaises(ValueError):
                cg.store._check_state(dict(cg.store.default_state(), running=[dict(r, **extra)]))


class Replay(Env):
    def live(self, now, use):
        running = []
        for n, (need, high) in enumerate(((3.4, 2.5), (3.4, 2.5), (2.7, 2.0)), 1):
            r = run_entry(ticket="t-%d" % n, seq=n, lane="comp%d" % n, mem_need=need, mem_source="learned", since_ts=now - 400)
            running.append(watched(r, peaked(high, use)))
        queue = [queue_entry(ticket="t-%d" % n, seq=n, lane="comp", mem_asked=3.4) for n in range(10, 16)]
        return self.state(running, queue)

    def starts(self, st, now):
        c = cg.store.default_config()
        v = cg.admission.view(c, st, self.readings(14.0, now=now), now)
        n = 0
        for e in st["queue"]:
            if cg.admission.blocked_by(c, st, e, 8, mem=v.mem) is not None:
                break
            v, n = v.take(2, 3.4), n + 1
        return n

    def test_the_live_line_of_six_starts_two_once_the_peaks_are_over(self):
        now = time.time()
        st = self.live(now, 0.1)
        self.assertAlmostEqual(sum(cg.admission.mem_booked(r) for r in st["running"]), 9.5)
        self.assertEqual(sum(cg.admission.charge(r) for r in st["running"]), 3.0)
        self.assertEqual(self.starts(st, now), 2)
        before = dict(st, running=[dict((k, v) for k, v in r.items() if k != "mem_window") for r in st["running"]])
        self.assertEqual(self.starts(before, now), 0)

    def test_a_late_second_peak_holds_the_next_waiting_job(self):
        c = cg.store.default_config()
        now = time.time()
        r = watched(run_entry(lane="A", cores=4, mem_need=8.0, mem_source="learned", since_ts=now - 410), peaked(6.0, 0.2))
        st = self.state([r], [queue_entry(lane="B", mem_asked=6.0)])
        self.assertEqual(cg.admission.decide(c, st, self.readings(10.0, now=now), "t-2").admit, "t-2")
        watched(r, lambda at: 5.0, start=410.0, end=410.0)
        d = cg.admission.decide(c, st, self.readings(10.0, now=now), "t-2")
        self.assertEqual((cg.admission.charge(r), d.admit, d.head_why), (8.0, None, "ram"))


class Writers(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.old = os.environ.get("CPU_GUARD_HOME")
        os.environ["CPU_GUARD_HOME"] = self.home

    def tearDown(self):
        os.environ["CPU_GUARD_HOME"] = self.old
        GuardCase.tearDown(self)

    def test_the_keeper_writes_the_same_memory_figures_as_the_waiter_pass(self):
        now = time.time()
        for write in (lambda: cg.keeper_loop.sample("t-1"), None):
            state = dict(cg.store.default_state(), running=[run_entry(pids=[os.getpid()], since_ts=now - 30)])
            if write:
                cg.store.atomic_write(cg.home.path_of("state.json"), state)
                write()
                kept = cg.store.load_state()["running"][0]
            else:
                cg.usage.measure(state, now)
                measured = state["running"][0]
        self.assertEqual(set(kept) - {"cores_now", "cores_peak"}, set(measured) - {"cores_now", "cores_peak"})
        for key in ("mem_at", "mem_window", "mem_peak_s", "mem_unread"):
            self.assertIn(key, kept)

    def test_the_keeper_leaves_a_job_just_sampled_alone(self):
        run = run_entry(pids=[os.getpid()], since_ts=time.time() - 30, mem_at=time.time(), mem_now=7.0)
        cg.store.atomic_write(cg.home.path_of("state.json"), dict(cg.store.default_state(), running=[run]))
        cg.keeper_loop.sample("t-1")
        self.assertEqual(cg.store.load_state()["running"][0], run)


CHILD = """
import ctypes, sys, time
lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
buf = bytearray(300 * 1024 * 1024)
for i in range(0, len(buf), 4096):
    buf[i] = 1
out = (ctypes.c_uint64 * 64)()
import os
lib.proc_pid_rusage(os.getpid(), 0, out)
sys.stdout.write("%d\\n" % out[9])
sys.stdout.flush()
time.sleep(60)
"""


class Cli(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL
        self.env["CPU_GUARD_FAKE_MEM_AVAIL"] = "20"
        self.cli("pool", "set", "8")
        self.cli("pool", "set-mem-reserve", "8")

    def test_status_sends_the_ram_fields_and_validates(self):
        s = self.status()
        for k, v in (("mem_total_gb", 32.0), ("mem_avail_gb", 20.0), ("mem_reserve_gb", 8.0), ("mem_free_gb", 12.0)):
            self.assertEqual(s[k], v, k)
        with open(os.path.join(helpers.ROOT, "docs", "status-schema.json")) as f:
            self.assertEqual(validate(s, json.load(f)), [])

    def test_a_job_declares_its_ram_and_the_next_one_waits_on_it(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--cores", "2", "--mem", "10", "--kind", "make")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        s = self.status()
        run = s["running"][0]
        self.assertEqual((run["mem_need_gb"], run["mem_source"], run["kind"], run["how"]), (10.0, "asked", "make", "head"))
        self.assertEqual(s["mem_free_gb"], 2.0)
        self.assertEqual(run["mem_booked_gb"], 10.0)
        self.assertRegex(self.cli("status").stdout, r"RAM \S+ GB charged of 10 GB booked")
        h2 = self.holder()
        w = self.popen_cli("enter", "--lane", "B", "--holder", str(h2.pid), "--cores", "2", "--mem", "6")
        self.wait_until(lambda: self.status()["queue"])
        q = self.status()["queue"][0]
        self.assertEqual((q["blocked_by"], q["mem_needs_gb"]), ("ram", 6.0))
        self.assertEqual(q["reason"], "RAM: 2.0 GB free for jobs, needs 6 GB")
        with open(os.path.join(self.work, "avail"), "w") as f:
            f.write("30")
        self.env["CPU_GUARD_FAKE_MEM_AVAIL"] = "@" + os.path.join(self.work, "avail")
        w.terminate()
        w2 = self.popen_cli("enter", "--lane", "B", "--holder", str(h2.pid), "--cores", "2", "--mem", "6")
        out, err = w2.communicate(timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-3", out, err)

    def test_lane_mem_and_reserve_commands(self):
        self.assertEqual(self.cli("lane", "set", "A", "--mem", "5").returncode, 0)
        h = self.holder()
        self.cli("enter", "--lane", "A", "--holder", str(h.pid))
        run = self.status()["running"][0]
        self.assertEqual((run["mem_need_gb"], run["mem_source"]), (5.0, "lane"))
        self.assertEqual(self.status()["lanes"][0]["mem_gb"], 5.0)
        self.assertEqual(self.cli("pool", "set-mem-reserve", "4").returncode, 0)
        self.assertEqual(self.status()["mem_reserve_gb"], 4.0)
        self.assertEqual(self.cli("pool", "set-mem-reserve", "auto").returncode, 0)
        self.assertEqual(self.status()["mem_reserve_gb"], 2.0)
        for bad in (["pool", "set-mem-reserve", "-1"], ["pool", "set-mem-reserve", "x"], ["lane", "set", "A", "--mem", "0"]):
            self.assertNotEqual(self.cli(*bad).returncode, 0, bad)

    def test_a_job_with_no_declaration_is_charged_two_gb_a_core(self):
        h = self.holder()
        self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--cores", "3")
        run = self.status()["running"][0]
        self.assertEqual((run["mem_need_gb"], run["mem_source"]), (6.0, "default"))

    def test_a_finished_run_teaches_the_next_one(self):
        for _ in range(3):
            h = self.holder()
            r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--kind", "make", "--cores", "2")
            ticket = r.stdout.split("CPU_GUARD_TICKET=")[1].split()[0]
            with open(os.path.join(self.home, "state.json")) as f:
                st = json.load(f)
            st["running"][0]["mem_peak"] = 5.0
            st["running"][0]["mem_now"] = 5.0
            st["running"][0]["mem_peak_s"] = 100.0
            st["running"][0]["mem_peak_s_gb"] = 5.0
            with open(os.path.join(self.home, "state.json"), "w") as f:
                json.dump(st, f)
            self.assertEqual(self.cli("leave", "--ticket", ticket).returncode, 0)
        h = self.holder()
        self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--kind", "make", "--cores", "2")
        run = self.status()["running"][0]
        self.assertEqual((run["mem_source"], run["mem_need_gb"]), ("learned", 6.0))
        with open(os.path.join(self.home, "state.json")) as f:
            self.assertEqual(json.load(f)["running"][0]["mem_peak_by_s"], 120.0)

    @unittest.skipUnless(sys.platform == "darwin", "libproc")
    def test_the_measured_footprint_is_within_15_percent_of_the_childs_own(self):
        child = self.spawn([helpers.PY, "-c", CHILD], stdout=subprocess.PIPE, text=True)
        own = int(child.stdout.readline()) / float(1 << 30)
        self.cli("enter", "--lane", "A", "--holder", str(child.pid), "--cores", "1")
        got = self.wait_until(lambda: self.status()["running"][0]["mem_now_gb"])
        self.assertLess(abs(got - own) / own, 0.15, (got, own))
        self.assertGreaterEqual(self.status()["running"][0]["mem_peak_gb"], got)


if __name__ == "__main__":
    unittest.main()
