import os
import subprocess
import sys
import time
import unittest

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
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.wait_until(lambda: p.pid in cg.proctable.table())
            self.assertEqual(cg.proctable.table()[p.pid]["ppid"], os.getpid())
        finally:
            p.kill()
            p.wait()
        self.assertNotIn(p.pid, cg.proctable.table())

    def test_rusage_reads_cpu_and_footprint_of_this_process(self):
        a = cg.proctable.rusage(os.getpid())
        sum(i * i for i in range(2 * 10 ** 6))
        b = cg.proctable.rusage(os.getpid())
        self.assertGreater(a["footprint"], 1 << 20)
        self.assertGreater(b["cpu_ns"], a["cpu_ns"])

    def test_rusage_is_none_for_a_process_it_may_not_read_or_that_is_gone(self):
        self.assertIsNone(cg.proctable.rusage(1))
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.assertIsNone(cg.proctable.rusage(p.pid))


class SampleJob(GuardCase):
    def test_a_job_with_a_busy_child_reads_memory_and_cores(self):
        code = "import time\nt=time.time()\nwhile time.time()-t<30: pass"
        p = subprocess.Popen([sys.executable, "-c", code])
        try:
            time.sleep(0.3)
            entry = {"pids": [os.getpid()]}
            a = cg.usage.sample_job(entry, cg.proctable.table())
            self.assertIsNone(a["cores_now"])
            before = helpers.cpu_seconds(p.pid)
            self.wait_until(lambda: helpers.cpu_seconds(p.pid) - before >= 0.6, timeout=25)
            b = cg.usage.sample_job(entry, cg.proctable.table(), prev=a)
            used_s = (b["cpu_ns"] - a["cpu_ns"]) / 1e9
            self.assertGreater(b["mem_now"], 0)
            self.assertGreater(used_s, 0.5)
            self.assertEqual(b["cores_now"], round(used_s / (b["t"] - a["t"]), 2))
            self.assertLess(b["cores_now"], 8)
        finally:
            p.kill()
            p.wait()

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


if __name__ == "__main__":
    unittest.main()
