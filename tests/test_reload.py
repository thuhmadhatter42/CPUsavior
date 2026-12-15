import json
import os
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
        w = subprocess.Popen([PY, self.copy, "enter", "--lane", "L", "--cores", "2", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.procs.append(w)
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
        w = subprocess.Popen([PY, self.copy, "run", "--lane", "L", "--", "sh", "-c", 'echo "ran $CPU_GUARD_TICKET -- $0" x'],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.procs.append(w)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(self.source() + "\n\n")
        self.wait_until(lambda: "resumed t-2" in self.log_text())
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertEqual((w.returncode, out.strip()), (0, "ran t-2 -- sh x"), err)
        self.assertEqual(self.status()["running"], [])

    def test_new_code_that_does_not_compile_is_never_run(self):
        self.first_job()
        w = subprocess.Popen([PY, self.copy, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.procs.append(w)
        self.wait_until(lambda: self.queued() == [("t-2", 1)])
        self.put(self.source() + "\ndef (:\n")
        self.wait_until(lambda: "code changed under waiter t-2, but the new file does not compile" in self.log_text())
        self.assertNotIn("re-execs", self.log_text())
        self.assertIsNone(w.poll())
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=15)
        self.assertIn("CPU_GUARD_TICKET=t-2", out, err)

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
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:bin/cpu-guard" % OLD_COMMIT], capture_output=True, text=True)
        if old.returncode != 0:
            self.skipTest("no git history here: %s" % old.stderr.strip())
        with open(self.copy, "w") as f:
            f.write(old.stdout)
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.first_job()
        r = self.cli("enter", "--lane", "K", "--cores", "1", "--holder", str(self.holder().pid))
        self.assertIn("CPU Savior: you're in — t-2, lane K, 1 core, waited", r.stderr)
        with open(os.path.join(self.home, "state.json")) as f:
            st = json.load(f)
        self.assertIn("cpu_idle", st)
        self.assertEqual(st["running"][1]["asked"], 1)
        r = subprocess.run([PY, self.copy, "status", "--json"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x["ticket"] for x in json.loads(r.stdout)["running"]], ["t-1", "t-2"])
        r = subprocess.run([PY, self.copy, "leave", "--ticket", "t-2"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.home, "state.json")) as f:
            st = json.load(f)
        self.assertEqual(([x["ticket"] for x in st["running"]], st["last_admit_ts"] > 0, "cpu_idle" in st), (["t-1"], True, True))
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        self.assertEqual(self.status()["running"], [])
        self.assertNotIn("corrupt", self.log_text())


if __name__ == "__main__":
    unittest.main()
