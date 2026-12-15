import glob
import json
import os
import signal
import subprocess
import time
import unittest

import fakepeer
import helpers
from fakepeer import PeerCase


class RouteAndRun(PeerCase):
    def make_started(self):
        return glob.glob(os.path.join(self.rhome, "**", "started"), recursive=True)

    def room(self):
        t0 = time.time()
        self.status()
        return max(20.0, 60.0 * (time.time() - t0))

    def test_a_job_runs_on_the_peer_and_the_temp_folder_is_gone(self):
        hog = self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hello from " + self.rhome, r.stdout.replace("/private", ""))
        self.assertNotIn("__CPU_SAVIOR_RC", r.stdout)
        self.assertEqual(self.remote_temp(), [])
        self.assertEqual(self.status()["cleanup_pending"], 0)
        hog.terminate()

    def test_the_exit_code_of_the_remote_job_is_the_job_exit_code(self):
        fakebin = os.path.join(self.rhome, "fakebin")
        for name, code in (("swift", 3), ("cargo", 0)):
            fakepeer.write_exec(os.path.join(fakebin, name), "#!/bin/sh\necho %s-ran-here\nexit %d\n" % (name, code))
        self.hog()
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--", "swift", "test", cwd=self.repo)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "swift-ran-here\n")
        self.assertEqual(self.remote_temp(), [])
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--", "cargo", "test", cwd=self.repo)
        self.assertEqual((r.returncode, r.stdout), (0, "cargo-ran-here\n"))

    def test_a_missing_sentinel_is_255_lost_and_never_rerun(self):
        open(os.path.join(self.rhome, "drop-sentinel"), "w").close()
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 255)
        self.assertIn("lost the connection to sofia", r.stderr)
        self.assertEqual(r.stdout.count("hello from"), 1)
        self.assertEqual(self.remote_temp(), [])

    def test_the_status_shows_the_phase_and_times_while_it_runs(self):
        with open(os.path.join(self.repo, "Makefile"), "w") as f:
            f.write("check:\n\t@touch started; sleep 30\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "commit", "-aqm", "y", "--author=t <t@t>"], env=dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        self.hog()
        room = self.room()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        row = self.wait_until(lambda: [r for r in self.status()["running"] if r["host"] == "sofia" and r["remote"]["phase"] == "running"], timeout=room)[0]
        self.assertEqual((row["cores"], row["remote"]["peer"], row["remote"]["cores"]), (0, "sofia", 1))
        self.assertEqual((row["mem_need_gb"], row["mem_source"], row["mem_now_gb"]), (2.0, "default", None))
        self.wait_until(self.make_started, timeout=room)
        self.assertGreaterEqual(row["remote"]["transfer_s"], 0)
        s = self.status()
        self.assertEqual(s["peers"][0]["used_cores"], 1.0)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=room)

    def test_an_interrupted_job_is_cleaned_and_leaves_the_line(self):
        with open(os.path.join(self.repo, "Makefile"), "w") as f:
            f.write("check:\n\t@touch started; sleep 30\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "commit", "-aqm", "y", "--author=t <t@t>"], env=dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        self.hog()
        room = self.room()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: [r for r in self.status()["running"] if r["host"] == "sofia" and r["remote"]["phase"] == "running"], timeout=room)
        self.wait_until(self.make_started, timeout=room)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=room), 143)
        self.assertEqual(self.remote_temp(), [])
        self.assertEqual([r["host"] for r in self.status()["running"]], [self.status()["host"]])

    def test_a_failed_cleanup_is_counted_and_retried_by_refresh(self):
        open(os.path.join(self.rhome, "trash-fails"), "w").close()
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.remote_temp()), 1)
        s = self.status()
        self.assertEqual(s["cleanup_pending"], 1)
        refused = self.cli("link", "rm", "sofia")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("temp folder", refused.stderr)
        os.remove(os.path.join(self.rhome, "trash-fails"))
        self.ok("link", "refresh", "sofia")
        self.assertEqual(self.remote_temp(), [])
        self.assertEqual(self.status()["cleanup_pending"], 0)
        self.ok("link", "rm", "sofia")

    def test_only_declared_results_come_back(self):
        self.ok("lane", "set", "repo", "--cores", "1")
        self.hog()
        r = self.job("--return", "out/report.txt")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(os.path.join(self.repo, "out", "report.txt")).read(), "report\n")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "out", "other.txt")))

    def test_a_lane_return_glob_is_copied_back(self):
        config_path = os.path.join(self.home, "config.json")
        self.ok("lane", "set", "repo", "--cores", "1")
        with open(config_path) as f:
            config = json.load(f)
        config["lanes"]["repo"]["offload_return"] = ["out/*.log"]
        with open(config_path, "w") as f:
            json.dump(config, f)
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "out", "a.log")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "out", "report.txt")))

    def test_a_return_path_outside_the_repo_is_refused(self):
        for bad in ("/etc/passwd", "../x", "a b"):
            r = self.job("--return", bad)
            self.assertEqual(r.returncode, 2, bad)

    def test_an_unreachable_peer_never_fails_the_job(self):
        open(os.path.join(self.rhome, "unreachable"), "w").close()
        self.hog(4)
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        p = self.ok("link", "refresh", "sofia")
        self.assertIn("away, Tailscale down", p.stdout)

    def test_a_failed_copy_falls_back_to_this_mac(self):
        self.ok("link", "refresh", "sofia")
        open(os.path.join(self.rhome, "rsync-fails"), "w").close()
        self.hog(4)
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        self.assertIn("waiting for a slot on this Mac", r.stderr)
        self.assertEqual(self.remote_temp(), [])


