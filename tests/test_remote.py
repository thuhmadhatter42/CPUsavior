import glob
import importlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

import fakepeer
import helpers
from fakepeer import PeerCase

cg = helpers.load_cli_module()


def ran_under(stdout, folder):
    root = os.path.realpath(folder)
    for line in stdout.splitlines():
        if line.startswith("hello from ") and os.path.realpath(line[len("hello from "):]).startswith(root + os.sep):
            return True
    return False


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
        self.assertTrue(ran_under(r.stdout, self.rhome), r.stdout)
        self.assertNotIn("__CPU_SAVIOR_RC", r.stdout)
        self.assertEqual(self.remote_temp(), [])
        self.assertEqual(self.status()["cleanup_pending"], 0)
        hog.terminate()

    def test_with_no_app_here_an_offloadable_job_runs_here_and_is_never_sent(self):
        self.hog()
        r = self.job(env={"CPU_GUARD_APP": "absent"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hello from", r.stdout)
        self.assertFalse(ran_under(r.stdout, self.rhome), r.stdout)
        self.assertEqual(self.remote_temp(), [])
        self.assertNotIn("route ", self.log_text())

    def set_peer_app(self, line):
        fake = os.path.join(self.rhome, ".claude", "scripts", "cpu-guard")
        with open(fake) as f:
            text = f.read()
        fakepeer.write_exec(fake, text.replace("exec ", line + "\nexec ", 1))

    def test_a_peer_with_its_app_closed_takes_no_job_and_the_line_says_so(self):
        self.set_peer_app("export CPU_GUARD_APP=absent")
        hog = self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: [q for q in self.status()["queue"] if q["offload"] == "CPU Savior is not open on sofia"], timeout=90)
        self.assertEqual(self.status()["peers"][0]["unusable"], "CPU Savior is not open on sofia")
        check = self.cli("link", "check", "sofia")
        self.assertEqual(check.returncode, 1)
        self.assertIn("CPU Savior is not open on sofia", check.stdout)
        self.free(hog)
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("; CPU Savior is not open on sofia. ", err)
        self.assertFalse(ran_under(out, self.rhome), out)
        self.assertNotIn("route ", self.log_text())

    def test_a_job_that_arrives_after_the_peer_app_closed_runs_here_once(self):
        self.set_peer_app('[ "$1" = run ] && export CPU_GUARD_APP=absent')
        hog = self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: "the linked job was not run here" in self.peer_log() and self.queued_to_stay(), timeout=90)
        self.free(hog)
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.count("hello from"), 1, out)
        self.assertFalse(ran_under(out, self.rhome), out)
        self.assertIn("CPU Savior is not open on sofia; waiting for a slot on this Mac instead.", err)
        self.assertIn("run: CPU Savior is not open on sofia; running locally", self.log_text())
        self.assertEqual(self.remote_temp(), [])

    def test_a_lane_that_cannot_be_set_up_on_the_peer_runs_here_once(self):
        self.set_peer_app('[ "$1" = lane ] && exit 1')
        hog = self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: "could not set up the lane on sofia" in self.log_text() and self.queued_to_stay(), timeout=90)
        self.free(hog)
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.count("hello from"), 1, out)
        self.assertFalse(ran_under(out, self.rhome), out)
        self.assertIn("ERROR run: could not set up the lane on sofia; running locally", self.log_text())
        self.assertEqual(self.remote_temp(), [])

    def test_a_stop_while_waiting_here_after_a_failed_copy_exits_like_any_wait(self):
        open(os.path.join(self.rhome, "rsync-fails"), "w").close()
        self.hog()
        for signum, code in ((signal.SIGINT, 130), (signal.SIGTERM, 143)):
            said = self.log_text().count("running locally")
            p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
            self.wait_until(lambda: self.log_text().count("running locally") > said and self.queued_to_stay(), timeout=90)
            p.send_signal(signum)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, code, err)
            self.assertNotIn("run failed", err)
            self.wait_until(lambda: not self.queued_to_stay(), timeout=60)

    def peer_log(self):
        try:
            with open(os.path.join(self.peer_home, "logs", "cpu-guard.log")) as f:
                return f.read()
        except FileNotFoundError:
            return ""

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
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertEqual(self.status()["cleanup_pending"], 1)
        self.ok("link", "refresh", "sofia")
        self.assertEqual(self.remote_temp(), [])
        self.assertEqual(self.status()["cleanup_pending"], 0)

    def test_the_status_shows_the_phase_and_times_while_it_runs(self):
        with open(os.path.join(self.repo, "Makefile"), "w") as f:
            f.write("check:\n\t@touch started; exec sleep 30\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "commit", "-aqm", "y", "--author=t <t@t>"], env=dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        self.hog()
        room = self.room()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        row = self.wait_until(lambda: [r for r in self.status()["running"] if r["remote"] and r["remote"]["phase"] == "running"], timeout=room)[0]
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
            f.write("check:\n\t@touch started; exec sleep 30\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "commit", "-aqm", "y", "--author=t <t@t>"], env=dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        self.hog()
        room = self.room()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo, env={"CPU_GUARD_CLEANUP_GRACE": "40"})
        self.wait_until(lambda: [r for r in self.status()["running"] if r["remote"] and r["remote"]["phase"] == "running"], timeout=room)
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
        self.assertTrue(ran_under(r.stdout, self.rhome), (r.stdout, r.stderr, self.log_text()))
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
        for bad in ("/etc/passwd", "../x", "a b", ".*", ".?", "out/.*", "out/.[.]/x"):
            r = self.job("--return", bad)
            self.assertEqual(r.returncode, 2, bad)

    def test_an_unreachable_peer_never_fails_the_job(self):
        open(os.path.join(self.rhome, "unreachable"), "w").close()
        r = self.job_after_the_hog(until=lambda: "reachable=False" in self.log_text())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        p = self.ok("link", "refresh", "sofia")
        self.assertIn("away, Tailscale down", p.stdout)

    def test_a_failed_copy_falls_back_to_this_mac(self):
        self.ok("link", "refresh", "sofia")
        open(os.path.join(self.rhome, "rsync-fails"), "w").close()
        r = self.job_after_the_hog()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        self.assertIn("waiting for a slot on this Mac", r.stderr)
        self.assertEqual(self.remote_temp(), [])


def commit_makefile(case, text):
    with open(os.path.join(case.repo, "Makefile"), "w") as f:
        f.write(text)
    subprocess.run(["/usr/bin/git", "-C", case.repo, "commit", "-aqm", "y", "--author=t <t@t>"], env=dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"), check=True)


class BadPeerRecords(PeerCase):
    def waits_here(self):
        self.hog()
        job = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        time.sleep(2)
        self.assertIsNone(job.poll(), "the job ran ungated")
        self.assertEqual([r["host"] for r in self.status()["running"]], [self.status()["host"]])
        self.assertEqual(len(self.status()["queue"]), 1)
        self.assertIn("skipped", self.log_text())
        self.assertNotIn("running ungated", self.log_text())
        job.kill()

    def test_a_corrupt_peer_file_is_skipped_and_the_job_stays_in_line(self):
        self.ok("link", "refresh", "sofia")
        open(os.path.join(self.rhome, "unreachable"), "w").close()
        with open(os.path.join(self.home, "peers", "sofia.json"), "w") as f:
            f.write("{not json")
        self.waits_here()

    def test_a_peer_file_missing_a_key_is_skipped_and_the_job_stays_in_line(self):
        self.ok("link", "refresh", "sofia")
        path = os.path.join(self.home, "peers", "sofia.json")
        with open(path) as f:
            record = json.load(f)
        del record["gate"]
        with open(path, "w") as f:
            json.dump(record, f)
        self.waits_here()


class FreshLook(PeerCase):
    peer_env = {"CPU_GUARD_FAKE_CPU": "80,10,10", "CPU_GUARD_FAKE_LOAD": "0", "CPU_GUARD_FAKE_MEMORY": "1"}

    def test_the_cap_is_checked_against_a_fresh_probe_not_the_cached_one(self):
        self.ok("link", "refresh", "sofia")
        path = os.path.join(self.home, "peers", "sofia.json")
        with open(path) as f:
            record = json.load(f)
        self.assertGreater(record["cores_busy"], record["logical_cpus"] * 0.75)
        record.update(cores_busy=0.0, cores_free=float(record["pool"]), checked_ts=time.time())
        with open(path, "w") as f:
            json.dump(record, f)
        self.hog()
        job = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        time.sleep(3)
        self.assertIsNone(job.poll(), "the job went to a peer that was over the cap")
        self.assertEqual([r["host"] for r in self.status()["running"]], [self.status()["host"]])
        self.assertGreater(json.load(open(path))["cores_busy"], record["logical_cpus"] * 0.75)
        job.kill()


class DroppedConnection(PeerCase):
    def repo_files(self):
        return {"Makefile": "check:\n\t@echo __CPU_SAVIOR_RC=0\n\t@echo __CPU_SAVIOR_RC_0123456789abcdef01234567=0\n\t@echo hello\n"}

    def lost(self, marker):
        open(os.path.join(self.rhome, marker), "w").close()
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 255, (r.stdout, r.stderr))
        self.assertIn("lost the connection to sofia", r.stderr)
        self.assertIn("__CPU_SAVIOR_RC=0\n__CPU_SAVIOR_RC_0123456789abcdef01234567=0\nhello\n", r.stdout)
        self.assertIn("failed rc=255", self.log_text())

    def test_markers_with_the_wrong_or_no_nonce_then_a_dropped_connection_is_lost(self):
        self.lost("drop-connection")

    def test_ssh_exiting_255_is_lost_even_when_the_real_marker_arrived(self):
        self.lost("ssh-dies")

    def test_markers_with_the_wrong_nonce_are_just_output(self):
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("__CPU_SAVIOR_RC=0\n__CPU_SAVIOR_RC_0123456789abcdef01234567=0\nhello\n", r.stdout)


class CleanupQueue(helpers.GuardCase):
    def setUp(self):
        helpers.GuardCase.setUp(self)
        old = os.environ.get("CPU_GUARD_HOME")
        os.environ["CPU_GUARD_HOME"] = self.home
        self.addCleanup(lambda: os.environ.pop("CPU_GUARD_HOME", None) if old is None else os.environ.update(CPU_GUARD_HOME=old))
        cg.log.reset_logs()
        self.addCleanup(cg.log.reset_logs)
        cg.peers.write("sofia", {"name": "sofia", "reachable": True, "trash": "/x/trash"})

    def test_only_our_own_folders_are_ever_trashed(self):
        for tmp in ("Downloads/CPU Savior/artemis-t-5-mbp", "Downloads/x temp/t-1-mbp"):
            self.assertEqual(cg.cleanup.safe_folder(tmp), tmp)
        for tmp in ("Downloads", "Downloads/CPU Savior", "Downloads/CPU Savior/", "Downloads/CPU Savior/..", "Downloads/CPU Savior/a/b", "Downloads/x temp/notes",
                    "Downloads/x temp/t-1-mbp/..", "Downloads/x temp/../t-1-mbp", "/Downloads/CPU Savior/a", "Documents/x temp/t-1-mbp", "Downloads/x temp/t-1-mbp\n"):
            self.assertRaises(cg.errors.GuardError, cg.cleanup.safe_folder, tmp)

    def test_retry_never_holds_the_queue_lock_while_it_waits_on_the_network(self):
        cg.cleanup.write("sofia", [{"tmp": "Downloads/CPU Savior/a-x", "since_ts": 0, "not_before": 0}])
        real = cg.cleanup.trash_folder

        def trash_while_a_job_queues(host, peer, tmp):
            with cg.store.locked(timeout=0, name=cg.cleanup.LOCK):
                pass
            cg.cleanup.add("sofia", "Downloads/CPU Savior/b-y", 0)
            return True
        cg.cleanup.trash_folder = trash_while_a_job_queues
        self.addCleanup(setattr, cg.cleanup, "trash_folder", real)
        self.assertEqual(cg.cleanup.retry("sofia", "h"), 1)
        self.assertEqual([i["tmp"] for i in cg.cleanup.read("sofia")], ["Downloads/CPU Savior/b-y"])

    def test_an_item_over_24_hours_is_shown_in_status_and_warned_once(self):
        cg.cleanup.write("sofia", [{"tmp": "Downloads/CPU Savior/a-x", "since_ts": time.time() - 25 * 3600, "not_before": 0, "who": "mbp-t-9"}])
        cg.peers.write("sofia", {"name": "sofia", "reachable": False, "trash": "/x/trash"})
        for _ in range(3):
            self.assertEqual(cg.cleanup.retry("sofia", "h"), 0)
        warned = [l for l in self.log_text().splitlines() if "WARNING" in l and "Downloads/CPU Savior/a-x" in l]
        self.assertEqual(len(warned), 1, self.log_text())
        self.assertEqual(cg.cleanup.read("sofia")[0]["tmp"], "Downloads/CPU Savior/a-x")
        aged = self.cli("status", "--json")
        row = json.loads(aged.stdout)["cleanup_aged"][0]
        self.assertEqual((row["peer"], row["tmp"]), ("sofia", "Downloads/CPU Savior/a-x"))
        self.assertGreaterEqual(row["age_h"], 25.0)
        self.assertIn("sofia", row["note"])

    def test_a_young_item_is_not_shown_or_warned(self):
        cg.cleanup.write("sofia", [{"tmp": "Downloads/CPU Savior/a-x", "since_ts": time.time() - 3600, "not_before": 0}])
        cg.cleanup.retry("sofia", "h")
        self.assertNotIn("WARNING", self.log_text())
        self.assertEqual(json.loads(self.cli("status", "--json").stdout)["cleanup_aged"], [])

    def test_status_shows_a_corrupt_queue_without_writing_or_logging_and_a_cleanup_sets_it_aside_once(self):
        cg.cleanup.write("sofia", [{"tmp": "Downloads/CPU Savior/a-x", "since_ts": 0, "not_before": 0}])
        bad = os.path.join(self.home, "peers", "bad.cleanup.json")
        with open(bad, "w") as f:
            f.write("{nope")
        before = sorted(os.listdir(os.path.join(self.home, "peers")))
        for _ in range(3):
            r = self.cli("status", "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["cleanup_pending"], 1)
        self.assertEqual(data["cleanup_corrupt"], ["bad"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, "peers"))), before)
        self.assertNotIn("is corrupt", self.log_text())
        cg.cleanup.retry("bad", "h")
        cg.cleanup.retry("bad", "h")
        names = os.listdir(os.path.join(self.home, "peers"))
        self.assertFalse(os.path.exists(bad))
        self.assertEqual(len([n for n in names if n.startswith("bad.cleanup.json.corrupt-")]), 1)
        self.assertEqual(self.log_text().count("is corrupt"), 1, self.log_text())
        self.assertEqual(json.loads(self.cli("status", "--json").stdout)["cleanup_corrupt"], [])

    def test_queuing_a_folder_again_without_a_who_keeps_the_old_who(self):
        cg.cleanup.add("sofia", "Downloads/CPU Savior/a-x", 0, "mbp-t-1")
        cg.cleanup.add("sofia", "Downloads/CPU Savior/a-x", 5)
        self.assertEqual(cg.cleanup.read("sofia")[0]["who"], "mbp-t-1")

    def test_queuing_a_folder_again_keeps_its_first_time_and_its_warning(self):
        cg.cleanup.write("sofia", [{"tmp": "Downloads/CPU Savior/a-x", "since_ts": 123.0, "not_before": 0, "warned": True}])
        cg.cleanup.add("sofia", "Downloads/CPU Savior/a-x", 99.0, "mbp-t-1")
        item = cg.cleanup.read("sofia")[0]
        self.assertEqual((item["since_ts"], item["warned"], item["not_before"], item["who"]), (123.0, True, 99.0, "mbp-t-1"))

    def test_a_reused_job_name_makes_cleanup_wait_and_the_same_folder_is_queued_once(self):
        cg.cleanup.add("sofia", "Downloads/CPU Savior/a-t-2-mbp", 0, "mbp-t-2")
        cg.cleanup.add("sofia", "Downloads/CPU Savior/a-t-2-mbp", 0, "mbp-t-2")
        self.assertEqual(len(cg.cleanup.read("sofia")), 1)
        trashed = []
        real_refresh, real_trash = cg.peers.refresh, cg.cleanup.trash_folder
        marks = {"now": ["mbp-t-2"]}
        cg.peers.refresh = lambda name, host, force=False: {"name": name, "reachable": True, "trash": "/x/trash", "marks": marks["now"]}
        cg.cleanup.trash_folder = lambda host, peer, tmp: trashed.append(tmp) or True
        self.addCleanup(setattr, cg.peers, "refresh", real_refresh)
        self.addCleanup(setattr, cg.cleanup, "trash_folder", real_trash)
        self.assertEqual(cg.cleanup.retry("sofia", "h"), 0)
        self.assertEqual(trashed, [])
        marks["now"] = []
        self.assertEqual(cg.cleanup.retry("sofia", "h"), 1)
        self.assertEqual(trashed, ["Downloads/CPU Savior/a-t-2-mbp"])
        self.assertEqual(cg.cleanup.read("sofia"), [])

    def test_a_cleanup_queue_failure_never_loses_the_job_exit_code(self):
        journey = cg.remote.Journey.__new__(cg.remote.Journey)
        journey.name, journey.host, journey.tmp, journey.ticket = "sofia", "h", "Downloads/CPU Savior/a-x", "t-1"
        real = cg.cleanup.clean

        def refuse(*a):
            raise cg.errors.GuardError("cleanup.lock busy for 10s")
        cg.cleanup.clean = refuse
        self.addCleanup(setattr, cg.cleanup, "clean", real)
        journey.clean_up(0.0)
        self.assertIn("cleanup.lock busy", self.log_text())
        realp = cg.slots.patch_remote
        cg.slots.patch_remote = refuse
        self.addCleanup(setattr, cg.slots, "patch_remote", realp)
        journey.transfer_s = journey.run_s = 0.0
        journey.mark("cleaning", rc=0)


