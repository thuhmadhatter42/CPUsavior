import json
import os
import shlex
import subprocess
import time
import unittest

from helpers import CLI, HOOK, PY, GuardCase


class Closed(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        for args in (("pool", "set", "1"), ("pool", "set-ceiling", "1.0")):
            self.assertEqual(self.cli(*args).returncode, 0)

    def occupy(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "first", "--holder", str(h.pid), "--cores", "1")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)

    def waiter(self, *close):
        h = self.holder()
        p = self.popen_cli("enter", "--lane", "second", "--cores", "1", "--holder", str(h.pid))
        for name in close:
            getattr(p, name).close()
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(0.5)
        self.assertIsNone(p.poll())
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        p.wait(timeout=15)
        return p

    def released_once(self, p):
        self.assertEqual(p.returncode, 0)
        s = self.status()
        self.assertEqual((s["running"], s["queue"]), ([], []))
        log = self.log_text()
        self.assertEqual(log.count("stdout closed"), 1)
        self.assertIn("release t-2", log)
        self.assertIn("cause=unread", log)
        self.assertNotIn("enter failed", log)

    def test_enter_whose_stdout_closes_in_line_gives_the_slot_back(self):
        self.occupy()
        self.released_once(self.waiter("stdout"))

    def test_enter_with_both_pipes_closed_gives_the_slot_back(self):
        self.occupy()
        self.released_once(self.waiter("stdout", "stderr"))

    def shell(self, words, redirect):
        line = " ".join(shlex.quote(w) for w in [PY, CLI] + list(words))
        return subprocess.run(["/bin/sh", "-c", "exec %s %s" % (line, redirect)], capture_output=True, text=True, env=self.env, timeout=60)

    def test_enter_started_with_no_stdout_holds_no_slot(self):
        h = self.holder()
        r = self.shell(["enter", "--lane", "L", "--holder", str(h.pid)], ">&-")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.status()["running"], [])
        self.assertEqual(self.log_text().count("stdout closed"), 1)

    def test_enter_started_with_no_stderr_keeps_its_slot(self):
        h = self.holder()
        r = self.shell(["enter", "--lane", "L", "--holder", str(h.pid), "--cores", "1"], "2>&-")
        self.assertEqual(r.returncode, 0)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)
        self.assertEqual(len(self.status()["running"]), 1)

    def job(self):
        mark = os.path.join(self.work, "mark")
        return mark, ["/bin/sh", "-c", 'echo "$CPU_GUARD_JOBS $CPU_GUARD_TICKET" > "$0"; exit 7', mark]

    def ran_in_its_slot(self, mark, rc, ticket):
        self.assertEqual(rc, 7)
        with open(mark) as f:
            self.assertEqual(f.read().split(), ["1", ticket])
        self.assertEqual(self.status()["running"], [])
        self.assertNotIn("ungated", self.log_text())

    def test_run_whose_pipes_close_in_line_keeps_its_place_and_limit(self):
        self.occupy()
        mark, job = self.job()
        p = self.popen_cli("run", "--lane", "second", "--cores", "1", "--", *job)
        p.stdout.close()
        p.stderr.close()
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(0.5)
        self.assertIsNone(p.poll())
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        p.wait(timeout=20)
        self.ran_in_its_slot(mark, p.returncode, "t-2")
        self.assertEqual(self.log_text().count("stderr closed"), 1)

    def test_run_started_with_no_stdout_or_stderr_runs_in_its_slot(self):
        mark, job = self.job()
        r = self.shell(["run", "--lane", "L", "--cores", "1", "--"] + job, ">&- 2>&-")
        self.ran_in_its_slot(mark, r.returncode, "t-1")

    def test_a_missing_command_still_exits_127_with_stderr_gone(self):
        p = self.popen_cli("run", "--lane", "L", "--", "no-such-command-a047")
        p.stderr.close()
        p.wait(timeout=20)
        self.assertEqual(p.returncode, 127)
        self.assertEqual(self.status()["running"], [])

    def test_status_with_stdout_gone_exits_0_and_logs_one_line(self):
        for args in (("status",), ("status", "--json")):
            r, w = os.pipe()
            os.close(r)
            try:
                got = subprocess.run([PY, CLI] + list(args), stdout=w, stderr=subprocess.PIPE, text=True, env=self.env, timeout=60)
            finally:
                os.close(w)
            self.assertEqual((got.returncode, got.stderr), (0, ""))
        self.assertEqual(self.log_text().count("stdout closed"), 2)
        self.assertNotIn("status failed", self.log_text())

    def test_the_door_with_stdout_gone_exits_0_and_logs_one_line(self):
        data = json.dumps({"tool_name": "Bash", "session_id": "54a32719", "cwd": self.work, "tool_input": {"command": "make -j8"}})
        r, w = os.pipe()
        os.close(r)
        try:
            got = subprocess.run(["/bin/sh", HOOK], input=data, stdout=w, stderr=subprocess.PIPE, text=True, env=self.env, timeout=60)
        finally:
            os.close(w)
        self.assertEqual((got.returncode, got.stderr), (0, ""))
        self.assertEqual(self.log_text("door-errors.log").count("the answer could not be written"), 1)


if __name__ == "__main__":
    unittest.main()
