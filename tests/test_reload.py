import json
import os
import shlex
import shutil
import subprocess
import time
import unittest

from helpers import GuardCase, ROOT, CLI, PY

OLD_COMMIT = "54bc7c1"


class Reload(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        self.tree = os.path.join(self.work, "kit")
        for d in ("bin", "lib", "hooks"):
            os.makedirs(os.path.join(self.tree, d))
        shutil.copytree(os.path.join(ROOT, "lib", "cpuguard"), os.path.join(self.tree, "lib", "cpuguard"), ignore=shutil.ignore_patterns("__pycache__"))
        self.copy = os.path.join(self.tree, "bin", "cpu-guard")
        shutil.copy(CLI, self.copy)
        shutil.copy(os.path.join(ROOT, "lib", "houselog.py"), os.path.join(self.tree, "lib", "houselog.py"))
        shutil.copy(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), os.path.join(self.tree, "hooks", "cpu-guard-door.py"))

    def put(self, text):
        tmp = self.copy + ".new"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, self.copy)

    def source(self):
        with open(CLI) as f:
            return f.read()

    def first_job(self):
        r = self.cli("enter", "--lane", "L", "--holder", str(self.holder().pid))
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)

    def queued(self):
        return [(q["ticket"], q["position"]) for q in self.status()["queue"]]

    def test_a_waiter_re_execs_new_code_and_keeps_its_ticket_and_place(self):
        self.first_job()
        w = self.spawn([PY, self.copy, "enter", "--lane", "L", "--cores", "2", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(self.source() + "\n\n")
        self.wait_until(lambda: "resumed t-2 lane=L waiter=%d on the new code" % w.pid in self.log_text())
        self.assertIn("code changed: waiter t-2 pid %d re-execs the new code, same ticket" % w.pid, self.log_text())
        self.assertIsNone(w.poll())
        self.assertEqual(self.queued(), [("t-2", 1)])
        self.assertEqual(self.status()["queue"][0]["needs"], 2)
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2 CPU_GUARD_JOBS=2", out, err)
        self.assertIn("CPU Savior: you're in — t-2, lane L, 2 cores", err)
        self.assertEqual(self.log_text().count("queued "), 2)

    def test_a_run_waiter_re_execs_with_its_command_intact(self):
        self.first_job()
        w = self.spawn([PY, self.copy, "run", "--lane", "L", "--", "sh", "-c", 'echo "ran $CPU_GUARD_TICKET -- $0" x'],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(self.source() + "\n\n")
        self.wait_until(lambda: "resumed t-2" in self.log_text())
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertEqual((w.returncode, out.strip()), (0, "ran t-2 -- sh x"), err)
        self.assertEqual(self.status()["running"], [])

    def test_an_update_that_swaps_code_while_the_app_is_gone_keeps_a_run_waiter_in_line(self):
        flag = os.path.join(self.work, "app-flag")
        open(flag, "w").close()
        self.env.update(CPU_GUARD_APP="file:" + flag, CPU_GUARD_APP_GONE="60")
        self.first_job()
        w = self.spawn([PY, self.copy, "run", "--lane", "L", "--", "sh", "-c", "echo waiter-ran"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        os.remove(flag)
        self.put(self.source() + "\n\n")
        self.wait_until(lambda: "resumed t-2" in self.log_text())
        time.sleep(2)
        self.assertIsNone(w.poll())
        self.assertEqual(self.queued(), [("t-2", 1)])
        open(flag, "w").close()
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=30)
        self.assertEqual((w.returncode, out.strip()), (0, "waiter-ran"), err)
        self.assertIn("you're in", err)

    def test_code_that_changes_again_while_checked_is_not_run_until_it_settles(self):
        marker = self.copy + ".probed"
        main_py = os.path.join(self.tree, "lib", "cpuguard", "main.py")
        hook = 'say.out(reload.RESUME_PROTOCOL + "\\n")\n        return 0'
        with open(main_py) as f:
            src = f.read()
        self.assertIn(hook, src)
        moving = src.replace(hook, 'say.out(reload.RESUME_PROTOCOL + "\\n")\n'
                             '        if not __import__("os").path.exists(home.entry_path() + ".probed"):\n'
                             '            open(home.entry_path() + ".probed", "w").close()\n'
                             '            with open(home.entry_path(), "a") as f:\n'
                             '                f.write("\\n")\n'
                             '        return 0')
        self.first_job()
        w = self.spawn([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        with open(main_py + ".new", "w") as f:
            f.write(moving)
        os.replace(main_py + ".new", main_py)
        self.wait_until(lambda: "resumed t-2" in self.log_text())
        self.assertTrue(os.path.exists(marker))
        log = self.log_text()
        self.assertEqual(log.count("code changed again under waiter t-2 while it was checked"), 1)
        self.assertLess(log.index("code changed again under waiter t-2"), log.index("re-execs the new code"))
        self.assertEqual(log.count("re-execs the new code"), 1)
        self.assertEqual(self.queued(), [("t-2", 1)])
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", out, err)

    def test_new_code_that_does_not_compile_is_never_run(self):
        self.first_job()
        w = self.spawn([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(self.source() + "\ndef (:\n")
        self.wait_until(lambda: "code changed under waiter t-2, but the new file cannot resume a ticket" in self.log_text())
        self.assertIn("SyntaxError", self.log_text())
        self.assertNotIn("re-execs", self.log_text())
        self.assertIsNone(w.poll())
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", out, err)

    def old_cli(self):
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:bin/cpu-guard" % OLD_COMMIT], capture_output=True, text=True, timeout=60)
        if old.returncode != 0:
            self.skipTest("no git history here: %s" % old.stderr.strip())
        return old.stdout

    def test_a_rollback_to_code_that_cannot_resume_keeps_the_waiter_on_the_running_code(self):
        old = self.old_cli()
        self.first_job()
        w = self.spawn([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(old)
        self.wait_until(lambda: "code changed under waiter t-2, but the new file cannot resume a ticket" in self.log_text())
        time.sleep(1.0)
        self.assertEqual(self.log_text().count("cannot resume a ticket"), 1)
        self.assertNotIn("re-execs", self.log_text())
        self.assertNotIn("enter failed", self.log_text())
        self.assertIsNone(w.poll())
        self.assertEqual(self.queued(), [("t-2", 1)])
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", out, err)
        self.assertIn("CPU Savior: you're in — t-2", err)

    def release(self, version):
        src = os.path.join(self.work, "rel-" + version)
        if version == "new":
            return ROOT
        tar = subprocess.run(["git", "-C", ROOT, "archive", "cpu-guard-0.1.9", "bin", "lib", "hooks", "install.sh", "VERSION"], capture_output=True, timeout=60)
        if tar.returncode != 0:
            self.skipTest("no tag cpu-guard-0.1.9 here: %s" % tar.stderr.decode().strip())
        os.makedirs(src, exist_ok=True)
        subprocess.run(["tar", "-x", "-C", src], input=tar.stdout, check=True, timeout=60)
        return src

    def install(self, version):
        r = subprocess.run(["/bin/sh", os.path.join(self.release(version), "install.sh")], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def waiters_survive_a_rollback(self, extra):
        claude = os.path.join(self.work, "claude")
        os.makedirs(claude)
        self.env.update(CPU_GUARD_CLAUDE_DIR=claude, CPU_GUARD_TRASH="/usr/bin/true", CPU_GUARD_FAKE_CPU="0,0,100")
        cli = os.path.join(claude, "scripts", "cpu-guard")
        order = os.path.join(self.work, "order")
        self.install("new")
        self.ok_cli(cli, "pool", "set", "1")
        self.ok_cli(cli, "pool", "set-ceiling", "1.0")
        self.ok_cli(cli, "enter", "--lane", "a", "--holder", str(self.holder(120).pid))
        job = "echo %s >> " + shlex.quote(order)
        waiters = [self.spawn([PY, cli, "run", "--lane", "L"] + extra + ["--", "sh", "-c", job % "B"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)]
        self.wait_until(lambda: len(self.queued()) == 1, timeout=30)
        shell = 'eval "$(%s %s enter --holder $$ --lane L %s)" && %s' % (shlex.quote(PY), shlex.quote(cli), " ".join(extra), job % "D")
        waiters.append(self.spawn(["/bin/sh", "-c", shell], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env))
        self.wait_until(lambda: len(self.queued()) == 2, timeout=30)
        for version, seen in (("old", "the new file cannot resume a ticket"), ("new", "resumed t-"), ("old", "the new file cannot resume a ticket")):
            said = self.log_text().count(seen)
            self.install(version)
            self.wait_until(lambda: self.log_text().count(seen) >= said + 2, timeout=30)
        self.assertEqual([t for t, _ in self.queued()], ["t-2", "t-3"])
        self.ok_cli(cli, "leave", "--ticket", "t-1")
        for w in waiters:
            out, err = w.communicate(timeout=60)
            self.assertEqual(w.returncode, 0, err)
            self.assertNotIn("error:", err)
        with open(order) as f:
            self.assertEqual(f.read().split(), ["B", "D"])
        self.assertEqual((self.status()["running"], self.status()["queue"]), ([], []))
        self.assertNotIn("run: guard failed", self.log_text())
        self.assertNotIn("enter failed", self.log_text())

    def ok_cli(self, cli, *args):
        r = subprocess.run([PY, cli] + list(args), capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_waiters_survive_a_rollback_to_0_1_9(self):
        self.waiters_survive_a_rollback([])

    def test_waiters_with_kind_and_mem_survive_a_rollback_to_0_1_9(self):
        self.waiters_survive_a_rollback(["--kind", "make", "--mem", "1"])

    def test_the_resume_probe_answers_only_for_options_it_knows(self):
        self.assertEqual(self.cli("--supports-resume").stdout, "resume 1\n")
        self.assertEqual(self.cli("--supports-resume", "run", "--resume-ticket", "--kind", "--mem").stdout, "resume 1\n")
        r = self.cli("--supports-resume", "enter", "--resume-ticket", "--from-the-future")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("--from-the-future", r.stderr)
        self.assertIn("--from-the-future", self.log_text())

    def test_a_resume_ticket_that_left_the_line_fails_open_and_says_why(self):
        self.first_job()
        r = self.cli("enter", "--lane", "L", "--resume-ticket", "t-9", "--holder", str(self.holder().pid))
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertIn("resume: t-9 is not in the line under waiter", self.log_text())
        self.assertIn("enter failed, letting the job through ungated", self.log_text())
        self.assertEqual(self.queued(), [])

    def test_an_old_code_waiter_at_the_head_holds_new_waiters_until_its_lane_frees(self):
        with open(self.copy, "w") as f:
            f.write(self.old_cli())
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        self.first_job()
        old = self.spawn([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        new = self.popen_cli("enter", "--lane", "K", "--holder", str(self.holder().pid))
        self.wait_until(lambda: self.queued() == [("t-2", 1), ("t-3", 2)])
        time.sleep(1.0)
        self.assertEqual((old.poll(), new.poll()), (None, None))
        self.assertEqual([q["reason"] for q in self.status()["queue"]], ["ready", "behind L (t-2, #1)"])
        self.cli("leave", "--ticket", "t-1")
        o_out, _ = old.communicate(timeout=15)
        n_out, _ = new.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", o_out)
        self.assertIn("CPU_GUARD_TICKET=t-3", n_out)
        admits = [l.split()[3] for l in self.log_text().splitlines() if " admit " in l]
        self.assertEqual(admits, ["t-1", "t-2", "t-3"])

    def test_an_old_code_head_is_passed_over_after_ten_seconds_and_the_next_job_goes(self):
        with open(self.copy, "w") as f:
            f.write(self.old_cli())
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        self.first_job()
        old = self.spawn([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        new = self.popen_cli("enter", "--lane", "K", "--holder", str(self.holder().pid), "--cores", "1")
        out, err = new.communicate(timeout=40)
        self.assertIn("CPU_GUARD_TICKET=t-3", out, err)
        self.assertIsNone(old.poll())
        self.assertEqual(self.queued(), [("t-2", 1)])
        self.assertEqual(self.log_text().count("passed over t-2"), 1)
        self.cli("leave", "--ticket", "t-1")
        o_out, _ = old.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", o_out)

    def test_state_from_before_this_version_reads_and_releases(self):
        h = self.holder()
        state = {"version": 1, "seq": 2, "queue": [],
                 "running": [{"ticket": "t-2", "seq": 2, "lane": "L", "who": "", "label": "old", "cores": 4, "pids": [h.pid],
                              "since": "2026-12-14T17:00:00-08:00", "since_ts": time.time() - 600, "waited": 0.0, "adopted": False}]}
        with open(os.path.join(self.home, "state.json"), "w") as f:
            json.dump(state, f)
        s = self.status()
        self.assertEqual((s["running"][0]["ticket"], s["running"][0]["asked"], s["running"][0]["starting"]), ("t-2", None, False))
        self.assertEqual(self.cli("leave", "--ticket", "t-2").returncode, 0)
        self.assertEqual(self.status()["running"], [])
        self.assertNotIn("corrupt", self.log_text())

    def test_the_code_before_this_version_reads_new_state_and_releases(self):
        with open(self.copy, "w") as f:
            f.write(self.old_cli())
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.first_job()
        r = self.cli("enter", "--lane", "K", "--cores", "1", "--holder", str(self.holder().pid))
        self.assertIn("CPU Savior: you're in — t-2, lane K, 1 core, waited", r.stderr)
        with open(os.path.join(self.home, "state.json")) as f:
            st = json.load(f)
        self.assertIn("cpu_idle", st)
        self.assertEqual(st["running"][1]["asked"], 1)
        r = subprocess.run([PY, self.copy, "status", "--json"], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["ticket"] for x in json.loads(r.stdout)["running"]], ["t-1", "t-2"])
        r = subprocess.run([PY, self.copy, "leave", "--ticket", "t-2"], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.home, "state.json")) as f:
            st = json.load(f)
        self.assertEqual(([x["ticket"] for x in st["running"]], st["last_admit_ts"] > 0, "cpu_idle" in st), (["t-1"], True, True))
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        self.assertEqual(self.status()["running"], [])
        self.assertNotIn("corrupt", self.log_text())


if __name__ == "__main__":
    unittest.main()
