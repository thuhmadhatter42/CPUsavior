import os
import signal
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase, HOOK, ROOT

door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_for_wrapper")

SHELLS = [s for s in ("/bin/sh", "/bin/bash", "/bin/zsh") if os.path.exists(s)]


class Wrapper(GuardCase):
    def fake_cli(self, name, body):
        return self.write(name, "#!/bin/sh\n" + body, 0o755)

    def wrapped(self, cli_file, command='echo "ran-$CPU_GUARD_JOBS"'):
        return door.gated_command(cli_file, "lane", "--cores 2 ", "abcd1234", "label", command)

    def go(self, shell, line):
        r = subprocess.run([shell, "-c", line + "; echo rc=$?"], capture_output=True, text=True, env=self.env, timeout=30)
        return r

    def test_the_shells_under_test_exist(self):
        self.assertEqual(SHELLS, ["/bin/sh", "/bin/bash", "/bin/zsh"])

    def test_a_granted_slot_runs_the_command_with_the_exports(self):
        cli = self.fake_cli("granted", 'echo "export CPU_GUARD_JOBS=3"\n')
        for shell in SHELLS:
            r = self.go(shell, self.wrapped(cli))
            self.assertEqual(r.stdout.split(), ["ran-3", "rc=0"], (shell, r.stdout, r.stderr))

    def test_a_killed_waiter_stops_the_command(self):
        cli = self.fake_cli("killed", "kill -9 $$\n")
        for shell in SHELLS:
            r = self.go(shell, self.wrapped(cli))
            self.assertNotIn("ran-", r.stdout, shell)
            self.assertEqual(r.stdout.split(), ["rc=137"], (shell, r.stdout, r.stderr))

    def test_an_interrupted_waiter_stops_the_command_with_its_code(self):
        cli = self.fake_cli("interrupted", 'echo "exit 143"\nexit 143\n')
        for shell in SHELLS:
            r = self.go(shell, self.wrapped(cli))
            self.assertEqual(r.stdout.split(), ["rc=143"], (shell, r.stdout))

    def test_a_broken_cli_fails_open(self):
        broken = self.fake_cli("broken", 'echo "Traceback: boom" >&2\nexit 1\n')
        silent = self.fake_cli("silent", "exit 0\n")
        failing = self.fake_cli("failing", "exit 127\n")
        for shell in SHELLS:
            for cli in (broken, silent, failing):
                r = self.go(shell, self.wrapped(cli))
                self.assertEqual(r.stdout.split(), ["ran-", "rc=0"], (shell, cli, r.stdout, r.stderr))

    def test_a_missing_cli_fails_open(self):
        gone = os.path.join(self.work, "no-such-cpu-guard")
        for shell in SHELLS:
            r = self.go(shell, self.wrapped(gone))
            self.assertEqual(r.stdout.split(), ["ran-", "rc=0"], (shell, r.stdout, r.stderr))

    def test_a_cli_that_crashes_with_a_segfault_fails_open(self):
        for code in (139, 134, 1, 126, 127, 255, 128, 131):
            cli = self.fake_cli("crash%d" % code, "exit %d\n" % code)
            for shell in SHELLS:
                r = self.go(shell, self.wrapped(cli))
                self.assertEqual(r.stdout.split(), ["ran-", "rc=0"], (shell, code, r.stdout, r.stderr))

    def test_only_the_signals_a_killed_waiter_gets_stop_the_command(self):
        for code in (129, 130, 137, 143):
            cli = self.fake_cli("sig%d" % code, "exit %d\n" % code)
            for shell in SHELLS:
                r = self.go(shell, self.wrapped(cli))
                self.assertEqual(r.stdout.split(), ["rc=%d" % code], (shell, code, r.stdout, r.stderr))

    def test_a_command_chain_after_a_stopped_waiter_does_not_run_the_heavy_part(self):
        cli = self.fake_cli("killed2", "kill -9 $$\n")
        for shell in SHELLS:
            r = self.go(shell, self.wrapped(cli, "echo heavy"))
            self.assertNotIn("heavy", r.stdout)

    def test_the_real_waiter_killed_in_line_stops_the_real_command(self):
        marker = os.path.join(self.work, "ran")
        for shell in SHELLS:
            self.cli("pool", "set", "8")
            self.cli("pool", "set-ceiling", "1")
            holder = self.holder()
            first = self.cli("enter", "--lane", "A", "--holder", str(holder.pid), "--cores", "8")
            self.assertIn("CPU_GUARD_TICKET", first.stdout, first.stderr)
            line = door.gated_command(os.path.join(ROOT, "bin", "cpu-guard"), "B", "--cores 8 ", "abcd1234", "label", "touch %s" % marker)
            p = self.spawn([shell, "-c", line + "; echo rc=$?"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
            self.wait_until(lambda: self.status()["queue"])
            waiter = self.wait_until(lambda: self.waiter_pid())
            os.kill(waiter, signal.SIGKILL)
            out, err = p.communicate(timeout=20)
            self.assertFalse(os.path.exists(marker), (shell, out, err))
            self.assertEqual(out.split(), ["rc=137"], (shell, out, err))
            self.cli("leave", "--ticket", first.stdout.split("CPU_GUARD_TICKET=")[1].split()[0])

    def waiter_pid(self):
        import json
        with open(os.path.join(self.home, "state.json")) as f:
            q = json.load(f)["queue"]
        return q[0]["waiter"] if q else None


if __name__ == "__main__":
    unittest.main()
