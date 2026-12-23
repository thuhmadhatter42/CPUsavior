import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from helpers import GuardCase, load_cli_module

cg = load_cli_module()
savior = cg.savior
proctable = cg.proctable
knobs = cg.knobs
errors = cg.errors

STAND_IN = os.path.join("stand-in", "app-probe")
STAND_IN_SUFFIX = "/" + STAND_IN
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

    def test_a_process_running_from_the_stand_in_path_is_seen_by_libproc(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="savior-probe-"))
        self.addCleanup(shutil.rmtree, d, True)
        exe = os.path.join(d, STAND_IN)
        os.makedirs(os.path.dirname(exe))
        shutil.copyfile("/bin/sleep", exe)
        os.chmod(exe, 0o755)
        subprocess.run(["codesign", "--force", "--sign", "-", exe], capture_output=True, check=True, timeout=60)
        p = subprocess.Popen([exe, "30"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        with mock.patch.object(savior, "APP_SUFFIX", STAND_IN_SUFFIX):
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

    def line_of_two(self, gone):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env.update(CPU_GUARD_APP="file:" + flag, CPU_GUARD_APP_GONE=gone)
        self.assertEqual(self.cli("pool", "set", "1").returncode, 0)
        self.assertEqual(self.cli("pool", "set-ceiling", "1.0").returncode, 0)
        gate = os.path.join(self.work, "gate")
        holder = self.popen_cli("run", "--lane", "A", "--", "sh", "-c", "while [ ! -e '%s' ]; do sleep 0.2; done" % gate)
        self.wait_until(lambda: len(self.status()["running"]) == 1)
        waiter = self.popen_cli("run", "--lane", "B", "--", "sh", "-c", "echo waiter-ran")
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        return flag, gate, holder, waiter

    def test_an_app_that_restarts_keeps_every_waiter_in_line(self):
        flag, gate, holder, waiter = self.line_of_two("60")
        os.remove(flag)
        self.wait_until(lambda: "CPU Savior app is gone" in self.log_text())
        time.sleep(2)
        self.assertIsNone(waiter.poll())
        self.assertEqual([q["lane"] for q in self.status()["queue"]], ["B"])
        open(flag, "w").close()
        self.wait_until(lambda: "CPU Savior app is back" in self.log_text())
        self.assertIsNone(waiter.poll())
        open(gate, "w").close()
        out, err = waiter.communicate(timeout=30)
        self.assertEqual((waiter.returncode, out.strip()), (0, "waiter-ran"))
        self.assertIn("you're in", err)
        self.assertEqual(holder.wait(timeout=30), 0)

    def test_two_short_gaps_do_not_add_up(self):
        clock = [100.0]
        app = [False]
        with mock.patch.object(savior, "present", lambda: app[0]), mock.patch.object(savior.time, "monotonic", lambda: clock[0]), mock.patch.dict(os.environ, {"CPU_GUARD_APP_GONE": "15"}):
            watch = savior.Watch()
            self.assertFalse(watch.left())
            clock[0] = 114.0
            self.assertFalse(watch.left())
            app[0] = True
            self.assertFalse(watch.left())
            app[0] = False
            self.assertFalse(watch.left())
            clock[0] = 128.0
            self.assertFalse(watch.left())
            clock[0] = 129.0
            self.assertTrue(watch.left())

    def test_a_waiter_leaves_when_the_app_stays_gone(self):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env.update(CPU_GUARD_APP="file:" + flag, CPU_GUARD_APP_GONE="1")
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
        self.assertIn("lane=B left the line and starts ungated: the CPU Savior app stayed gone", log)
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


class FailedCheckLogsOnce(GuardCase):
    def test_a_bad_knob_logs_one_line_per_change_across_many_jobs(self):
        self.env["CPU_GUARD_APP"] = "maybe"
        for _ in range(5):
            r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo ran")
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ran"))
        self.assertEqual(self.log_text().count("treating the app as absent"), 1)
        self.env["CPU_GUARD_APP"] = "running"
        self.assertEqual(self.cli("run", "--lane", "R", "--", "true").returncode, 0)
        self.env["CPU_GUARD_APP"] = "maybe"
        for _ in range(3):
            self.assertEqual(self.cli("run", "--lane", "R", "--", "true").returncode, 0)
        self.assertEqual(self.log_text().count("treating the app as absent"), 2)
        self.assertEqual(self.log_text().count("CPU_GUARD_APP='maybe'"), 2)


class ManyJobsAtOnce(GuardCase):
    def run_ten(self):
        procs = [self.popen_cli("run", "--lane", "R%d" % i, "--", "true") for i in range(10)]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)

    def test_ten_jobs_at_the_change_log_one_gone_and_one_back(self):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env["CPU_GUARD_APP"] = "file:" + flag
        self.assertEqual(self.cli("run", "--lane", "R", "--", "true").returncode, 0)
        os.remove(flag)
        self.run_ten()
        self.assertEqual(self.log_text().count("CPU Savior app is gone"), 1)
        backs = self.log_text().count("CPU Savior app is back")
        open(flag, "w").close()
        self.run_ten()
        log = self.log_text()
        self.assertEqual(log.count("CPU Savior app is gone"), 1)
        self.assertEqual(log.count("CPU Savior app is back") - backs, 1)


class UnreadablePid(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="savior-gone-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        patch = mock.patch.object(savior, "APP_SUFFIX", STAND_IN_SUFFIX)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, exe):
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        shutil.copyfile("/bin/sleep", exe)
        os.chmod(exe, 0o755)
        subprocess.run(["codesign", "--force", "--sign", "-", exe], capture_output=True, check=True, timeout=60)
        subprocess.run([exe, "0"], check=True, timeout=60)
        p = subprocess.Popen([exe, "30"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def deleted_process(self, name):
        exe = os.path.join(self.d, name, "sleep")
        p = self.start(exe)
        time.sleep(0.5)
        os.remove(exe)
        time.sleep(0.2)
        self.assertIsNone(p.poll(), "the system killed the process whose file was deleted")
        return p

    def test_a_pid_whose_executable_was_deleted_is_skipped_and_the_scan_goes_on(self):
        first = self.deleted_process("one")
        app = self.start(os.path.join(self.d, STAND_IN))
        last = self.deleted_process("two")
        real = proctable.exe_path

        def gone(pid):
            if pid in (first.pid, last.pid):
                raise errors.GuardError("the path of pid %d could not be read: its executable was deleted" % pid)
            return real(pid)

        with mock.patch.object(proctable, "exe_path", gone):
            with mock.patch.object(proctable, "all_pids", return_value=[first.pid, app.pid, last.pid]):
                self.assertTrue(savior.scan())
            with mock.patch.object(proctable, "all_pids", return_value=[first.pid, last.pid]):
                self.assertFalse(savior.scan())
            with mock.patch.object(proctable, "all_pids", return_value=[last.pid, app.pid]):
                self.assertTrue(savior.scan())

    def test_a_pid_whose_path_cannot_be_read_for_any_reason_is_skipped(self):
        app = self.start(os.path.join(self.d, STAND_IN))
        real = proctable.exe_path

        def broken(pid):
            if pid == 4242:
                raise errors.GuardError("the path of pid 4242 could not be read: returned 0, Operation not permitted")
            return real(pid)

        with mock.patch.object(proctable, "all_pids", return_value=[4242, app.pid]), \
                mock.patch.object(proctable, "exe_path", side_effect=broken):
            self.assertTrue(savior.scan())

    def test_a_process_list_that_cannot_be_read_is_a_failed_check(self):
        with mock.patch.object(proctable, "all_pids", side_effect=errors.GuardError("the process list could not be read")):
            with self.assertRaises(errors.GuardError):
                savior.scan()


class DeletedAndForeignApp(UnreadablePid):
    def test_a_running_app_whose_executable_was_deleted_is_still_present(self):
        app = self.deleted_process("stand-in-parent")
        exe = os.path.join(self.d, "stand-in-parent", "sleep")
        try:
            self.assertEqual(proctable.exe_path(app.pid), exe)
        except errors.GuardError:
            pass
        self.assertEqual(proctable.exec_path(app.pid), exe)
        with mock.patch.object(savior, "APP_SUFFIX", "/stand-in-parent/sleep"), \
                mock.patch.object(proctable, "all_pids", return_value=[app.pid]):
            self.assertTrue(savior.scan())

    def test_another_users_app_does_not_count(self):
        app = self.start(os.path.join(self.d, STAND_IN))
        self.assertEqual(proctable.uid_of(app.pid), os.getuid())
        with mock.patch.object(proctable, "all_pids", return_value=[app.pid]):
            self.assertTrue(savior.scan())
            with mock.patch.object(proctable, "uid_of", return_value=os.getuid() + 1):
                self.assertFalse(savior.scan())


class Cache(unittest.TestCase):
    def test_one_reading_serves_a_second_then_it_reads_again(self):
        savior.reset()
        self.addCleanup(savior.reset)
        clock = [100.0]
        with mock.patch.object(savior, "reading", side_effect=[True, False]) as reading, \
                mock.patch.object(savior, "record"), mock.patch.object(savior.time, "monotonic", lambda: clock[0]):
            self.assertTrue(savior.present())
            clock[0] = 100.9
            self.assertTrue(savior.present())
            self.assertEqual(reading.call_count, 1)
            clock[0] = 101.1
            self.assertFalse(savior.present())
            self.assertEqual(reading.call_count, 2)


class AnyFailedCheck(GuardCase):
    def test_an_os_error_from_the_check_logs_a_line_and_the_job_runs(self):
        saved = dict((s, signal.getsignal(s)) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
        self.addCleanup(lambda: [signal.signal(s, h) for s, h in saved.items()])
        savior.reset()
        self.addCleanup(savior.reset)
        with mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home}), \
                mock.patch.object(savior, "reading", side_effect=OSError("table gone")):
            self.assertEqual(cg.main(["run", "--lane", "R", "--", "sh", "-c", "exit 3"]), 3)
        self.assertIn("treating the app as absent: OSError: table gone", self.log_text())


if __name__ == "__main__":
    unittest.main()
