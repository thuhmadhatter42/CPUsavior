import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase

cg = helpers.load_cli_module()


class Libproc(GuardCase):
    def test_table_lists_this_process_with_its_parent_and_owner(self):
        rows = cg.proctable.table()
        mine = rows[os.getpid()]
        self.assertEqual((mine["ppid"], mine["uid"]), (os.getppid(), os.getuid()))
        self.assertGreater(len(rows), 10)
        self.assertNotIn(0, rows)

    def test_table_sees_a_child_started_now_and_not_one_that_ended(self):
        p = self.spawn([sys.executable, "-c", helpers.SLEEP_CODE])
        self.wait_until(lambda: p.pid in cg.proctable.table())
        self.assertEqual(cg.proctable.table()[p.pid]["ppid"], os.getpid())
        helpers.reap(p)
        self.assertNotIn(p.pid, cg.proctable.table())

    def test_rusage_reads_cpu_and_footprint_of_this_process(self):
        a = cg.proctable.rusage(os.getpid())
        sum(i * i for i in range(2 * 10 ** 6))
        b = cg.proctable.rusage(os.getpid())
        self.assertGreater(a["footprint"], 1 << 20)
        self.assertGreater(b["cpu_ns"], a["cpu_ns"])

    def test_rusage_is_none_for_a_process_it_may_not_read_or_that_is_gone(self):
        self.assertIsNone(cg.proctable.rusage(1))
        p = self.spawn([sys.executable, "-c", "pass"])
        p.wait()
        self.assertIs(cg.proctable.rusage(p.pid), cg.proctable.GONE)