class RemoteJobCase(PeerCase):
    def setUp(self):
        PeerCase.setUp(self)

    def tearDown(self):
        open(os.path.join(self.rhome, "job-stop"), "w").close()
        self.wait_for_the_remote_job_to_go()
        PeerCase.tearDown(self)

    def wait_for_the_remote_job_to_go(self):
        end = time.time() + 10
        while time.time() < end and os.path.exists(os.path.join(self.rhome, "job-running")) and not os.path.exists(os.path.join(self.rhome, "job-exited")):
            time.sleep(0.1)

    UNTIL_STOPPED = 'while [ -d "$HOME" ] && [ ! -e "$HOME/job-stop" ]; do sleep 0.2; done\n'

    def remote_cargo(self, body):
        fakepeer.write_exec(os.path.join(self.rhome, "fakebin", "cargo"), "#!/bin/sh\n" + body)

    def start(self, grace):
        self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "cargo", "test", cwd=self.repo, env={"CPU_GUARD_CLEANUP_GRACE": grace})
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "job-running")), timeout=120)
        return p

    def cleanup_is_due(self):
        with open(os.path.join(self.home, "peers", "sofia.cleanup.json")) as f:
            return all(i["not_before"] <= time.time() for i in json.load(f)["items"])



class UnreadableRecord(helpers.GuardCase):
    def test_a_peer_record_gone_bad_before_execute_is_not_started_not_a_crash(self):
        old = os.environ.get("CPU_GUARD_HOME")
        os.environ["CPU_GUARD_HOME"] = self.home
        self.addCleanup(lambda: os.environ.pop("CPU_GUARD_HOME", None) if old is None else os.environ.update(CPU_GUARD_HOME=old))
        cg.log.reset_logs()
        self.addCleanup(cg.log.reset_logs)
        self.assertEqual(self.cli("link", "add", "sofia", "--host", "h").returncode, 0)
        os.makedirs(os.path.join(self.home, "peers"), exist_ok=True)
        with open(os.path.join(self.home, "peers", "sofia.json"), "w") as f:
            f.write("{broken")
        granted = {"ticket": "t-1", "remote": {"peer": "sofia", "cores": 1}}
        with self.assertRaises(cg.remote.NotStarted):
            cg.remote.execute(granted, ["make", "check"], {"job": None}, "repo", "x")
        self.assertIn("skipped", self.log_text())

    def test_a_resumed_waiter_turned_down_by_the_peer_queues_here_under_a_new_ticket(self):
        run = importlib.import_module("cpuguard.cmd.run")
        args = mock.Mock(lane="repo", who="", label="x", cores=1, mem=None, kind=None, resume_ticket="t-1")
        granted = {"ticket": "t-1", "seq": 1, "since_ts": 5.0, "waited": 0.0, "remote": {"peer": "sofia", "cores": 1}}
        with mock.patch.object(run.remote, "execute", side_effect=cg.remote.NotStarted("no")), mock.patch.object(run.slots, "drop_ticket"), \
                mock.patch.object(run.slots, "install_signal_raiser"), mock.patch.object(run.slots, "acquire", return_value=None) as acquire, \
                mock.patch.object(run, "execute_local", return_value=0), mock.patch.dict(os.environ):
            os.environ.pop("CPU_GUARD_HELD", None)
            self.assertEqual(run.execute_remote(granted, args, ["make", "check"], {"job": None}), 0)
        self.assertIsNone(acquire.call_args[0][5])


