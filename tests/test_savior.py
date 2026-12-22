import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from helpers import GuardCase, load_cli_module

cg = load_cli_module()
savior = cg.savior
proctable = cg.proctable
knobs = cg.knobs
errors = cg.errors

APP_REL = os.path.join("CPU Savior.app", "Contents", "MacOS", "CPU Savior")
ABSENT = {"CPU_GUARD_APP": "absent"}


class Detection(unittest.TestCase):
    def test_only_the_app_executable_path_matches(self):
        self.assertTrue(savior.is_app_path("/Applications/CPU Savior.app/Contents/MacOS/CPU Savior"))
        self.assertTrue(savior.is_app_path("/Users/x/dev/copy/CPU Savior.app/Contents/MacOS/CPU Savior"))
        self.assertFalse(savior.is_app_path("/Applications/CPU Savior.app/Contents/MacOS/CPU Savior Helper"))
        self.assertFalse(savior.is_app_path("/Applications/CPU Savior.app/Contents/Resources/CPU Savior"))
        self.assertFalse(savior.is_app_path("/usr/bin/CPU Savior"))
        self.assertFalse(savior.is_app_path("CPU Savior"))
        self.assertFalse(savior.is_app_path(None))

    def test_a_process_running_from_the_app_path_is_seen_by_libproc(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="savior-app-"))
        self.addCleanup(shutil.rmtree, d, True)
        exe = os.path.join(d, APP_REL)
        os.makedirs(os.path.dirname(exe))
        shutil.copyfile("/bin/sleep", exe)
        os.chmod(exe, 0o755)
        subprocess.run(["codesign", "--force", "--sign", "-", exe], capture_output=True, check=True, timeout=60)
        p = subprocess.Popen([exe, "30"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        self.assertIn(p.pid, proctable.all_pids())
        self.assertEqual(proctable.exe_path(p.pid), exe)
        self.assertTrue(savior.is_app_path(proctable.exe_path(p.pid)))
        self.assertTrue(savior.scan())

    def test_the_knob_reads_running_absent_and_file(self):
        with mock.patch.dict(os.environ, {"CPU_GUARD_APP": ""}):
            self.assertEqual(knobs.app_mode(), ("detect", None))
        with mock.patch.dict(os.environ, {"CPU_GUARD_APP": "running"}):
            self.assertEqual(knobs.app_mode(), ("running", None))
        with mock.patch.dict(os.environ, {"CPU_GUARD_APP": "absent"}):
            self.assertEqual(knobs.app_mode(), ("absent", None))
        with mock.patch.dict(os.environ, {"CPU_GUARD_APP": "file:/tmp/flag"}):
            self.assertEqual(knobs.app_mode(), ("file", "/tmp/flag"))
        for bad in ("maybe", "file:", "Running"):
            with mock.patch.dict(os.environ, {"CPU_GUARD_APP": bad}):
                with self.assertRaises(errors.GuardError):
                    knobs.app_mode()


class NoAppPassesThrough(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_APP"] = "absent"

    def test_run_passes_the_command_through_with_its_exit_code(self):
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "exit 7")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (7, "", ""))

    def test_run_passes_output_and_failures_through(self):
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo out; echo err >&2; exit 3")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (3, "out\n", "err\n"))
        r = self.cli("run", "--lane", "R", "--", "no-such-command-a044")
        self.assertEqual(r.returncode, 127)
        self.assertIn("command not found", r.stderr)

    def test_enter_prints_nothing_and_takes_no_slot(self):
        r = self.cli("enter", "--lane", "L", "--holder", str(os.getpid()), "--cores", "4")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        s = self.status()
        self.assertEqual((s["running"], s["queue"]), ([], []))

    def test_read_and_admin_commands_still_work(self):
        self.assertEqual(self.cli("status").returncode, 0)
        self.assertEqual(self.cli("status", "--json").returncode, 0)
        self.assertEqual(self.cli("procs").returncode, 0)
        self.assertEqual(self.cli("pool", "set", "3").returncode, 0)
        self.assertEqual(self.status()["pool"], 3)


class AppGatesAgain(GuardCase):
    def test_run_is_gated_while_the_app_runs(self):
        self.env["CPU_GUARD_APP"] = "running"
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo ran")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ran"))
        self.assertIn("CPU Savior: you're in", r.stderr)


class WaiterLeaves(GuardCase):
    poll = "0.2"

    def test_a_waiter_leaves_on_its_next_tick_when_the_app_goes(self):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env["CPU_GUARD_APP"] = "file:" + flag
        self.assertEqual(self.cli("pool", "set", "1").returncode, 0)
        self.assertEqual(self.cli("pool", "set-ceiling", "1.0").returncode, 0)
        holder = self.popen_cli("run", "--lane", "A", "--", "sleep", "20")
        self.wait_until(lambda: len(self.status()["running"]) == 1)
        waiter = self.popen_cli("run", "--lane", "B", "--", "sh", "-c", "echo waiter-ran")
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        os.remove(flag)
        out, err = waiter.communicate(timeout=20)
        self.assertEqual((waiter.returncode, out.strip()), (0, "waiter-ran"))
        s = self.status()
        self.assertEqual(s["queue"], [])
        self.assertEqual([r["lane"] for r in s["running"]], ["A"])
        log = self.log_text()
        self.assertEqual(log.count("CPU Savior app is gone"), 1)
        self.assertNotIn("left line", log)
        self.assertIsNone(holder.poll())

    def test_gating_returns_as_soon_as_the_app_is_back(self):
        flag = os.path.join(self.work, "app-flag")
        self.env["CPU_GUARD_APP"] = "file:" + flag
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo passed")
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr), (0, "passed", ""))
        open(flag, "w").close()
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo gated")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "gated"))
        self.assertIn("CPU Savior: you're in", r.stderr)
        self.assertIn("CPU Savior app is back", self.log_text())


class OneLinePerChange(GuardCase):
    def test_one_log_line_per_change_not_per_job(self):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env["CPU_GUARD_APP"] = "file:" + flag
        seq = [True, False, False, True, True]
        for want in seq:
            if want:
                open(flag, "w").close()
            elif os.path.exists(flag):
                os.remove(flag)
            r = self.cli("run", "--lane", "R", "--", "true")
            self.assertEqual(r.returncode, 0, r.stderr)
        lines = [ln for ln in self.log_text().splitlines() if "CPU Savior app is" in ln]
        self.assertEqual([("back" in ln, "gone" in ln) for ln in lines], [(True, False), (False, True), (True, False)])
        self.assertEqual(len(lines), 3)


class BrokenKnob(GuardCase):
    def test_a_bad_knob_fails_open_with_a_logged_line(self):
        self.env["CPU_GUARD_APP"] = "maybe"
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo ran; exit 3")
        self.assertEqual((r.returncode, r.stdout.strip()), (3, "ran"))
        self.assertIn("treating the app as absent", self.log_text())
        self.assertIn("CPU_GUARD_APP='maybe'", self.log_text())


if __name__ == "__main__":
    unittest.main()