class SampleJob(GuardCase):
    def test_a_job_with_a_busy_child_reads_memory_and_cores(self):
        p = self.spawn([sys.executable, "-c", helpers.BUSY_CODE])
        self.wait_until(lambda: p.pid in cg.proctable.table())
        entry = {"pids": [os.getpid()]}
        a = cg.usage.sample_job(entry, cg.proctable.table())
        self.assertIsNone(a["cores_now"])
        after_a = cg.proctable.rusage(p.pid)["cpu_ns"]
        self.wait_until(lambda: cg.proctable.rusage(p.pid)["cpu_ns"] - after_a >= 10 ** 8, timeout=30)
        before_b = cg.proctable.rusage(p.pid)["cpu_ns"]
        b = cg.usage.sample_job(entry, cg.proctable.table(), prev=a)
        child_ns = before_b - after_a
        window = b["t"] - a["t"]
        self.assertGreater(b["mem_now"], 0)
        self.assertGreaterEqual(b["cpu_ns"] - a["cpu_ns"], child_ns)
        self.assertGreaterEqual(b["cores_now"], child_ns / 1e9 / window - 0.006)
        self.assertLess(b["cores_now"], 8)

    def test_the_tree_follows_children_and_ignores_unrelated_processes(self):
        table = {10: {"ppid": 1, "uid": 5}, 11: {"ppid": 10, "uid": 5}, 12: {"ppid": 11, "uid": 5}, 20: {"ppid": 1, "uid": 5}}
        self.assertEqual(cg.usage.tree_pids(table, {"pids": [10]}), {10, 11, 12})
        self.assertEqual(cg.usage.tree_pids(table, {"pids": [999]}), set())

    def test_a_job_that_is_gone_reads_zero_not_an_error(self):
        got = cg.usage.sample_job({"pids": [999999]}, cg.proctable.table())
        self.assertEqual((got["mem_now"], got["cores_now"]), (0.0, None))

    def test_a_process_that_may_not_be_read_is_counted_not_fatal(self):
        got = cg.usage.sample_job({"pids": [1]}, {1: {"ppid": 0, "uid": 0}})
        self.assertEqual((got["mem_now"], got["unread"]), (0.0, 1))

    def test_cores_count_the_children_that_ended_between_two_samples(self):
        churn = ("import subprocess,sys\nsys.stdin.readline()\nfor i in range(3):\n"
                 " subprocess.run([sys.executable,'-c','import time\\nwhile time.process_time()<0.4: pass'])\n"
                 "print('done',flush=True)\nsys.stdin.readline()")
        p = self.spawn([sys.executable, "-c", churn], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        run = {"ticket": "t-1", "pids": [p.pid], "since_ts": time.time()}
        state = {"running": [run]}
        cg.usage.measure(state, time.time())
        p.stdin.write("go\n")
        p.stdin.flush()
        self.assertEqual(p.stdout.readline(), "done\n")
        run.pop("mem_at")
        cg.usage.measure(state, time.time())
        window = time.time() - run["since_ts"]
        self.assertGreater(cg.usage.job_cores_used([run])["t-1"], 1.0 / window)
        self.assertLess(cg.usage.job_cores_used([run])["t-1"] * window, 3.0)
        p.stdin.close()
        p.stdout.close()

    def test_a_lower_sum_sets_a_new_baseline_and_drops_the_old_figure(self):
        entry = {"ticket": "t-1", "cores": 2, "pids": [1], "cpu_ns": 10 ** 10, "cpu_at": 100.0, "cores_now": 8.0}
        cg.usage.cpu_update(entry, {"cpu_ns": 10 ** 9, "t": 105.0, "cores_now": None, "unread": 1, "hidden": {}, "tops": []})
        self.assertEqual((entry["cpu_ns"], entry["cpu_at"], entry.get("cores_now")), (10 ** 9, 105.0, None))

    def test_a_process_that_ended_during_the_scan_is_not_unread(self):
        p = self.spawn([sys.executable, "-c", "pass"])
        p.wait()
        got = cg.usage.sample_job({"pids": [p.pid]}, {p.pid: {"ppid": os.getpid(), "uid": os.getuid()}})
        self.assertEqual(got["unread"], 0)

    def test_the_cpu_time_gain_is_the_one_figure_and_ps_only_fills_in_before_it(self):
        real = cg.proctable.read_ps
        cg.proctable.read_ps = lambda: "4242 1 90.0 100 00:01 sleep\tsleep 60"
        try:
            measured = {"ticket": "t-1", "pids": [4242], "cores_now": 0.2}
            new = {"ticket": "t-2", "pids": [4242]}
            self.assertEqual(cg.usage.job_cores_used([measured, new]), {"t-1": 0.2, "t-2": 0.9})
        finally:
            cg.proctable.read_ps = real

    def unreadable(self, pid):
        real = cg.proctable.rusage
        cg.proctable.rusage = lambda p: None if p == pid else real(p)
        self.addCleanup(setattr, cg.proctable, "rusage", real)

    def test_a_process_we_may_not_read_is_counted_from_ps_time(self):
        p = self.spawn([sys.executable, "-c", helpers.BUSY_CODE])
        self.wait_until(lambda: p.pid in cg.proctable.table())
        self.unreadable(p.pid)
        run = {"ticket": "t-1", "lane": "L", "pids": [os.getpid()], "since_ts": time.time()}
        cg.usage.measure({"running": [run]}, time.time())
        self.wait_until(lambda: helpers.cpu_seconds(p.pid) >= 1.0, timeout=30)
        run.pop("mem_at")
        cg.usage.measure({"running": [run]}, time.time())
        self.assertGreater(run["cores_now"], 0.3)
        self.assertGreater(cg.proctable.ps_times([1])[1], 0)

    def test_a_failed_process_table_ends_the_discount(self):
        r = {"ticket": "t-1", "lane": "a", "cores": 6, "pids": [1], "since_ts": 0.0, "cpu_at": 990.0, "mem_at": 990.0, "cores_now": 0.4, "cores_peak": 0.4}
        self.assertEqual(cg.admission.counted_cores(r), 1.0)
        with mock.patch.object(cg.proctable, "table", side_effect=OSError("gone")), mock.patch.object(cg.log, "error") as told:
            self.assertFalse(cg.usage.measure({"running": [r], "queue": []}, 1000.0))
        told.assert_called_once()
        self.assertEqual(cg.admission.counted_cores(r), 6)

    def test_the_recent_peak_of_a_job_rises_at_once_and_fades_slowly(self):
        def sample(cores, t, hidden={}):
            return {"cpu_ns": 0, "t": t, "cores_now": cores, "unread": 0, "hidden": hidden, "tops": []}
        entry = {"ticket": "t-1", "cores": 6, "pids": [1]}
        cg.usage.cpu_update(entry, sample(None, 0.0))
        self.assertNotIn("cores_peak", entry)
        cg.usage.cpu_update(entry, sample(4.0, 5.0))
        self.assertEqual(entry["cores_peak"], 4.0)
        cg.usage.cpu_update(entry, sample(0.1, 125.0))
        self.assertAlmostEqual(entry["cores_peak"], 4.0 / 2.71828, places=2)
        cg.usage.cpu_update(entry, sample(5.0, 130.0))
        self.assertEqual(entry["cores_peak"], 5.0)
        cg.usage.cpu_update(entry, sample(0.1, 60.0))
        self.assertEqual(entry["cores_peak"], 5.0)
        cg.usage.cpu_update(entry, sample(None, 65.0, hidden=None))
        self.assertNotIn("cores_now", entry)

    def test_a_sample_after_a_failed_ps_time_reading_starts_a_new_baseline(self):
        p = self.spawn(["/bin/sleep", "30"])
        table = cg.proctable.table()
        self.unreadable(p.pid)
        real = cg.proctable.ps_times
        self.addCleanup(setattr, cg.proctable, "ps_times", real)
        cg.proctable.ps_times = mock.Mock(side_effect=OSError("no ps"))
        failed = cg.usage.sample_job({"pids": [p.pid]}, table, now=1.0)
        self.assertIsNone(failed["hidden"])
        cg.proctable.ps_times = real
        second = cg.usage.sample_job({"pids": [p.pid]}, table, prev=failed, now=2.0)
        self.assertIsNone(second["cores_now"])
        third = cg.usage.sample_job({"pids": [p.pid]}, table, prev=second, now=3.0)
        self.assertEqual(third["cores_now"], 0.0)

    def test_no_figure_when_an_unreadable_process_ends(self):
        prev = {"cpu_ns": 0, "t": 1.0, "hidden": {"999999": 10 ** 9}, "tops": [999999]}
        got = cg.usage.sample_job({"pids": [os.getpid()]}, cg.proctable.table(), prev=prev, now=2.0)
        self.assertIsNone(got["cores_now"])

    def test_parents_are_read_before_their_children(self):
        table = {30: {"ppid": 1}, 20: {"ppid": 30}, 10: {"ppid": 20}}
        self.assertEqual(cg.usage.parents_first(table, {10, 20, 30}), [30, 20, 10])


class Idle(unittest.TestCase):
    def setUp(self):
        self.said = mock.patch.object(cg.log, "info").start()
        self.addCleanup(mock.patch.stopall)
        self.entry = {"ticket": "t-7", "lane": "L", "cores": 2, "pids": [4242], "since_ts": 0.0}
        self.t = 1000.0
        self.feed(None, 0.0)

    def feed(self, cores, step=10.0, hidden={}):
        self.t += step
        cg.usage.cpu_update(self.entry, {"cpu_ns": 0, "t": self.t, "cores_now": cores, "unread": 0, "hidden": hidden, "tops": []})

    def quiet(self, seconds):
        for _ in range(int(seconds // 10)):
            self.feed(0.01)

    def lines(self):
        return [c.args[0] for c in self.said.call_args_list]

    def test_ten_quiet_minutes_are_idle_with_one_line_to_start_and_one_to_end(self):
        self.quiet(590)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.assertEqual(self.lines(), [])
        self.quiet(800)
        self.assertEqual(cg.usage.idle_since(self.entry), 1000.0)
        self.assertEqual(self.lines(), ["idle t-7 lane=L: under 0.05 cores for 10m, may be waiting for a person or another program"])
        self.feed(0.05)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.assertNotIn("quiet", self.entry)
        self.assertEqual(self.lines()[1:], ["idle over t-7 lane=L after 23m: it is using CPU again"])

    def test_a_busy_reading_before_ten_minutes_starts_over_without_a_line(self):
        self.quiet(500)
        self.feed(0.5)
        self.quiet(500)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.assertEqual(self.lines(), [])

    def test_a_sample_that_finds_none_of_the_jobs_processes_is_unknown(self):
        self.quiet(590)
        self.t += 10
        cg.usage.cpu_update(self.entry, {"cpu_ns": 0, "t": self.t, "cores_now": 0.0, "unread": 1, "hidden": {}, "tops": [], "empty": True})
        self.assertNotIn("quiet", self.entry)
        self.quiet(590)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.assertEqual(self.lines(), [])

    def test_no_reading_is_unknown_and_not_idle(self):
        for hidden in ({}, None):
            self.quiet(600)
            self.feed(None, hidden=hidden)
            self.assertIsNone(cg.usage.idle_since(self.entry))
            self.feed(None)
        self.assertEqual([x.split(":")[1] for x in self.lines() if x.startswith("idle over")], [" no CPU reading"] * 2)

    def test_the_sleep_of_the_mac_is_not_idle_time(self):
        self.quiet(300)
        self.feed(0.0, step=8 * 3600.0)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.quiet(290)
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.quiet(10)
        self.assertEqual(self.t - cg.usage.idle_since(self.entry), 600.0)

    def test_readings_far_apart_never_add_up_to_idle(self):
        for _ in range(20):
            self.feed(0.0, step=61.0)
        self.assertIsNone(cg.usage.idle_since(self.entry))

    def test_a_clock_stepped_back_reads_as_no_figure(self):
        got = cg.usage.sample_job({"pids": [os.getpid()]}, cg.proctable.table(), prev={"cpu_ns": 0, "t": 500.0, "hidden": {}, "tops": []}, now=400.0)
        self.assertIsNone(got["cores_now"])

    def test_readings_taken_by_an_older_guard_start_the_stretch_over(self):
        self.quiet(700)
        self.t += 10.0
        self.entry["cpu_at"] = self.t
        self.assertIsNone(cg.usage.idle_since(self.entry))
        self.quiet(10)
        self.assertEqual(self.entry["quiet"]["secs"], 10.0)

    def test_a_failed_process_table_and_the_release_of_the_job_end_it(self):
        self.quiet(700)
        with mock.patch.object(cg.proctable, "table", side_effect=OSError("gone")), mock.patch.object(cg.log, "error"):
            cg.usage.measure({"running": [self.entry]}, self.t + 100)
        self.assertNotIn("quiet", self.entry)
        self.feed(None)
        self.quiet(700)
        cg.keeper.finish({}, self.entry)
        self.assertEqual(self.lines()[-1], "idle over t-7 lane=L after 11m: the job ended")

    def test_the_state_file_takes_the_field_adopted_or_not_and_stays_small(self):
        self.quiet(86400)
        run = dict(self.entry, who="", label="x", since="s", seq=1, adopted=True)
        cg.store._check_state({"running": [run], "queue": []})
        self.assertLess(len(json.dumps(run["quiet"])), 60)
        self.assertRaises(ValueError, cg.store._check_state, {"running": [dict(run, quiet={"secs": -1, "at": 1})], "queue": []})

    def test_status_says_it_on_the_jobs_line_and_in_the_json(self):
        self.quiet(1400)
        ctx = {"config": cg.store.default_config(), "pool": 8, "used": {"t-7": 0.0}, "starting": []}
        row = cg.status.running_core(ctx, dict(self.entry, who="", label="x", since="s"))
        self.assertTrue(row["idle_since"].startswith("1969-12-31T") or row["idle_since"].startswith("1970-01-01T"), row["idle_since"])
        self.assertEqual(cg.say.idle_text(23 * 60 + 5), "idle for 23m, may be waiting for a person or another program")
        self.assertEqual(cg.say.idle_text(9000), "idle for 2h30m, may be waiting for a person or another program")


if __name__ == "__main__":
    unittest.main()