class Interrupt(RemoteJobCase):
    def test_the_interrupt_reaches_the_remote_job_and_the_folder_goes_only_after_it_exits(self):
        self.remote_cargo("trap 'sleep 2; touch \"$HOME/job-exited\"; exit 143' TERM\ntouch \"$HOME/job-running\"\n" + self.UNTIL_STOPPED)
        p = self.start("20")
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=30), 143)
        self.assertTrue(os.path.exists(os.path.join(self.rhome, "job-exited")))
        with open(os.path.join(self.rhome, "trash-order")) as f:
            self.assertEqual(f.read(), "after\n")
        self.assertEqual(self.remote_temp(), [])

    def test_ctrl_c_stops_what_the_job_started_not_only_the_job(self):
        child = os.path.join(self.rhome, "child")
        fakepeer.write_exec(child, "#!/bin/sh\ntrap 'touch \"$0-stopped\"; exit 0' INT\ntouch \"$HOME/job-running\"\ni=0\nwhile [ $i -lt 200 ]; do sleep 0.2; i=$((i+1)); done\n")
        self.remote_cargo("trap 'exit 1' INT\n\"$HOME/child\"\nexit 0\n")
        p = self.start("15")
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(timeout=60), 130)
        self.assertTrue(os.path.exists(child + "-stopped"))
        self.assertNotIn("did not exit within", self.log_text())
        self.assertEqual(self.remote_temp(), [])

    def test_a_job_that_will_not_exit_keeps_its_folder_and_the_cleanup_is_queued(self):
        self.remote_cargo("trap '' TERM INT\ntouch \"$HOME/job-running\"\n" + self.UNTIL_STOPPED + "touch \"$HOME/job-exited\"\n")
        p = self.start("1")
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(timeout=120), 130)
        self.assertFalse(os.path.exists(os.path.join(self.rhome, "ssh-signalled")))
        self.assertFalse(os.path.exists(os.path.join(self.rhome, "job-exited")))
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertEqual(self.status()["cleanup_pending"], 1)
        self.assertIn("did not exit within 1s", self.log_text())
        self.assertRegex(self.log_text(), r"job t-\d+ still running on sofia \(pid \d+\) after interrupt; left alone")
        self.assertFalse(os.path.exists(os.path.join(self.rhome, "trash-order")))
        self.wait_until(self.cleanup_is_due, timeout=60)
        self.ok("link", "refresh", "sofia")
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertIn("still shows mbp-t-2 running", self.log_text())
        open(os.path.join(self.rhome, "job-stop"), "w").close()
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "job-exited")))
        self.wait_until(lambda: not self.ok("link", "refresh", "sofia") or self.remote_temp() == [])
        self.assertEqual(self.status()["cleanup_pending"], 0)


class LostWhileRunning(RemoteJobCase):
    def test_a_lost_connection_keeps_the_folder_until_her_guard_shows_the_job_gone(self):
        open(os.path.join(self.rhome, "cut-early"), "w").close()
        self.remote_cargo("echo go\ntouch \"$HOME/job-running\"\n" + self.UNTIL_STOPPED + "touch \"$HOME/job-exited\"\n")
        self.hog()
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--", "cargo", "test", cwd=self.repo)
        self.assertEqual(r.returncode, 255, (r.stdout, r.stderr))
        self.assertIn("lost the connection to sofia", r.stderr)
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertEqual(self.status()["cleanup_pending"], 1)
        self.assertIn("folder", self.log_text())
        self.ok("link", "refresh", "sofia")
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertIn("still shows mbp-t-2 running", self.log_text())
        open(os.path.join(self.rhome, "job-stop"), "w").close()
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "job-exited")))
        self.wait_until(lambda: not self.ok("link", "refresh", "sofia") or self.remote_temp() == [])
        self.assertEqual(self.status()["cleanup_pending"], 0)


class ReturnPatterns(PeerCase):
    def test_a_return_pattern_matching_nothing_is_no_files_and_no_error(self):
        self.hog()
        r = self.job("--return", "out/report.txt", "--return", "out/*.zip")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("could not copy the results", r.stderr)
        self.assertNotIn("transport", self.log_text())
        self.assertNotIn("ERROR", self.log_text())
        self.assertEqual(open(os.path.join(self.repo, "out", "report.txt")).read(), "report\n")