class Switches(PeerCase):
    def stays_here(self, *extra):
        self.hog(4)
        r = self.job(*extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)

    def test_the_global_switch_off_keeps_every_job_here(self):
        self.ok("link", "sofia", "off")
        self.stays_here()

    def test_the_job_flag_no_keeps_it_here(self):
        self.stays_here("--sofia", "no")

    def test_the_lane_setting_no_keeps_it_here(self):
        self.ok("lane", "set", "repo", "--sofia", "no")
        self.stays_here()

    def test_default_off_keeps_it_here_but_the_job_flag_yes_goes(self):
        self.ok("link", "set-default", "off")
        self.stays_here()
        hog = self.hog()
        r = self.job("--sofia", "yes")
        self.assertIn(self.rhome, r.stdout.replace("/private", ""))
        hog.terminate()

    def test_a_job_flag_yes_does_not_force_an_xcode_job_across(self):
        self.hog(4)
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--sofia", "yes", "--", "xcodebuild", "-version", cwd=self.repo)
        self.assertNotIn(self.rhome, r.stdout)


class PeerCap(PeerCase):
    peer_env = {"CPU_GUARD_FAKE_CPU": "80,10,10", "CPU_GUARD_FAKE_LOAD": "0", "CPU_GUARD_FAKE_MEMORY": "1", "CPU_GUARD_FAKE_MEM_AVAIL": "20"}

    def test_a_peer_already_over_the_cap_gets_nothing(self):
        self.hog()
        r = self.cli("link", "check", "sofia")
        self.assertEqual(r.returncode, 0, r.stderr)
        job = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        time.sleep(3)
        self.assertIsNone(job.poll())
        s = self.status()
        self.assertEqual([r["host"] for r in s["running"]], [s["host"]])
        self.assertEqual(s["queue"][0]["offload"], "eligible")
        job.kill()


class Door(PeerCase):
    def door(self, command, cwd=None):
        data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "54a32719-1111", "cwd": cwd or self.repo, "tool_input": {"command": command}}
        r = subprocess.run(["/bin/sh", helpers.HOOK], input=json.dumps(data), capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        h = json.loads(r.stdout)["hookSpecificOutput"]
        return h["permissionDecisionReason"]

    def test_an_eligible_command_is_handed_the_run_form_and_told_it_may_go_to_sofia(self):
        reason = self.door("make check")
        line = reason.split("\n", 1)[1]
        self.assertIn(" run --lane repo ", line)
        self.assertTrue(line.endswith("-- /bin/sh -c 'make check'"), line)
        self.assertIn("may run on Sofia", reason)
        self.assertNotIn(" enter ", line)

    def test_the_command_in_the_run_form_still_runs_here_when_the_mac_is_free(self):
        reason = self.door("make check")
        r = subprocess.run(["/bin/sh", "-c", reason.split("\n", 1)[1].replace(helpers.CLI, helpers.PY + " " + helpers.CLI)], capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)

    def test_builds_the_global_switch_and_other_directories_keep_the_enter_form(self):
        self.assertIn(" enter --holder ", self.door("swift build"))
        self.assertIn(" enter --holder ", self.door("make check", cwd=self.work))
        self.ok("link", "sofia", "off")
        self.assertIn(" enter --holder ", self.door("make check"))


if __name__ == "__main__":
    unittest.main()
