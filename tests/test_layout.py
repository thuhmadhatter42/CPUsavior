import json
import os
import shlex
import shutil
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase, ROOT, PY, VERSION

OLD_SINGLE_FILE_COMMIT = "1b291ef"


def py_files(top):
    found = []
    for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        found.extend(os.path.relpath(os.path.join(root, f), top) for f in files if f.endswith(".py"))
    return sorted(found)


def pycaches(top):
    return [root for root, dirs, files in os.walk(top) if os.path.basename(root) == "__pycache__"]


class Layout(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.kit = os.path.join(self.work, "kit")
        for d in ("bin", "lib", "hooks"):
            os.makedirs(os.path.join(self.kit, d))
        for f in ("install.sh", "uninstall.sh", "VERSION"):
            shutil.copy(os.path.join(ROOT, f), self.kit)
        shutil.copy(os.path.join(ROOT, "bin", "cpu-guard"), os.path.join(self.kit, "bin"))
        shutil.copy(os.path.join(ROOT, "lib", "houselog.py"), os.path.join(self.kit, "lib"))
        shutil.copytree(os.path.join(ROOT, "lib", "cpuguard"), os.path.join(self.kit, "lib", "cpuguard"), ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("cpu-guard-door", "cpu-guard-door.py"):
            shutil.copy(os.path.join(ROOT, "hooks", f), os.path.join(self.kit, "hooks"))
        self.claude = os.path.join(self.work, "claude")
        os.makedirs(self.claude)
        with open(os.path.join(self.claude, "settings.json"), "w") as f:
            f.write("{}\n")
        self.trash = os.path.join(self.work, "trash")
        os.makedirs(self.trash)
        fake = os.path.join(self.work, "fake-trash")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\nfor p in "$@"; do mv "$p" %s/"$(basename "$p")".$$; done\n' % shlex.quote(self.trash))
        os.chmod(fake, 0o755)
        self.install_env = dict(self.env, CPU_GUARD_CLAUDE_DIR=self.claude, CPU_GUARD_TRASH=fake, HOME=self.work)
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        self.scripts = os.path.join(self.claude, "scripts")
        self.entry = os.path.join(self.scripts, "cpu-guard")
        self.lib = os.path.join(self.scripts, "cpu-guard-lib")

    def install(self):
        r = subprocess.run(["sh", os.path.join(self.kit, "install.sh")], capture_output=True, text=True, env=self.install_env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def touch_module(self, name="say.py", text="\n"):
        with open(os.path.join(self.kit, "lib", "cpuguard", name), "a") as f:
            f.write(text)

    def pointer(self):
        with open(os.path.join(self.lib, "current")) as f:
            return f.read().strip()

    def releases(self):
        return sorted(n for n in os.listdir(self.lib) if n.startswith("cpuguard-"))

    def first_job(self, entry):
        r = subprocess.run([PY, entry, "enter", "--lane", "L", "--holder", str(self.holder().pid)], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)

    def waiter(self, entry):
        w = self.spawn([PY, entry, "enter", "--lane", "L", "--holder", str(self.holder().pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.wait_until(lambda: [q["ticket"] for q in self.status_of(entry)["queue"]] == ["t-2"])
        return w

    def status_of(self, entry):
        r = subprocess.run([PY, entry, "status", "--json"], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def leave(self, entry, ticket):
        return subprocess.run([PY, entry, "leave", "--ticket", ticket], capture_output=True, text=True, env=self.env, timeout=60)

    def finish(self, w, entry):
        self.leave(entry, "t-1")
        out, err = w.communicate(timeout=20)
        self.assertIn("CPU_GUARD_TICKET=t-2", out, err)
        return err

    def test_install_puts_the_package_in_a_release_and_points_current_at_it(self):
        r = self.install()
        release = self.pointer()
        self.assertRegex(release, r"^cpuguard-%s-[0-9a-f]{7}$" % VERSION.replace(".", r"\."))
        self.assertEqual(py_files(os.path.join(self.lib, release)), py_files(os.path.join(ROOT, "lib", "cpuguard")))
        self.assertIn("installed release %s" % release, r.stdout)
        self.assertEqual(self.status_of(self.entry)["version"], VERSION)
        self.assertEqual(pycaches(self.claude), [])
        self.assertTrue(os.path.isfile(os.path.join(self.lib, "houselog.py")))

    def test_installing_the_same_code_again_makes_no_second_release(self):
        self.install()
        again = self.install()
        self.assertEqual(len(self.releases()), 1)
        self.assertIn("already installed", again.stdout)

    def test_the_previous_release_stays_and_older_ones_go_to_the_trash(self):
        self.install()
        first = self.pointer()
        self.touch_module()
        self.install()
        second = self.pointer()
        self.touch_module(text="\n\n")
        r = self.install()
        third = self.pointer()
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual(self.releases(), sorted([second, third]))
        self.assertEqual([n.rsplit(".", 1)[0] for n in os.listdir(self.trash)], [first])
        self.assertIn("trashed old release", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.lib, third, "__init__.py")))

    def test_the_entry_is_replaced_last_so_a_new_entry_always_finds_its_package(self):
        self.install()
        before = os.stat(self.entry).st_mtime_ns
        self.touch_module()
        self.install()
        release = self.pointer()
        self.assertTrue(os.path.isfile(os.path.join(self.lib, release, "__init__.py")))
        self.assertGreaterEqual(os.stat(self.entry).st_mtime_ns, os.stat(os.path.join(self.lib, release, "__init__.py")).st_mtime_ns - 10 ** 9)
        self.assertNotEqual(before, os.stat(self.entry).st_mtime_ns)

    def test_a_waiter_moves_onto_a_newly_installed_release_with_its_ticket(self):
        self.install()
        self.first_job(self.entry)
        w = self.waiter(self.entry)
        first = self.pointer()
        self.touch_module()
        self.install()
        self.assertNotEqual(first, self.pointer())
        self.wait_until(lambda: "resumed t-2 lane=L waiter=%d on the new code" % w.pid in self.log_text())
        self.assertIsNone(w.poll())
        self.assertEqual([q["ticket"] for q in self.status_of(self.entry)["queue"]], ["t-2"])
        err = self.finish(w, self.entry)
        self.assertIn("you're in — t-2", err)
        self.assertEqual(pycaches(self.claude), [])

    def test_a_change_to_one_module_alone_counts_as_new_code(self):
        entry = os.path.join(self.kit, "bin", "cpu-guard")
        self.first_job(entry)
        w = self.waiter(entry)
        entry_before = os.stat(entry).st_mtime_ns
        self.touch_module("main.py")
        self.assertEqual(os.stat(entry).st_mtime_ns, entry_before)
        self.wait_until(lambda: "resumed t-2 lane=L waiter=%d on the new code" % w.pid in self.log_text())
        self.finish(w, entry)

    def test_a_module_that_does_not_compile_is_never_run(self):
        entry = os.path.join(self.kit, "bin", "cpu-guard")
        self.first_job(entry)
        w = self.waiter(entry)
        self.touch_module("say.py", "\ndef (:\n")
        self.wait_until(lambda: "cannot resume a ticket" in self.log_text())
        self.assertNotIn("re-execs", self.log_text())
        self.assertIsNone(w.poll())
        shutil.copy(os.path.join(ROOT, "lib", "cpuguard", "say.py"), os.path.join(self.kit, "lib", "cpuguard", "say.py"))
        self.finish(w, entry)

    def old_entry(self):
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:bin/cpu-guard" % OLD_SINGLE_FILE_COMMIT], capture_output=True, text=True, timeout=60)
        if old.returncode != 0:
            self.skipTest("no git history here: %s" % old.stderr.strip())
        os.makedirs(self.lib)
        shutil.copy(os.path.join(ROOT, "lib", "houselog.py"), self.lib)
        with open(self.entry, "w") as f:
            f.write(old.stdout)
        os.chmod(self.entry, 0o755)

    def test_a_waiter_on_the_old_single_file_code_moves_onto_the_new_install(self):
        self.old_entry()
        self.first_job(self.entry)
        w = self.waiter(self.entry)
        self.install()
        self.wait_until(lambda: "resumed t-2 lane=L waiter=%d on the new code" % w.pid in self.log_text())
        self.assertIn("code changed: waiter t-2 pid %d re-execs the new code, same ticket" % w.pid, self.log_text())
        err = self.finish(w, self.entry)
        self.assertIn("you're in — t-2", err)

    def test_a_waiter_on_the_old_code_never_moves_into_an_entry_without_its_package(self):
        self.old_entry()
        self.first_job(self.entry)
        w = self.waiter(self.entry)
        time.sleep(0.3)
        shutil.copy(os.path.join(self.kit, "bin", "cpu-guard"), self.entry + ".new")
        os.replace(self.entry + ".new", self.entry)
        self.wait_until(lambda: "cannot resume a ticket" in self.log_text())
        self.assertNotIn("re-execs", self.log_text())
        self.assertIsNone(w.poll())
        self.assertEqual([q["ticket"] for q in self.status_of_old_state()], ["t-2"])
        self.install()
        self.wait_until(lambda: "resumed t-2 lane=L waiter=%d on the new code" % w.pid in self.log_text())
        self.finish(w, self.entry)

    def status_of_old_state(self):
        with open(os.path.join(self.home, "state.json")) as f:
            return json.load(f)["queue"]

    def pointer_of(self, name):
        with open(os.path.join(self.lib, name)) as f:
            return f.read().strip()

    def two_releases(self):
        self.install()
        first = self.pointer()
        self.touch_module()
        self.install()
        return first, self.pointer()

    def run_version(self, entry):
        return subprocess.run([PY, entry, "--version"], capture_output=True, text=True, env=self.env, timeout=60)

    def test_install_records_the_previous_release_and_a_file_list(self):
        first, second = self.two_releases()
        self.assertEqual(self.pointer_of("previous"), first)
        self.assertEqual(self.pointer(), second)
        with open(os.path.join(self.lib, second, "release.txt")) as f:
            self.assertEqual(sorted(f.read().split()), py_files(os.path.join(ROOT, "lib", "cpuguard")))
        self.install()
        self.assertEqual(self.pointer_of("previous"), first)

    def test_an_entry_that_arrived_before_its_release_runs_the_previous_one(self):
        first, second = self.two_releases()
        peer = os.path.join(self.work, "peer-scripts")
        os.makedirs(os.path.join(peer, "cpu-guard-lib"))
        shutil.copy(self.entry, peer)
        for name in ("current", "previous"):
            shutil.copy(os.path.join(self.lib, name), os.path.join(peer, "cpu-guard-lib", name))
        shutil.copytree(os.path.join(self.lib, first), os.path.join(peer, "cpu-guard-lib", first))
        r = self.run_version(os.path.join(peer, "cpu-guard"))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, VERSION), r.stderr)

    def test_a_release_still_arriving_is_not_run_half_there(self):
        first, second = self.two_releases()
        peer = os.path.join(self.work, "peer-scripts")
        os.makedirs(os.path.join(peer, "cpu-guard-lib"))
        shutil.copy(self.entry, peer)
        for name in ("current", "previous"):
            shutil.copy(os.path.join(self.lib, name), os.path.join(peer, "cpu-guard-lib", name))
        shutil.copytree(os.path.join(self.lib, first), os.path.join(peer, "cpu-guard-lib", first))
        shutil.copytree(os.path.join(self.lib, second), os.path.join(peer, "cpu-guard-lib", second))
        os.remove(os.path.join(peer, "cpu-guard-lib", second, "main.py"))
        entry = os.path.join(peer, "cpu-guard")
        self.assertEqual(self.run_version(entry).returncode, 0)
        loaded = subprocess.run([PY, entry, "status", "--json"], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        shutil.copy(os.path.join(self.lib, second, "main.py"), os.path.join(peer, "cpu-guard-lib", second, "main.py"))
        self.assertEqual(self.run_version(entry).returncode, 0)

    def test_with_no_previous_pointer_the_newest_complete_release_runs(self):
        first, second = self.two_releases()
        os.remove(os.path.join(self.lib, "previous"))
        with open(os.path.join(self.lib, "current"), "w") as f:
            f.write("cpuguard-9.9.9-0000000\n")
        r = self.run_version(self.entry)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, VERSION), r.stderr)

    def peer_with(self, releases):
        peer = os.path.join(self.work, "peer-scripts")
        os.makedirs(os.path.join(peer, "cpu-guard-lib"))
        shutil.copy(self.entry, peer)
        for name in releases:
            shutil.copytree(os.path.join(self.lib, name), os.path.join(peer, "cpu-guard-lib", name))
        return peer

    def point(self, peer, current, previous):
        for name, value in (("current", current), ("previous", previous)):
            with open(os.path.join(peer, "cpu-guard-lib", name), "w") as f:
                f.write(value + "\n")

    def release_picked(self, peer):
        entry = helpers.load_module(os.path.join(peer, "cpu-guard"), "entry_under_test_%d" % time.time_ns())
        return entry.locate()[1]

    def test_with_no_complete_release_the_entry_logs_and_exits_without_importing(self):
        first, second = self.two_releases()
        peer = self.peer_with([second])
        os.remove(os.path.join(peer, "cpu-guard-lib", second, "main.py"))
        self.point(peer, second, second)
        r = self.run_version(os.path.join(peer, "cpu-guard"))
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertIn("no complete release", self.log_text())
        self.assertIn(second, self.log_text())

    def test_with_current_missing_an_incomplete_previous_newer_than_the_complete_release_loses_to_it(self):
        first, second = self.two_releases()
        peer = self.peer_with([first, second])
        base = os.stat(os.path.join(peer, "cpu-guard-lib", first)).st_mtime_ns
        os.utime(os.path.join(peer, "cpu-guard-lib", first), ns=(base, base))
        os.utime(os.path.join(peer, "cpu-guard-lib", second), ns=(base + 10 ** 9, base + 10 ** 9))
        os.remove(os.path.join(peer, "cpu-guard-lib", second, "main.py"))
        self.point(peer, "cpuguard-9.9.9-0000000", second)
        self.assertEqual(self.release_picked(peer), first)
        r = self.run_version(os.path.join(peer, "cpu-guard"))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, VERSION), r.stderr)

    def test_with_current_missing_a_previous_older_than_another_complete_release_loses_to_it(self):
        first, second = self.two_releases()
        peer = self.peer_with([first, second])
        base = os.stat(os.path.join(peer, "cpu-guard-lib", first)).st_mtime_ns
        os.utime(os.path.join(peer, "cpu-guard-lib", first), ns=(base, base))
        os.utime(os.path.join(peer, "cpu-guard-lib", second), ns=(base + 10 ** 9, base + 10 ** 9))
        self.point(peer, "cpuguard-9.9.9-0000000", first)
        self.assertEqual(self.release_picked(peer), second)

    def test_with_no_release_at_all_it_says_so_in_one_line(self):
        self.install()
        shutil.rmtree(os.path.join(self.lib, self.pointer()))
        r = self.run_version(self.entry)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(self.log_text().strip().splitlines()), 1, self.log_text())
        self.assertIn("no complete release", self.log_text())

    def test_a_syntax_error_in_an_installed_module_is_one_line_not_a_traceback(self):
        self.install()
        with open(os.path.join(self.lib, self.pointer(), "say.py"), "a") as f:
            f.write("\ndef (:\n")
        r = self.run_version(self.entry)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertTrue(r.stderr.startswith("cpu-guard: syntax error in "), r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_an_entry_with_no_package_says_so_and_exits_1(self):
        os.makedirs(self.scripts)
        shutil.copy(os.path.join(self.kit, "bin", "cpu-guard"), self.entry)
        r = subprocess.run([PY, self.entry, "--version"], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("cpu-guard: the cpuguard package is not at", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_the_folder_and_the_pointer_travel_through_the_sync_rsync_flags(self):
        self.install()
        peer = os.path.join(self.work, "peer-scripts")
        os.makedirs(peer)
        flags = ["-ric", "--backup", "--backup-dir=" + os.path.join(self.work, "sync-replaced")]
        r = subprocess.run(["rsync"] + flags + [self.scripts + "/", peer + "/"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("skipping non-regular file", r.stderr + r.stdout)
        copy_entry = os.path.join(peer, "cpu-guard")
        for interpreter in {PY, "/usr/bin/python3"}:
            r = subprocess.run([interpreter, copy_entry, "--version"], capture_output=True, text=True, env=self.env, timeout=60)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, VERSION), r.stderr)
        with open(os.path.join(peer, "cpu-guard-lib", "current")) as f:
            self.assertEqual(f.read().strip(), self.pointer())
        self.assertEqual(py_files(os.path.join(peer, "cpu-guard-lib", self.pointer())), py_files(os.path.join(ROOT, "lib", "cpuguard")))

    def test_the_hook_in_the_installed_layout_finds_the_installed_package(self):
        self.install()
        data = {"tool_name": "Bash", "session_id": "abcdef12", "cwd": self.work, "tool_input": {"command": "make -j8"}}
        r = subprocess.run(["/bin/sh", os.path.join(self.claude, "hooks", "cpu-guard-door")], input=json.dumps(data), capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.log_text("door-errors.log"), "")
        self.assertEqual(pycaches(self.claude), [])

    def test_no_bytecode_is_written_into_the_repo_by_a_run(self):
        before = set(pycaches(ROOT)) - set(pycaches(os.path.join(ROOT, "tests")))
        r = self.cli("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(set(pycaches(os.path.join(ROOT, "lib"))) | set(pycaches(os.path.join(ROOT, "bin"))), set())
        self.assertEqual(before, set(pycaches(ROOT)) - set(pycaches(os.path.join(ROOT, "tests"))))


if __name__ == "__main__":
    unittest.main()