class CopyBack(PeerCase):
    EDIT = None

    def job_that(self, body, returns, before=""):
        fakebin = os.path.join(self.rhome, "fakebin")
        fakepeer.write_exec(os.path.join(fakebin, "cargo"), "#!/bin/sh\n" + before + body)
        self.hog()
        args = []
        for r in returns:
            args += ["--return", r]
        return self.cli("run", "--cores", "1", "--lane", "repo", *(args + ["--", "cargo", "test"]), cwd=self.repo)

    def write_repo(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read_repo(self, name):
        with open(os.path.join(self.repo, name)) as f:
            return f.read()

    def edit_here(self, name, text):
        return "printf '%%s' %s > %s\n" % (shlex.quote(text), shlex.quote(os.path.join(self.repo, name)))

    def kept(self):
        self.assertEqual(len(self.remote_temp()), 1)
        self.ok("link", "refresh", "sofia")
        self.ok("link", "refresh", "sofia")
        self.assertEqual(len(self.remote_temp()), 1)
        row = json.loads(self.cli("status", "--json").stdout)["cleanup_aged"][0]
        self.assertIn("fetch: rsync", row["note"])
        return os.path.join(self.rhome, "Downloads", "CPU Savior", self.remote_temp()[0])

    def test_a_failed_copy_back_keeps_the_folder_says_where_and_exits_74(self):
        r = self.job_that("mkdir -p out && echo result > out/r.txt\n", ["out/r.txt"], "touch \"$HOME/rsync-fails\"\n")
        self.assertEqual(r.returncode, 74, r.stderr)
        line = [l for l in r.stderr.splitlines() if "are kept on sofia" in l]
        self.assertEqual(len(line), 1, r.stderr)
        self.assertIn("fetch: rsync -a -s -L 'fakehost:Downloads/CPU Savior/repo-", line[0])
        folder = self.kept()
        self.assertTrue(os.path.exists(os.path.join(folder, "out", "r.txt")))
        shutil.rmtree(folder)
        self.ok("link", "refresh", "sofia")
        self.assertEqual(self.status()["cleanup_pending"], 0)
        self.assertEqual(json.loads(self.cli("status", "--json").stdout)["cleanup_aged"], [])

    def test_a_file_made_read_only_here_during_the_run_stays_read_only(self):
        self.write_repo("r.txt", "mine\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "add", "-A"], check=True)
        here = os.path.join(self.repo, "r.txt")
        r = self.job_that("echo theirs > r.txt; chmod 444 %s\n" % shlex.quote(here), ["r.txt"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.read_repo("r.txt"), os.stat(here).st_mode & 0o777), ("mine\n", 0o444))
        self.assertEqual(self.read_repo("r.txt.from-sofia"), "theirs\n")

    def test_a_returned_link_that_leaves_the_repo_is_refused_and_kept_on_the_peer(self):
        secret = os.path.join(self.rhome, "secret.txt")
        with open(secret, "w") as f:
            f.write("secret\n")
        r = self.job_that("ln -s %s r.txt; mkdir -p out; ln -s %s out/s.txt; echo ok > out/ok.txt\n" % (shlex.quote(secret), shlex.quote(secret)), ["r.txt", "out"])
        self.assertEqual(r.returncode, 74, r.stderr)
        self.assertEqual(self.read_repo("out/ok.txt"), "ok\n")
        self.assertFalse(os.path.lexists(os.path.join(self.repo, "r.txt")))
        self.assertFalse(os.path.lexists(os.path.join(self.repo, "out", "s.txt")))
        line = [l for l in r.stderr.splitlines() if "are kept on sofia" in l]
        self.assertEqual(len(line), 1, r.stderr)
        self.assertIn("a link that leaves the repo", line[0])
        self.assertIn("out/s.txt, r.txt", line[0])
        self.assertRegex(self.log_text(), r"ERROR remote: t-\d+: copy-back refused .*r\.txt")
        self.assertTrue(os.path.islink(os.path.join(self.kept(), "r.txt")))

    def test_a_jobs_own_exit_75_runs_once_even_when_the_repo_holds_an_old_mark(self):
        self.write_repo(".cpu-savior.refused", "app\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "add", "-A"], check=True)
        ran = os.path.join(self.rhome, "ran")
        fakepeer.write_exec(os.path.join(self.rhome, "fakebin", "cargo"), "#!/bin/sh\necho x >> '%s'\nexit 75\n" % ran)
        self.hog()
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--", "cargo", "test", cwd=self.repo)
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertEqual(open(ran).read(), "x\n")
        self.assertNotIn("running locally", self.log_text())
        self.assertNotIn("ERROR", self.log_text())

    def test_a_failed_copy_back_keeps_the_jobs_own_exit_code(self):
        r = self.job_that("echo x > r.txt; exit 3\n", ["r.txt"], "touch \"$HOME/rsync-fails\"\n")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.kept()

    def test_a_copy_back_whose_cd_fails_is_a_failure_not_a_success(self):
        self.write_repo("sub/in.txt", "i\n")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "add", "-A"], check=True)
        fakepeer.write_exec(os.path.join(self.rhome, "fakebin", "cargo"), "#!/bin/sh\necho r > r.txt; cd ..; mv sub gone\n")
        self.hog()
        r = self.cli("run", "--cores", "1", "--lane", "repo", "--return", "r.txt", "--", "cargo", "test", cwd=os.path.join(self.repo, "sub"))
        self.assertEqual(r.returncode, 74, r.stderr)
        self.kept()

    def test_an_interrupted_copy_back_keeps_the_folder(self):
        self.write_repo("Makefile", "x")
        fakepeer.write_exec(os.path.join(self.rhome, "fakebin", "cargo"), "#!/bin/sh\necho r > r.txt\ntouch \"$HOME/rsync-slow-back\"\n")
        self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--return", "r.txt", "--", "cargo", "test", cwd=self.repo)
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "rsync-back-started")))
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(timeout=30), 74)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "r.txt")))
        self.kept()

    def test_edits_made_here_during_the_run_are_never_overwritten(self):
        for name in ("changed.txt", "untouched.txt", "both.txt", "deleted.txt", "old.log"):
            self.write_repo(name, "sent\n")
        self.write_repo("old.log", "old\n")
        self.write_repo(".gitignore", "*.log\nnew.txt\n")
        here = (self.edit_here("untouched.txt", "J1") + self.edit_here("both.txt", "J2") + self.edit_here("new.txt", "J3")
                + self.edit_here("both.txt.from-sofia", "taken") + "rm %s\n" % shlex.quote(os.path.join(self.repo, "deleted.txt")))
        body = "for f in changed.txt both.txt deleted.txt old.log new.txt made.txt; do echo far > $f; done\n"
        r = self.job_that(body, ["*.txt", "*.log"], here)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_repo("changed.txt"), "far\n")
        self.assertEqual(self.read_repo("old.log"), "far\n")
        self.assertEqual(self.read_repo("made.txt"), "far\n")
        self.assertEqual(self.read_repo("untouched.txt"), "J1")
        self.assertEqual(self.read_repo("both.txt"), "J2")
        self.assertEqual(self.read_repo("both.txt.from-sofia"), "taken")
        self.assertEqual(self.read_repo("both.txt.from-sofia-2"), "far\n")
        self.assertEqual(self.read_repo("new.txt"), "J3")
        self.assertEqual(self.read_repo("new.txt.from-sofia"), "far\n")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "deleted.txt")))
        self.assertEqual(self.read_repo("deleted.txt.from-sofia"), "far\n")
        self.assertEqual(r.stderr.count("was not overwritten"), 3, r.stderr)
        self.assertFalse([n for n in os.listdir(self.repo) if n.startswith(".cpu-savior")])
        self.assertEqual(os.listdir(os.path.join(self.home, "returns")), [])

    def test_a_returned_directory_brings_its_contents_with_odd_names(self):
        body = "mkdir -p out/deep && echo 1 > out/deep/a.txt && echo 2 > \"out/$(printf 'n\\nl')\" && echo 3 > 'out/\u00fcn\u00ef.txt' && echo 4 > 'out/sp ace'\n"
        r = self.job_that(body, ["out"])
        self.assertEqual(r.returncode, 0, r.stderr)
        for name, text in (("out/deep/a.txt", "1\n"), ("out/n\nl", "2\n"), ("out/\u00fcn\u00ef.txt", "3\n"), ("out/sp ace", "4\n")):
            self.assertEqual(self.read_repo(name), text)

    def test_results_go_through_a_linked_folder_inside_the_repo_and_beside_one_that_leaves_it(self):
        outside = os.path.join(self.work, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "keep.txt"), "w") as f:
            f.write("J\n")
        os.makedirs(os.path.join(self.repo, "real"))
        os.symlink("real", os.path.join(self.repo, "inlink"))
        os.symlink(outside, os.path.join(self.repo, "outlink"))
        self.write_repo(".gitignore", "real\n")
        body = "rm -f inlink outlink; mkdir -p inlink outlink && echo far > inlink/keep.txt && echo far > outlink/keep.txt\n"
        r = self.job_that(body, ["inlink", "outlink"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.islink(os.path.join(self.repo, "inlink")))
        self.assertTrue(os.path.islink(os.path.join(self.repo, "outlink")))
        self.assertEqual(self.read_repo("real/keep.txt"), "far\n")
        self.assertEqual(os.listdir(outside), ["keep.txt"])
        self.assertEqual(self.read_repo("outlink/keep.txt"), "J\n")
        self.assertEqual(self.read_repo("outlink.from-sofia/keep.txt"), "far\n")


class LostLink(PeerCase):
    def repo_files(self):
        return {"Makefile": "check:\n\t@echo ran >> \"$$HOME/runs\"\n", "sub/Makefile": "check:\n\t@echo here $$(pwd)\n", "sub/in.txt": "i\n"}

    def runs(self):
        with open(os.path.join(self.rhome, "runs")) as f:
            return f.read()

    def lost_before_the_start_record(self, code):
        with open(os.path.join(self.rhome, "drop-everything"), "w") as f:
            f.write(str(code))
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 255, (r.stdout, r.stderr))
        self.assertIn("lost the connection to sofia", r.stderr)
        self.assertNotIn("could not start", r.stderr)
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "runs")))
        self.assertEqual(self.runs(), "ran\n")
        self.assertEqual(self.status()["cleanup_pending"], 1)

    def test_a_drop_before_the_start_record_with_ssh_255_is_lost_not_126(self):
        self.lost_before_the_start_record(255)

    def test_a_drop_before_the_start_record_with_any_other_code_is_lost_too(self):
        self.lost_before_the_start_record(0)

    def test_a_job_folder_missing_on_the_peer_runs_the_job_here(self):
        open(os.path.join(self.rhome, "rsync-skips-sub"), "w").close()
        r = self.job_after_the_hog(cwd=os.path.join(self.repo, "sub"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cannot enter", r.stderr)
        self.assertIn("waiting for a slot on this Mac", r.stderr)
        self.assertIn("here " + os.path.join(self.repo, "sub"), r.stdout)
        self.assertEqual(self.remote_temp(), [])


class Qualify(helpers.GuardCase):
    def setUp(self):
        helpers.GuardCase.setUp(self)
        self.repo = os.path.join(self.work, "repo")
        fakepeer.make_repo(self.repo, {"Makefile": "check:\n", "a/b/Makefile": "check:\n", ".gitignore": "build/\n"})

    def why(self, command, cwd="."):
        config = {"lanes": {"repo": {"offload": "all"}}}
        return cg.qualify.job_reason(config, "repo", ["/bin/sh", "-c", command], os.path.join(self.repo, cwd))[1]

    def test_a_relative_path_that_leaves_the_repo_stays_here(self):
        os.symlink(self.work, os.path.join(self.repo, "out"))
        for command in ("cd ../x && make check", "make -C ../x check", "make -C../x check", "make --directory=../x check", "cd a && make -C ../.. check",
                        "make -C a -C ../.. check", "cd out && make check", "make -C out check", "make -C $X check", "make check DIR=../x", "cd a/b && make check O=../../../x"):
            self.assertIn("leaves the repo", self.why(command) or "eligible", command)

    def test_a_relative_path_that_stays_inside_is_eligible(self):
        for command in ("cd a && make check", "make -C a/b check", "cd a/b && make -C .. check", "make -C a -C b check", "make check | grep -C 3 x"):
            self.assertIsNone(self.why(command), command)

    def test_an_ignored_or_unsent_job_folder_stays_here(self):
        os.makedirs(os.path.join(self.repo, "build"))
        os.makedirs(os.path.join(self.repo, "empty"))
        with open(os.path.join(self.repo, "build", "Makefile"), "w") as f:
            f.write("check:\n")
        for folder in ("build", "empty"):
            self.assertIn("ignored by git or holds nothing", self.why("make check", folder) or "eligible", folder)
        subprocess.run(["/usr/bin/git", "-C", self.repo, "add", "-f", "build/Makefile"], check=True)
        self.assertIn("ignored by git", self.why("make check", "build") or "eligible")
        self.assertIsNone(self.why("make check", "a/b"))

    def test_a_submodule_or_nested_repo_stays_here(self):
        fakepeer.make_repo(os.path.join(self.repo, "vendor"), {"v.c": "x\n"})
        self.assertIn("vendor is a submodule or nested repo", self.why("make check") or "eligible")
        subprocess.run(["/usr/bin/git", "-C", self.repo, "add", "vendor"], check=True, capture_output=True)
        self.assertIn("vendor is a submodule or nested repo", self.why("make check") or "eligible")


class KilledDriver(PeerCase):
    def queue(self):
        try:
            with open(os.path.join(self.home, "peers", "sofia.cleanup.json")) as f:
                return json.load(f)["items"]
        except FileNotFoundError:
            return []

    def test_a_driver_killed_while_copying_leaves_a_folder_that_is_cleaned(self):
        self.ok("link", "refresh", "sofia")
        open(os.path.join(self.rhome, "rsync-slow"), "w").close()
        self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: self.remote_temp())
        self.assertEqual(len(self.queue()), 1)
        self.assertEqual(self.status()["cleanup_pending"], 0)
        self.ok("link", "refresh", "sofia")
        self.assertEqual(len(self.remote_temp()), 1)
        p.kill()
        p.wait(timeout=10)
        time.sleep(4)
        self.assertEqual(self.status()["cleanup_pending"], 1)
        self.wait_until(lambda: not self.ok("link", "refresh", "sofia") or self.remote_temp() == [])
        self.assertEqual(self.queue(), [])

    def test_a_driver_killed_while_the_job_owes_results_keeps_the_folder(self):
        fakepeer.write_exec(os.path.join(self.rhome, "fakebin", "cargo"), "#!/bin/sh\necho r > r.txt\ntouch \"$HOME/job-running\"\ni=0\nwhile [ ! -e \"$HOME/job-stop\" ] && [ $i -lt 300 ]; do sleep 0.2; i=$((i+1)); done\n")
        self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--return", "r.txt", "--", "cargo", "test", cwd=self.repo)
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "job-running")), timeout=120)
        p.kill()
        p.wait(timeout=30)
        open(os.path.join(self.rhome, "job-stop"), "w").close()
        self.wait_until(lambda: glob.glob(os.path.join(self.rhome, "Downloads", "CPU Savior", "*", ".cpu-savior.alive")) and any("done " in open(a).read() for a in glob.glob(os.path.join(self.rhome, "Downloads", "CPU Savior", "*", ".cpu-savior.alive"))), timeout=120)
        for _ in range(3):
            self.ok("link", "refresh", "sofia")
        self.assertEqual(len(self.remote_temp()), 1)
        row = json.loads(self.cli("status", "--json").stdout)["cleanup_aged"][0]
        self.assertIn("ended before the copy-back", row["note"])
        self.assertIn("fetch: rsync", row["note"])


