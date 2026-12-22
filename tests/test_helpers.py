import os
import signal
import subprocess
import sys
import time
import unittest

import helpers


class PyBinCleanup(unittest.TestCase):
    def test_the_pybin_folder_is_removed_when_the_test_process_ends(self):
        code = "import sys; sys.path.insert(0, %r); import helpers; print(helpers.py_bin_dir())" % os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = r.stdout.strip().splitlines()[-1]
        self.assertTrue(os.path.basename(d).startswith("pybin-"), d)
        self.assertEqual(os.path.dirname(d), helpers.TMPROOT)
        self.assertFalse(os.path.exists(d), "left behind: " + d)


class SignalReap(unittest.TestCase):
    def test_a_runner_stopped_by_a_signal_takes_its_spawned_children_with_it(self):
        code = ("import sys, time; sys.path.insert(0, %r); import helpers; "
                "p = helpers.spawn([helpers.PY, '-c', helpers.SLEEP_CODE]); print(p.pid, flush=True); time.sleep(30)"
                % os.path.dirname(os.path.abspath(__file__)))
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            runner = helpers.spawn([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
            self.addCleanup(helpers.reap, runner)
            self.addCleanup(runner.stdout.close)
            child = int(runner.stdout.readline())
            self.addCleanup(self.kill_group, child)
            runner.send_signal(sig)
            runner.wait(timeout=30)
            end = time.time() + 15
            while time.time() < end and self.running(child):
                time.sleep(0.05)
            self.assertFalse(self.running(child), "%s left child %d behind" % (signal.Signals(sig).name, child))

    def running(self, pid):
        return helpers.ps_field(pid, "stat")[:1] not in ("", "Z")

    def kill_group(self, pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass


if __name__ == "__main__":
    unittest.main()