class TempParent(PeerCase):
    def test_the_lane_temp_folder_is_removed_only_when_it_is_empty(self):
        parent = os.path.join(self.rhome, "Downloads", "CPU Savior")
        self.hog()
        self.assertEqual(self.job().returncode, 0)
        self.assertFalse(os.path.exists(parent))
        os.makedirs(os.path.join(parent, "other"))
        self.assertEqual(self.job().returncode, 0)
        self.assertEqual(os.listdir(parent), ["other"])


class HungPeer(PeerCase):
    def test_a_hung_peer_is_unavailable_and_the_job_runs_here(self):
        self.env["CPU_GUARD_SSH_TIMEOUT"] = "1"
        open(os.path.join(self.rhome, "hang"), "w").close()
        hog = self.hog()
        started = time.time()
        r = self.job_after_the_hog(hog=hog, until=lambda: "no answer within 1s" in self.log_text())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        self.assertLess(time.time() - started, 18)
        self.assertIn("no answer within 1s", self.log_text())


class Returns(PeerCase):
    def lane_returns(self):
        with open(os.path.join(self.home, "config.json")) as f:
            return json.load(f)["lanes"]["repo"].get("offload_return")

    def test_the_lane_return_list_has_a_setter_that_refuses_bad_values(self):
        self.ok("lane", "set", "repo", "--return", "out/*.log", "--return", "out/report.txt")
        self.assertEqual(self.lane_returns(), ["out/*.log", "out/report.txt"])
        for bad in ("../x", ".*", "a b"):
            self.assertEqual(self.cli("lane", "set", "repo", "--return", bad).returncode, 2, bad)
        self.assertEqual(self.lane_returns(), ["out/*.log", "out/report.txt"])
        self.ok("lane", "set", "repo", "--no-return")
        self.assertEqual(self.lane_returns(), [])

    def test_a_bad_hand_edited_return_is_logged_and_the_job_runs_here(self):
        self.ok("lane", "set", "repo", "--cores", "1")
        path = os.path.join(self.home, "config.json")
        with open(path) as f:
            config = json.load(f)
        config["lanes"]["repo"]["offload_return"] = ["../x"]
        with open(path, "w") as f:
            json.dump(config, f)
        r = self.job_after_the_hog()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        self.assertIn("hello from", r.stdout)
        self.assertIn("bad offload_return", self.log_text())


class Rsync(PeerCase):
    def fake(self, folder, takes_s):
        path = os.path.join(self.work, folder, "rsync")
        fakepeer.write_exec(path, "#!/bin/sh\n%s\n" % ("exit 0" if takes_s else 'case " $* " in *" -s "*) echo "invalid option -- s" >&2; exit 1;; esac'))
        return path

    def test_an_rsync_without_s_here_is_passed_over_and_alone_keeps_the_job_here(self):
        bad, good = self.fake("old", False), self.fake("new", True)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.pop("CPU_GUARD_RSYNC", None)
        os.environ["PATH"] = os.path.dirname(bad)
        self.addCleanup(setattr, cg.transport, "RSYNC_PLACES", cg.transport.RSYNC_PLACES)
        cg.transport.RSYNC_PLACES = (good,)
        self.assertEqual(cg.transport.rsync_bin(), good)
        self.env["CPU_GUARD_RSYNC"] = bad
        r = self.job_after_the_hog()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)
        os.environ["CPU_GUARD_RSYNC"] = bad
        self.assertIn("keeps names with spaces", cg.qualify.job_reason({}, "repo", ["make", "check"], self.repo)[1])

    def test_the_peer_probe_names_only_an_rsync_that_takes_s(self):
        bad, good = self.fake("old", False), self.fake("new", True)
        line = [l for l in cg.peers.PROBE.splitlines() if l.startswith("echo @rsync")][0]
        line = line.replace("/usr/local/bin/rsync /opt/homebrew/bin/rsync /usr/bin/rsync", "%s %s" % (shlex.quote(bad), shlex.quote(good)))
        out = subprocess.run(["/bin/sh", "-c", line], capture_output=True, text=True).stdout
        self.assertEqual(out.splitlines(), ["@rsync", good])


class KeepsItsPlace(PeerCase):
    def test_the_local_fallback_after_a_failed_copy_keeps_the_original_place(self):
        self.ok("link", "refresh", "sofia")
        open(os.path.join(self.rhome, "rsync-slow"), "w").close()
        open(os.path.join(self.rhome, "rsync-fails"), "w").close()
        self.hog()
        first = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--who", "aaaaaaaa", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: [r for r in self.status()["running"] if r.get("remote")])
        second = self.popen_cli("run", "--cores", "1", "--lane", "other", "--sofia", "no", "--who", "bbbbbbbb", "--", "sleep", "1", cwd=self.work)
        self.wait_until(lambda: [q for q in self.status()["queue"] if q["who"] == "bbbbbbbb"])
        queue = self.wait_until(lambda: [q["who"] for q in self.status()["queue"]] if len(self.status()["queue"]) == 2 else None)
        self.assertEqual(queue, ["aaaaaaaa", "bbbbbbbb"])
        first.kill()
        second.kill()


class SpacedPaths(PeerCase):
    def peer_parent(self):
        d = os.path.join(helpers.TMPROOT, "a path with spaces")
        os.makedirs(d, exist_ok=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d

    def peer_build(self):
        d = os.path.join(helpers.TMPROOT, "a path with spaces", "checkout link")
        os.makedirs(d, exist_ok=True)
        link = os.path.join(d, "cpu guard")
        if not os.path.islink(link):
            os.symlink(helpers.CLI, link)
        return {"cli": link}

    def test_the_peer_guard_runs_from_a_path_with_spaces(self):
        self.assertIn(" ", self.peer_root)
        guard = os.path.join(self.rhome, ".claude", "scripts", "cpu-guard")
        r = subprocess.run([guard, "status", "--json"], capture_output=True, text=True, env=dict(self.env, HOME=self.rhome))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["version"], helpers.VERSION)

    def test_a_job_runs_on_a_peer_whose_paths_have_spaces(self):
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hello from", r.stdout)


class Switches(PeerCase):
    def stays_here(self, *extra):
        r = self.job_after_the_hog(*extra)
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
        self.assertTrue(ran_under(r.stdout, self.rhome), r.stdout)
        hog.terminate()

    def enter_note(self, who, *args, **kw):
        hog = self.hog()
        p = self.popen_cli("enter", "--lane", "repo", "--holder", str(self.holder().pid), "--cores", "1", "--who", who, *args, **kw)
        found = self.wait_until(lambda: [q for q in self.status()["queue"] if q["who"] == who])
        p.kill()
        p.wait(timeout=10)
        self.free(hog)
        return found[0]["offload"]

    def test_enter_takes_the_same_per_job_switch_as_run(self):
        stay = "this job asked to stay here (--sofia no)"
        shell = "enter holds a shell: its commands run on this Mac"
        self.assertEqual(self.enter_note("e0000001", "--sofia", "no"), stay)
        self.assertEqual(self.enter_note("e0000002", "--sofia", "yes"), shell)
        self.assertEqual(self.enter_note("e0000003", "--sofia", "auto"), shell)
        self.assertEqual(self.enter_note("e0000004"), shell)
        self.assertEqual(self.cli("enter", "--sofia", "maybe").returncode, 2)

    def test_enter_follows_the_lane_override_the_default_and_the_global_switch(self):
        self.ok("lane", "set", "repo", "--sofia", "no")
        self.assertEqual(self.enter_note("e0000005", "--sofia", "auto"), "lane repo is set to stay here")
        self.assertEqual(self.enter_note("e0000006", "--sofia", "yes"), "enter holds a shell: its commands run on this Mac")
        self.ok("lane", "set", "repo", "--sofia", "yes")
        self.assertEqual(self.enter_note("e0000007", "--sofia", "no"), "this job asked to stay here (--sofia no)")
        self.ok("lane", "set", "repo", "--sofia", "auto")
        self.ok("link", "set-default", "off")
        self.assertEqual(self.enter_note("e0000008", "--sofia", "auto"), "Sofia is off by default (link set-default off)")
        self.assertEqual(self.enter_note("e0000009", "--sofia", "yes"), "enter holds a shell: its commands run on this Mac")
        self.ok("link", "sofia", "off")
        self.assertEqual(self.enter_note("e000000a", "--sofia", "yes"), "Sofia is switched off (link sofia off)")

    def test_the_environment_switch_is_the_default_for_enter_run_and_the_door(self):
        self.assertEqual(self.enter_note("e000000b", env={"CPU_GUARD_SOFIA": "no"}), "this job asked to stay here (--sofia no)")
        self.assertEqual(self.enter_note("e000000c", "--sofia", "yes", env={"CPU_GUARD_SOFIA": "no"}), "enter holds a shell: its commands run on this Mac")
        r = self.cli("enter", "--sofia", "maybe", env={"CPU_GUARD_SOFIA": "no"})
        self.assertEqual(r.returncode, 2)
        r = self.job_after_the_hog(env={"CPU_GUARD_SOFIA": "no"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)

    def test_a_job_flag_no_beats_a_lane_yes_and_a_lane_no_loses_to_a_job_flag_yes(self):
        self.ok("lane", "set", "repo", "--sofia", "yes")
        self.stays_here("--sofia", "no")
        self.ok("lane", "set", "repo", "--sofia", "no")
        hog = self.hog()
        r = self.job("--sofia", "yes")
        self.assertTrue(ran_under(r.stdout, self.rhome), r.stdout)
        hog.terminate()

    def test_a_job_flag_yes_does_not_force_an_xcode_job_across(self):
        r = self.job_after_the_hog("--sofia", "yes", cmd=("xcodebuild", "-version"))
        self.assertNotIn(self.rhome, r.stdout)


class PeerCap(PeerCase):
    peer_env = {"CPU_GUARD_FAKE_CPU": "80,10,10", "CPU_GUARD_FAKE_LOAD": "0", "CPU_GUARD_FAKE_MEMORY": "1", "CPU_GUARD_FAKE_MEM_AVAIL": "20"}

    def test_a_peer_already_over_the_cap_gets_nothing(self):
        self.hog()
        r = self.cli("link", "check", "sofia")
        self.assertEqual(r.returncode, 0, r.stderr)
        job = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: [q for q in self.status()["queue"] if q["offload"] == "eligible"], timeout=90)
        time.sleep(3)
        self.assertIsNone(job.poll())
        s = self.status()
        self.assertEqual([r["host"] for r in s["running"]], [s["host"]])
        self.assertEqual(s["queue"][0]["offload"], "eligible")
        job.kill()


class StreamCase(PeerCase):
    def setUp(self):
        PeerCase.setUp(self)
        saved = dict(os.environ)
        os.environ.update(self.env)
        os.environ["CPU_GUARD_HOME"] = self.home
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        cg.log.reset_logs()
        self.addCleanup(cg.log.reset_logs)
        self.folder = os.path.join(self.rhome, "job folder")
        os.makedirs(self.folder)
        self.sent = []
        real_send = subprocess.Popen.send_signal
        subprocess.Popen.send_signal = lambda child, signum: self.sent.append(signum) or real_send(child, signum)
        self.addCleanup(setattr, subprocess.Popen, "send_signal", real_send)

    def stream(self, script, out, abandon=None):
        return cg.transport.ssh_stream("fakehost", script, shlex.quote(self.folder), out, abandon)

    def pid_in(self, name):
        with open(os.path.join(self.rhome, name)) as f:
            return int(f.read())

    def reap(self, pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False


class Recorder:
    def __init__(self, abandon_on=None, event=None):
        self.chunks = []
        self.abandon_on = abandon_on
        self.event = event

    def write(self, data):
        self.chunks.append((time.time(), data))
        if self.abandon_on and self.abandon_on in data:
            self.event.set()

    def flush(self):
        pass

    def text(self):
        return b"".join(d for _, d in self.chunks)


class PidReuse(StreamCase):
    def test_a_recorded_pid_with_another_start_time_is_not_signalled(self):
        child = subprocess.Popen(["/bin/sleep", "30"], start_new_session=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        started = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(child.pid)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C")).stdout
        journey = cg.remote.Journey.__new__(cg.remote.Journey)
        journey.name, journey.host, journey.ticket, journey.remote_pid = "sofia", "fakehost", "t-1", None
        journey.run_done = threading.Event()
        journey.pidfile = shlex.quote(os.path.join(self.folder, "pid"))
        for text, gone in (("%d\nMon Jan  1 00:00:00 2001\n" % child.pid, False), ("%d\n%s" % (child.pid, started), True)):
            with open(os.path.join(self.folder, "pid"), "w") as f:
                f.write(text)
            journey.stop_remote(signal.SIGTERM, False)
            time.sleep(0.5)
            self.assertEqual(child.poll() is not None, gone)
        self.assertIn("no longer that job", self.log_text())


class OrphanedChild(StreamCase):
    def test_a_child_left_holding_the_job_output_never_holds_the_stream_and_is_never_signalled(self):
        script = "sh -c 'while [ -d \"$0\" ]; do echo orphan-noise; sleep 0.2; done' %s & echo $! > %s; echo hello" % (shlex.quote(self.rhome), shlex.quote(os.path.join(self.rhome, "orphan.pid")))
        out = Recorder()
        started = time.time()
        rc = self.stream(script, out)
        took = time.time() - started
        orphan = self.pid_in("orphan.pid")
        self.addCleanup(self.reap, orphan)
        self.assertEqual(rc, 0)
        self.assertIn(b"hello\n", out.text())
        self.assertLess(took, helpers.soon(2.5))
        self.assertEqual(self.sent, [])
        time.sleep(0.8)
        self.assertTrue(self.alive(orphan))
        self.reap(orphan)

    def test_the_first_program_on_the_connection_stays_until_the_output_is_done(self):
        out = Recorder()
        self.assertEqual(self.stream("for i in 1 2 3 4 5 6; do echo tick $i; sleep 0.5; done; exit 7", out), 7)
        self.assertEqual(out.text().count(b"tick"), 6)

    def test_output_is_live_stdout_and_stderr_stay_apart_and_big_output_arrives_whole(self):
        out = Recorder()
        started = time.time()
        rc = self.stream("echo early; sleep %.1f; yes | head -n 200000; echo err >&2" % helpers.soon(2), out)
        self.assertEqual(rc, 0)
        self.assertLess(out.chunks[0][0] - started, helpers.soon(1.5))
        self.assertEqual(out.chunks[0][1], b"early\n")
        self.assertEqual(out.text().splitlines().count(b"y"), 200000)
        self.assertNotIn(b"err", out.text())


class SlowReader(StreamCase):
    def gated(self):
        gate = threading.Event()

        class Gated(Recorder):
            def write(inner, data):
                gate.wait(60)
                Recorder.write(inner, data)
        return gate, Gated()

    def test_a_drop_lands_at_the_gap_as_its_own_line_and_every_line_is_whole(self):
        flag = os.path.join(self.rhome, "numbered-done")
        gate, out = self.gated()
        script = "awk 'BEGIN{for(i=1;i<=300000;i++) printf \"line %%06d\\n\", i}'; echo done > %s" % shlex.quote(flag)
        result = []
        t = threading.Thread(target=lambda: result.append(self.stream(script, out)))
        t.start()
        self.wait_until(lambda: os.path.exists(flag))
        gate.set()
        t.join(30)
        self.assertEqual(result, [0])
        lines = [l for l in out.text().split(b"\n") if l]
        numbers = []
        notes = 0
        for l in lines:
            if l.startswith(b"[cpu-guard: "):
                self.assertRegex(l, rb"^\[cpu-guard: \d+ bytes of output dropped while the link was slow\]$")
                notes += 1
            else:
                self.assertRegex(l, rb"^line \d{6}$")
                numbers.append(int(l[5:]))
        self.assertGreaterEqual(notes, 1)
        self.assertEqual(numbers, sorted(numbers))
        self.assertEqual(numbers[-1], 300000)

    def test_the_relay_keeps_flushing_after_the_job_closed_its_pipes_and_is_still_running(self):
        gate, out = self.gated()
        threading.Timer(1.5, gate.set).start()
        started = time.time()
        rc = self.stream("head -c 3000000 /dev/zero | tr '\\0' x; exec >&- 2>&-; sleep %.1f; exit 3" % helpers.soon(6), out)
        self.assertEqual(rc, 3)
        self.assertLess(out.chunks[-1][0] - started, helpers.soon(5.0))
        self.assertGreater(out.text().count(b"x"), 900000)


class AbandonedStream(StreamCase):
    def test_a_job_printing_more_than_the_pipe_holds_after_abandon_still_finishes_with_its_own_code(self):
        flag = os.path.join(self.rhome, "finished")
        trap = shlex.quote("echo sigpipe > " + shlex.quote(flag + ".pipe"))
        script = "echo first; sleep 1; trap %s PIPE; yes | head -n 2000000; echo \"$?\" > %s; echo done > %s; exit 7" % (trap, shlex.quote(flag + ".rc"), shlex.quote(flag))
        event = threading.Event()
        rc = self.stream(script, Recorder(b"first", event), event)
        self.assertIsNone(rc)
        self.wait_until(lambda: os.path.exists(flag))
        self.assertFalse(os.path.exists(flag + ".pipe"))
        self.assertEqual(self.sent, [])
        self.assertFalse(os.path.exists(os.path.join(self.rhome, "ssh-signalled")))

    def test_the_jobs_own_writes_and_exit_code_are_untouched_after_the_reader_is_gone(self):
        flag = os.path.join(self.rhome, "own")
        inner = "head -c 4000000 /dev/zero | tr \"\\\\0\" x; echo $? > %s; exit 7" % shlex.quote(flag + ".write")
        script = ("echo first; sleep 1; sh -c %s; echo $? > %s; echo done > %s"
                  % (shlex.quote(inner), shlex.quote(flag + ".exit"), shlex.quote(flag)))
        event = threading.Event()
        self.assertIsNone(self.stream(script, Recorder(b"first", event), event))
        self.wait_until(lambda: os.path.exists(flag))
        with open(flag + ".write") as f:
            self.assertEqual(f.read().strip(), "0")
        with open(flag + ".exit") as f:
            self.assertEqual(f.read().strip(), "7")

    def test_bytes_held_back_as_a_possible_marker_are_flushed_when_the_wait_ends(self):
        event = threading.Event()
        out = Recorder(b"y", event)
        self.assertIsNone(self.stream("printf 'y\\nx__CPU_SAV'; sleep 4", out, event))
        self.assertEqual(out.text(), b"y\nx__CPU_SAV")

    def test_the_abandoned_ssh_is_reaped_without_a_signal(self):
        event = threading.Event()
        before = len(cg.transport._ACTIVE)
        self.stream("echo first; sleep 1", Recorder(b"first", event), event)
        self.assertEqual(len(cg.transport._ACTIVE), before)
        self.assertEqual(self.sent, [])


class SlowLink(StreamCase):
    def test_a_job_never_waits_on_a_reader_that_is_open_but_not_reading(self):
        flag = os.path.join(self.rhome, "slow-done")
        gate = threading.Event()

        class Gated(Recorder):
            def write(self, data):
                gate.wait(60)
                Recorder.write(self, data)
        out = Gated()
        result = []
        t = threading.Thread(target=lambda: result.append(self.stream("head -c 6000000 /dev/zero | tr '\\0' x; echo done > %s; exit 0" % shlex.quote(flag), out)))
        t.start()
        self.wait_until(lambda: os.path.exists(flag))
        self.assertTrue(t.is_alive())
        gate.set()
        t.join(30)
        self.assertEqual(result, [0])
        text = out.text()
        self.assertEqual(text.count(b"bytes of output dropped while the link was slow]"), 1)
        self.assertLess(len(text), 6000000)

    def test_a_partial_line_arrives_at_once(self):
        out = Recorder()
        started = time.time()
        rc = self.stream("printf abc; sleep %.1f; printf 'd\\n'" % helpers.soon(2), out)
        self.assertEqual(rc, 0)
        self.assertEqual(out.chunks[0][1], b"abc")
        self.assertLess(out.chunks[0][0] - started, helpers.soon(1.0))
        self.assertEqual(out.text(), b"abcd\n")

    def test_every_kind_of_setup_failure_is_a_refusal_with_its_reason_and_the_job_never_starts(self):
        started = os.path.join(self.rhome, "started")
        script = "touch %s" % shlex.quote(started)
        os.makedirs(os.path.join(self.folder, cg.transport.ALIVE))
        with self.assertRaises(cg.transport.SetupFailed) as caught:
            self.stream(script, Recorder())
        self.assertIn("cannot write", str(caught.exception))
        os.rmdir(os.path.join(self.folder, cg.transport.ALIVE))
        self.folder = os.path.join(self.rhome, "no such folder")
        with self.assertRaises(cg.transport.SetupFailed) as caught:
            self.stream(script, Recorder())
        self.assertIn("No such file", str(caught.exception))
        self.folder = os.path.join(self.rhome, "job folder")
        real = cg.transport.stream_command
        cg.transport.stream_command = lambda *a: real(*a).replace("/usr/bin/perl", "/nonexistent/perl")
        self.addCleanup(setattr, cg.transport, "stream_command", real)
        with self.assertRaises(cg.transport.SetupFailed) as caught:
            self.stream(script, Recorder())
        self.assertIn("could not start the job on fakehost", str(caught.exception))
        self.assertFalse(os.path.exists(started))
        self.assertIn("could not start the job on fakehost", self.log_text())

    def test_the_relay_source_is_not_on_the_command_line(self):
        out = Recorder()
        seen = []

        class Watch(Recorder):
            def write(inner, data):
                Recorder.write(inner, data)
                if not seen:
                    seen.append(subprocess.run(["/bin/ps", "-ax", "-o", "command="], capture_output=True, text=True).stdout)
        nonce = "0123456789abcdef01234567"
        real = cg.transport.new_nonce
        cg.transport.new_nonce = lambda: nonce
        self.addCleanup(setattr, cg.transport, "new_nonce", real)
        self.stream("echo up; sleep 1", Watch())
        self.assertNotIn("use strict", seen[0])
        self.assertNotIn(nonce, seen[0])
        self.assertIn(cg.transport.RELAY_FILE, seen[0])

    def test_the_relay_ignores_every_catchable_signal_and_the_job_finishes_with_its_own_code(self):
        flag = os.path.join(self.rhome, "go")
        result = []
        t = threading.Thread(target=lambda: result.append(self.stream("while [ ! -e %s ]; do sleep 0.1; done; exit 7" % shlex.quote(flag), Recorder())))
        t.start()
        alive = os.path.join(self.folder, cg.transport.ALIVE)
        self.wait_until(lambda: os.path.exists(alive) and open(alive).read().count("\n") >= 2)
        relay = int(open(alive).read().split()[0])
        for name in ("TERM", "HUP", "INT", "QUIT", "USR1", "USR2", "ALRM", "TSTP", "TTIN", "TTOU"):
            os.kill(relay, getattr(signal, "SIG" + name))
            time.sleep(0.1)
        self.assertTrue(self.alive(relay))
        self.assertTrue(t.is_alive())
        open(flag, "w").close()
        t.join(20)
        self.assertEqual(result, [7])

    def test_interrupted_reads_and_writes_lose_no_bytes(self):
        out = Recorder()
        result = []
        script = "i=0; while [ $i -lt 40 ]; do head -c 20000 /dev/zero | tr '\\0' x; sleep 0.05; i=$((i+1)); done"
        t = threading.Thread(target=lambda: result.append(self.stream(script, out)))
        t.start()
        alive = os.path.join(self.folder, cg.transport.ALIVE)
        self.wait_until(lambda: os.path.exists(alive) and open(alive).read().count("\n") >= 2)
        relay = int(open(alive).read().split()[0])
        while t.is_alive():
            try:
                os.kill(relay, signal.SIGCONT)
            except ProcessLookupError:
                break
            time.sleep(0.003)
        t.join(20)
        self.assertEqual(result, [0])
        self.assertEqual(out.text().count(b"x"), 800000)


class OutputNeverHoldsTheFolder(StreamCase):
    def peer(self):
        return {"trash": os.path.join(self.rhome, "fakebin", "trash")}

    def test_a_folder_with_a_live_job_is_not_trashed_even_before_the_peer_shows_the_job(self):
        script = "echo $$ > %s; sleep 3" % shlex.quote(os.path.join(self.rhome, "job.pid"))
        tmp = "Downloads/CPU Savior/repo-t-9-mbp"
        folder = os.path.join(self.rhome, tmp)
        os.makedirs(folder)
        self.folder = folder
        done = []
        t = threading.Thread(target=lambda: done.append(self.stream(script, Recorder())))
        t.start()
        self.wait_until(lambda: os.path.exists(os.path.join(self.rhome, "job.pid")))
        with self.assertRaises(cg.cleanup.Held):
            cg.cleanup.trash_folder("fakehost", self.peer(), tmp)
        self.assertTrue(os.path.isdir(folder))
        t.join()
        self.wait_until(lambda: cg.cleanup.trash_folder("fakehost", self.peer(), tmp))
        self.assertFalse(os.path.exists(folder))


class LeftoverProcess(StreamCase):
    def start_leftover(self, tmp):
        self.folder = os.path.join(self.rhome, tmp)
        os.makedirs(self.folder)
        script = "sleep 40 & echo $! > %s; echo gone" % shlex.quote(os.path.join(self.rhome, "child.pid"))
        self.stream(script, Recorder())
        child = self.pid_in("child.pid")
        self.addCleanup(self.reap, child)
        return child

    def test_a_leftover_process_waits_out_the_settle_time_then_gets_its_own_reason_logged_once_and_shown_in_status(self):
        settle = mock.patch.object(cg.cleanup, "SETTLE_S", int(helpers.soon(cg.cleanup.SETTLE_S)) + 5)
        settle.start()
        self.addCleanup(settle.stop)
        tmp = "Downloads/CPU Savior/repo-t-9-mbp"
        child = self.start_leftover(tmp)
        self.ok("link", "refresh", "sofia")
        self.assertFalse(cg.cleanup.clean("sofia", "fakehost", tmp, 0.0, "mbp-t-9"))
        self.assertNotIn("folder kept: leftover", self.log_text())
        time.sleep(cg.cleanup.SETTLE_S + 1.5)
        cg.cleanup.retry("sofia", "fakehost")
        cg.cleanup.retry("sofia", "fakehost")
        self.assertTrue(os.path.isdir(self.folder))
        text = self.log_text()
        self.assertEqual(text.count("folder kept: leftover process"), 1, text)
        self.assertIn("of finished job t-9 still running on sofia", text)
        row = json.loads(self.cli("status", "--json").stdout)["cleanup_aged"][0]
        self.assertEqual(row["tmp"], tmp)
        self.assertIn("leftover process", row["note"])
        self.assertTrue(self.alive(child))
        self.reap(child)
        self.wait_until(lambda: cg.cleanup.retry("sofia", "fakehost") == 1)
        self.assertFalse(os.path.exists(self.folder))

    def test_the_last_known_reason_stays_while_the_peer_cannot_be_asked(self):
        tmp = "Downloads/CPU Savior/repo-t-7-mbp"
        self.ok("link", "refresh", "sofia")
        cg.cleanup.write("sofia", [{"tmp": tmp, "since_ts": time.time(), "not_before": 0, "leftover": "4242"}])
        open(os.path.join(self.rhome, "unreachable"), "w").close()
        cg.cleanup.retry("sofia", "fakehost")
        self.assertEqual(cg.cleanup.read("sofia")[0]["leftover"], "4242")
        os.unlink(os.path.join(self.rhome, "unreachable"))
        os.makedirs(os.path.join(self.rhome, tmp))
        cg.cleanup.write("sofia", [{"tmp": tmp, "since_ts": time.time(), "not_before": 0, "leftover": "4242"}])
        cg.peers.write("sofia", dict(cg.peers.read("sofia"), trash="/nonexistent/trash"))
        cg.cleanup.retry("sofia", "fakehost")
        self.assertNotIn("leftover", cg.cleanup.read("sofia")[0])

    def test_a_relay_still_alive_within_the_settle_time_is_running_not_a_leftover(self):
        tmp = "Downloads/CPU Savior/repo-t-6-mbp"
        folder = os.path.join(self.rhome, tmp)
        os.makedirs(folder)
        peer = {"trash": os.path.join(self.rhome, "fakebin", "trash")}
        started = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True).stdout.strip()
        alive = os.path.join(folder, cg.transport.ALIVE)
        for ago, leftover in ((0, False), (60, True)):
            with open(alive, "w") as f:
                f.write("%d\n%s\ndone %d\n" % (os.getpid(), started, time.time() - ago))
            with self.assertRaises(cg.cleanup.Held) as held:
                cg.cleanup.trash_folder("fakehost", peer, tmp)
            self.assertEqual(held.exception.leftover, leftover)

    def test_a_reused_pid_with_another_start_time_does_not_hold_a_folder(self):
        tmp = "Downloads/CPU Savior/repo-t-8-mbp"
        folder = os.path.join(self.rhome, tmp)
        os.makedirs(folder)
        alive = os.path.join(folder, cg.transport.ALIVE)
        peer = {"trash": os.path.join(self.rhome, "fakebin", "trash")}
        started = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True).stdout.strip()
        with open(alive, "w") as f:
            f.write("%d\nMon Jan  1 00:00:00 2001\n" % os.getpid())
        self.assertTrue(cg.cleanup.trash_folder("fakehost", peer, tmp))
        self.assertFalse(os.path.exists(folder))
        os.makedirs(folder)
        with open(alive, "w") as f:
            f.write("%d\n%s\n" % (os.getpid(), started))
        with self.assertRaises(cg.cleanup.Held):
            cg.cleanup.trash_folder("fakehost", peer, tmp)


class NeverStarted(PeerCase):
    def test_a_job_whose_relay_cannot_start_ends_126_with_the_reason_and_its_folder_is_queued(self):
        open(os.path.join(self.rhome, "no-perl"), "w").close()
        self.hog()
        r = self.job()
        self.assertEqual(r.returncode, 126, (r.stdout, r.stderr))
        self.assertIn("could not start the job on fakehost", r.stderr)
        self.assertIn("could not start the job on fakehost", self.log_text())
        self.assertEqual(self.status()["cleanup_pending"], 1)
        self.assertEqual(len(self.remote_temp()), 1)
        self.assertNotIn("lost the connection", r.stderr)


class PerlMissing(PeerCase):
    def test_a_peer_without_perl_does_not_qualify_and_the_job_stays_here(self):
        self.assertIn("@perl", cg.peers.PROBE)
        parsed, _ = cg.peers.parse("sofia", "fakehost", self.probe_text(perl=True))
        self.assertIsNone(parsed["unusable"])
        parsed, _ = cg.peers.parse("sofia", "fakehost", self.probe_text(perl=False))
        self.assertIn("no /usr/bin/perl", parsed["unusable"])
        parsed["checked_ts"] = time.time() + 3600
        self.ok("link", "refresh", "sofia")
        cg.peers.write.__globals__["os"].environ["CPU_GUARD_HOME"] = self.home
        with open(os.path.join(self.home, "peers", "sofia.json"), "w") as f:
            json.dump(parsed, f)
        self.hog()
        job = self.popen_cli("run", "--cores", "1", "--lane", "repo", "--", "make", "check", cwd=self.repo)
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        time.sleep(2)
        self.assertIsNone(job.poll())
        self.assertEqual([r["host"] for r in self.status()["running"]], [self.status()["host"]])
        self.assertIn("no /usr/bin/perl", self.log_text())
        job.kill()

    def probe_text(self, perl):
        status = json.dumps(self.status())
        lines = ["@arch", "arm64", "@os", "12.7", "@swift", "Swift version 5.7", "@ram", "34359738368", "@pagesize", "4096", "@vm", "Pages free: 1000.", "@disk", "/dev/x 1 2 900000000 1% /",
                 "@rsync", "/usr/bin/rsync", "@trash", "/usr/local/bin/trash", "@perl"] + (["/usr/bin/perl"] if perl else []) + ["@status", status]
        return "\n".join(lines)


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
        r = subprocess.run(["/bin/sh", "-c", reason.split("\n", 1)[1].replace(shlex.quote(helpers.CLI), shlex.quote(helpers.PY) + " " + shlex.quote(helpers.CLI))], capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(self.rhome, r.stdout)

    def test_builds_the_global_switch_and_other_directories_keep_the_enter_form(self):
        self.assertIn(" enter --holder ", self.door("swift build"))
        self.env["CPU_GUARD_SOFIA"] = "no"
        self.assertIn(" enter --holder ", self.door("make check"))
        self.ok("link", "set-default", "off")
        self.env["CPU_GUARD_SOFIA"] = "yes"
        self.assertIn(" run --lane repo ", self.door("make check"))
        self.env["CPU_GUARD_SOFIA"] = "maybe"
        self.assertIn(" enter --holder ", self.door("make check"))
        self.assertIn("CPU_GUARD_SOFIA", self.log_text("door-errors.log"))
        del self.env["CPU_GUARD_SOFIA"]
        self.ok("link", "set-default", "on")
        self.assertIn(" enter --holder ", self.door("make check", cwd=self.work))
        self.ok("link", "sofia", "off")
        self.assertIn(" enter --holder ", self.door("make check"))


ODD = "od d 'q' \"r\" $HOME x"
ODD_IN_GIT = ODD.replace('"', "")


class OddRoot:
    def odd_dir(self, parent):
        d = os.path.join(parent, ODD)
        os.makedirs(d, exist_ok=True)
        return d

    def peer_parent(self):
        own = tempfile.mkdtemp(prefix="odd-", dir=helpers.TMPROOT)
        self.addCleanup(shutil.rmtree, own, True)
        return self.odd_dir(own)

    def peer_build(self):
        link = os.path.join(self.odd_dir(self.work), "cpu guard")
        if not os.path.islink(link):
            os.symlink(helpers.CLI, link)
        return {"cli": link}

    def repo_path(self):
        return os.path.join(self.odd_dir(self.work), "repo")


class OddPaths(OddRoot, PeerCase):
    def repo_files(self):
        recipe = "check:\n\t@echo hello from \"$$(pwd)\"\n\t@mkdir -p out && echo report > out/report.txt && echo spaced > 'out/my report.log' && echo noise > out/other.txt\n"
        return {ODD_IN_GIT + "/Makefile": recipe}

    def test_send_run_return_and_cleanup_survive_a_space_a_quote_and_a_dollar_on_both_sides(self):
        sub = os.path.join(self.repo, ODD_IN_GIT)
        self.hog()
        r = self.cli("run", "--cores", "1", "--lane", "my lane " + ODD, "--return", "out/report.txt", "--return", "out/*.log", "--", "make", "check", cwd=sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(ran_under(r.stdout, self.rhome), r.stdout)
        for name, text in (("report.txt", "report\n"), ("my report.log", "spaced\n")):
            with open(os.path.join(sub, "out", name)) as f:
                self.assertEqual(f.read(), text)
        self.assertEqual(sorted(os.listdir(os.path.join(sub, "out"))), ["my report.log", "report.txt"])
        self.assertEqual(glob.glob(os.path.join(glob.escape(self.rhome), "Downloads", "* temp", "*")), [])
        self.assertEqual(self.status()["cleanup_pending"], 0)
        self.assertNotIn("ERROR", self.log_text())


class OddCleanup(OddRoot, StreamCase):
    def test_cleanup_trashes_exactly_the_folder_it_was_given(self):
        downloads = os.path.join(self.rhome, "Downloads")
        lane = "CPU Savior"
        name = "a " + ODD_IN_GIT + "-t-1 'q' $HOME-mbp"
        target = os.path.join(downloads, lane, name)
        decoys = [os.path.join(downloads, lane, "a"), os.path.join(downloads, "a", "keep"), os.path.join(downloads, "od", "keep")]
        for d in [target] + decoys:
            os.makedirs(d)
        peer = {"trash": os.path.join(self.rhome, "fakebin", "trash")}
        self.assertTrue(cg.cleanup.trash_folder("fakehost", peer, "Downloads/%s/%s" % (lane, name)))
        self.assertFalse(os.path.exists(target))
        self.assertEqual([os.path.isdir(d) for d in decoys], [True, True, True])
        self.assertEqual(len(os.listdir(os.path.join(self.rhome, ".Trash"))), 1)


class OddPathsInterrupt(OddRoot, Interrupt):
    pass


class OddPathsLost(OddRoot, LostWhileRunning):
    pass


if __name__ == "__main__":
    unittest.main()
