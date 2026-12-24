import fcntl
import os
import re
import shlex
import signal
import struct
import subprocess
import termios
import threading
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase, CLI, PY, ROOT, SPACELESS_ROOT
from test_hook import DoorCase
from test_keeper import KeeperCase, alive

cg = helpers.load_cli_module()


def fifo_bytes(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        return struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, struct.pack("i", 0)))[0]
    finally:
        os.close(fd)


class SlotsInTheFifo(KeeperCase):
    def test_a_grant_of_four_fills_the_fifo_with_three_and_death_removes_it(self):
        h = self.holder()
        ticket = self.enter(h, 4)
        fifo = self.keeper_of(ticket)["fifo"]
        self.assertEqual(fifo_bytes(fifo), 3)
        row = self.status()["running"][0]
        self.assertEqual((row["keeper"], row["jobserver"]), ("event", True))
        self.assertEqual(self.status()["slot_leaks"], 0)
        self.kill(h.pid)
        self.wait_until(lambda: not os.path.exists(fifo), timeout=1.0, step=0.01)
        self.assertEqual(self.slot_files(), [])
        self.assertEqual(self.status()["running"], [])

    def test_a_one_core_grant_has_an_empty_fifo(self):
        h = self.holder()
        ticket = self.enter(h, 1)
        self.assertEqual(fifo_bytes(self.keeper_of(ticket)["fifo"]), 0)


class NestedRun(KeeperCase):
    home_root = SPACELESS_ROOT

    def outer(self, body, cores=4):
        hold = os.path.join(self.work, "hold")
        open(hold, "w").close()
        self.env["JS_PY"] = PY
        self.env["JS_CLI"] = CLI
        self.env["JS_WORK"] = self.work
        script = self.write("outer.sh", body, 0o755)
        p = self.popen_cli("run", "--lane", "K", "--cores", str(cores), "--", "sh", script)
        self.wait_until(lambda: self.running() and self.running()[0].get("keeper"))
        return p, hold, self.keeper_of(self.running()[0]["ticket"])["fifo"]

    def test_three_nested_runs_share_one_grant_and_give_every_slot_back(self):
        body = ('log="$JS_WORK/log"\n'
                'for i in 1 2 3; do "$JS_PY" "$JS_CLI" run --cores 2 -- sh -c \'echo s >> "$0"; sleep 0.4; echo e >> "$0"\' "$log" & done\n'
                'wait\ntouch "$JS_WORK/done"\nwhile [ -e "$JS_WORK/hold" ]; do sleep 0.05; done\n')
        p, hold, fifo = self.outer(body)
        self.wait_until(lambda: os.path.exists(os.path.join(self.work, "done")), timeout=30)
        self.assertEqual(fifo_bytes(fifo), 3)
        with open(os.path.join(self.work, "log")) as f:
            marks = f.read().split()
        self.assertEqual(sorted(marks), ["e"] * 3 + ["s"] * 3)
        self.assertEqual(marks, ["s", "e"] * 3, "two clients holding 2 slots each would be 4 of 3")
        os.remove(hold)
        self.assertEqual(p.wait(timeout=10), 0)
        self.assertNotIn("slot leak", self.log_text())
        self.assertEqual(self.status()["slot_leaks"], 0)

    def test_a_respawned_keeper_reuses_the_fifo_untouched_while_run_and_make_style_clients_hold_slots(self):
        body = ('"$JS_PY" "$JS_CLI" run --cores 2 -- sh -c \'touch "$0"; sleep 30\' "$JS_WORK/inside" &\n'
                'fifo=$(cat "$JS_WORK/fifo")\n'
                '( exec 3<>"$fifo"; dd bs=1 count=1 <&3 >/dev/null 2>&1; touch "$JS_WORK/took"; while [ -e "$JS_WORK/hold" ]; do sleep 0.05; done; printf + >&3 ) &\n'
                'while [ -e "$JS_WORK/hold" ]; do sleep 0.05; done\nkill %1 2>/dev/null; wait\n')
        hold = os.path.join(self.work, "hold")
        open(hold, "w").close()
        self.env.update({"JS_PY": PY, "JS_CLI": CLI, "JS_WORK": self.work})
        script = self.write("outer.sh", body, 0o755)
        p = self.popen_cli("run", "--lane", "K", "--cores", "5", "--", "sh", "-c", 'echo "${MAKEFLAGS##*fifo:}" > "$JS_WORK/fifo"; exec sh "$0"', script)
        self.wait_until(lambda: self.running() and self.running()[0].get("keeper"))
        ticket = self.running()[0]["ticket"]
        fifo = self.keeper_of(ticket)["fifo"]
        self.wait_until(lambda: os.path.exists(os.path.join(self.work, "inside")) and os.path.exists(os.path.join(self.work, "took")))
        self.assertEqual(fifo_bytes(fifo), 1, "grant 5 is 4 tokens: the run borrower holds 2, the make-style client 1")
        before = fifo_bytes(fifo)
        old = self.keeper_of(ticket)["pid"]
        self.kill(old)
        self.wait_until(lambda: not alive(old))
        self.status()
        self.wait_until(lambda: (self.running() and self.running()[0].get("keeper") or {}).get("pid") not in (None, old))
        self.keepers.add(self.running()[0]["keeper"]["pid"])
        self.assertEqual(self.running()[0]["keeper"]["fifo"], fifo)
        self.assertEqual(fifo_bytes(fifo), before, "a respawn must not refill: available plus held would pass the grant")
        self.assertNotIn("gone while the job lives", self.log_text())
        os.remove(hold)
        self.assertEqual(p.wait(timeout=15), 0)
        self.assertNotIn("slot leak", self.log_text())
        self.assertEqual(self.slot_files(), [])

    def test_nested_runs_without_cores_take_no_slot_and_do_not_serialize(self):
        body = ('for i in 1 2 3; do "$JS_PY" "$JS_CLI" run -- sh -c \'echo s >> "$0"; sleep 0.6; echo e >> "$0"\' "$JS_WORK/log" & done\n'
                'wait\ntouch "$JS_WORK/done"\nwhile [ -e "$JS_WORK/hold" ]; do sleep 0.05; done\n')
        p, hold, fifo = self.outer(body)
        self.wait_until(lambda: os.path.exists(os.path.join(self.work, "done")), timeout=30)
        with open(os.path.join(self.work, "log")) as f:
            marks = f.read().split()
        self.assertEqual(marks[:3], ["s", "s", "s"], "three bare nested runs overlap")
        self.assertEqual(fifo_bytes(fifo), 3)
        os.remove(hold)
        self.assertEqual(p.wait(timeout=10), 0)

    def test_a_killed_nested_run_is_caught_by_the_audit(self):
        body = ('"$JS_PY" "$JS_CLI" run --cores 1 -- sleep 30 &\necho $! > "$JS_WORK/nested"\n'
                'while [ -e "$JS_WORK/hold" ]; do sleep 0.05; done\n')
        p, hold, fifo = self.outer(body)
        self.wait_until(lambda: os.path.exists(os.path.join(self.work, "nested")) and fifo_bytes(fifo) == 2)
        with open(os.path.join(self.work, "nested")) as f:
            nested = int(f.read())
        kids = subprocess.run(["pgrep", "-P", str(nested)], capture_output=True, text=True).stdout.split()
        os.kill(nested, signal.SIGKILL)
        for k in kids:
            os.kill(int(k), signal.SIGKILL)
        self.assertEqual(fifo_bytes(fifo), 2)
        os.remove(hold)
        self.assertEqual(p.wait(timeout=10), 0)
        self.wait_until(lambda: "slot leak: t-1 got 2 of 3 back" in self.log_text())
        self.assertEqual(self.status()["slot_leaks"], 1)

    def test_a_missing_fifo_runs_the_command_on_one_core(self):
        env = {"CPU_GUARD_HELD": "1", "CPU_GUARD_JOBS": "4", "CPU_GUARD_JOBSERVER": "fifo:%s/slots/none.fifo" % self.home}
        r = self.cli("run", "--cores", "3", "--", "sh", "-c", 'echo "$JOBS"', env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "1"), r.stderr)
        self.assertIn("unusable, running on one core", self.log_text("cpu-guard.log") + self.log_text("door-errors.log") + self.error_text())

    def error_text(self):
        text = ""
        for root, _, files in os.walk(os.path.join(self.home, "logs")):
            for f in files:
                with open(os.path.join(root, f)) as fh:
                    text += fh.read()
        return text


class GatherLock(unittest.TestCase):
    def setUp(self):
        self.home = helpers.tempfile.mkdtemp(prefix="home-", dir=helpers.TMPROOT)
        self.old = os.environ.get("CPU_GUARD_HOME")
        os.environ["CPU_GUARD_HOME"] = self.home
        cg.slotfiles.ensure()

    def tearDown(self):
        if self.old is None:
            del os.environ["CPU_GUARD_HOME"]
        else:
            os.environ["CPU_GUARD_HOME"] = self.old
        helpers.shutil.rmtree(self.home, ignore_errors=True)

    def test_two_half_filled_gatherers_never_deadlock(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        real = os.read
        holders = []
        peak = []
        lock = threading.Lock()

        def slow(f, n):
            data = real(f, n)
            time.sleep(0.05)
            return data

        def client():
            with cg.jobserver.borrow(fifo, 2):
                with lock:
                    holders.append(1)
                    peak.append(len(holders))
                time.sleep(0.1)
                with lock:
                    holders.pop()

        threads = [threading.Thread(target=client, daemon=True) for _ in range(3)]
        with mock.patch.object(cg.jobserver.os, "read", slow):
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=8)
        stuck = [t for t in threads if t.is_alive()]
        os.write(fd, b"+++")
        self.assertEqual(stuck, [], "gatherers deadlocked")
        self.assertEqual(max(peak), 1)
        self.assertEqual(fifo_bytes(fifo), 3 + 3)
        os.close(fd)


class FifoLifecycle(GatherLock):
    def test_a_fifo_that_exists_is_reused_with_no_drain_and_no_refill(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        os.read(fd, 2)
        fd2, again = cg.jobserver.create("t-1", 4)
        self.assertEqual((again, fifo_bytes(fifo)), (fifo, 1))
        os.close(fd)
        os.close(fd2)

    def test_a_gone_fifo_is_made_afresh_with_cores_minus_one_and_a_holder_still_writes_back(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        with cg.jobserver.borrow(fifo, 2):
            os.unlink(fifo)
            fd2, fresh = cg.jobserver.create("t-1", 4)
            self.assertEqual(fifo_bytes(fresh), 3)
            os.close(fd2)
        os.close(fd)

    def test_a_borrower_that_crashes_inside_still_returns_its_slots(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        with self.assertRaises(RuntimeError):
            with cg.jobserver.borrow(fifo, 3):
                self.assertEqual(fifo_bytes(fifo), 0)
                raise RuntimeError("holder crashed")
        self.assertEqual(fifo_bytes(fifo), 3)
        os.close(fd)

    def test_no_ledger_file_exists_and_the_per_ticket_files_all_go(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        with cg.jobserver.borrow(fifo, 2):
            pass
        self.assertEqual(sorted(os.listdir(cg.slotfiles.directory())), ["t-1.fifo", "t-1.gather"])
        cg.slotfiles.remove("t-1")
        self.assertEqual(os.listdir(cg.slotfiles.directory()), [])
        os.close(fd)


class FillIsAtomic(GatherLock):
    def test_a_keeper_killed_mid_fill_leaves_no_fifo_at_the_final_path_and_respawn_cleans_the_make(self):
        code = ("import os, signal, sys\nsys.path.insert(0, %r)\nfrom cpuguard import jobserver\n"
                "jobserver.os.write = lambda fd, data: os.kill(os.getpid(), signal.SIGKILL)\n"
                "jobserver.create('t-1', 4)\n") % os.path.join(helpers.ROOT, "lib")
        r = subprocess.run([PY, "-B", "-c", code], env=dict(os.environ, CPU_GUARD_HOME=self.home))
        self.assertEqual(r.returncode, -signal.SIGKILL)
        self.assertEqual(sorted(os.listdir(cg.slotfiles.directory())), ["t-1.make"])
        fd, fifo = cg.jobserver.create("t-1", 4)
        self.assertEqual(fifo_bytes(fifo), 3)
        self.assertEqual(sorted(os.listdir(cg.slotfiles.directory())), ["t-1.fifo"])
        os.close(fd)

    def test_the_warning_only_follows_a_fifo_that_was_lost(self):
        def log_lines():
            try:
                with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
                    return f.read().splitlines()
            except FileNotFoundError:
                return []

        fd, _ = cg.jobserver.create("t-1", 4)
        os.close(fd)
        self.assertFalse([l for l in log_lines() if "mid-fill" in l or "gone while" in l])
        cg.slotfiles.remove("t-1")
        open(cg.slotfiles.path("t-1", "make"), "w").close()
        fd, _ = cg.jobserver.create("t-1", 4)
        os.close(fd)
        self.assertEqual(len([l for l in log_lines() if "earlier keeper died mid-fill" in l and "INFO" in l]), 1)
        self.assertFalse([l for l in log_lines() if "gone while" in l])
        cg.slotfiles.remove("t-1")
        fd, _ = cg.jobserver.create("t-1", 4, lost=True)
        os.close(fd)
        gone = [l for l in log_lines() if "t-1 is gone while the job lives" in l]
        self.assertEqual(len(gone), 1)
        self.assertIn("WARNING", gone[0])
        self.assertIn("exceed the grant", gone[0])

    def test_a_write_back_that_fails_is_logged_and_does_not_raise(self):
        fd, fifo = cg.jobserver.create("t-1", 4)
        real = os.write

        def broken(f, data):
            if data == b"++":
                raise BrokenPipeError(32, "Broken pipe")
            return real(f, data)

        with mock.patch.object(cg.jobserver.os, "write", broken):
            with cg.jobserver.borrow(fifo, 2):
                pass
        with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
            self.assertIn("write-back of 2 slots", f.read())
        os.close(fd)


class LostFifoOnRespawn(KeeperCase):
    def test_a_keeper_respawned_over_a_vanished_fifo_warns_and_makes_a_fresh_one(self):
        h = self.holder()
        ticket = self.enter(h, 4)
        k = self.keeper_of(ticket)
        old, fifo = k["pid"], k["fifo"]
        self.kill(old)
        self.wait_until(lambda: not alive(old))
        os.unlink(fifo)
        self.status()
        self.wait_until(lambda: (self.running() and self.running()[0].get("keeper") or {}).get("pid") not in (None, old))
        self.keepers.add(self.running()[0]["keeper"]["pid"])
        self.assertRegex(self.log_text(), r"WARNING.*t-1 is gone while the job lives")
        self.assertEqual(fifo_bytes(fifo), 3)
        self.assertNotIn("fifo_before", self.running()[0])


class SpawnFailureIsLogged(GatherLock):
    def log_text(self):
        with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
            return f.read()

    def test_a_keeper_that_cannot_start_is_logged(self):
        with mock.patch.object(cg.keeper.subprocess, "Popen", side_effect=OSError("no exec")):
            self.assertFalse(cg.keeper.spawn("t-1"))
        self.assertIn("keeper for t-1 did not spawn: OSError: no exec", self.log_text())

    def test_a_keeper_that_exits_before_forking_is_logged(self):
        child = mock.Mock()
        child.wait.return_value = 3
        with mock.patch.object(cg.keeper.subprocess, "Popen", return_value=child):
            self.assertFalse(cg.keeper.spawn("t-1"))
        self.assertIn("keeper for t-1 exited 3 before it forked", self.log_text())


class TheTableOfGrants(unittest.TestCase):
    def test_the_version_is_cached_by_real_path_and_a_missing_program_is_logged(self):
        d = helpers.tempfile.mkdtemp(prefix="ver-", dir=helpers.TMPROOT)
        home = helpers.tempfile.mkdtemp(prefix="home-", dir=helpers.TMPROOT)
        env = mock.patch.dict(os.environ, {"CPU_GUARD_HOME": home})
        env.start()
        self.addCleanup(env.stop)
        try:
            p = os.path.join(d, "ninja")
            with open(p, "w") as f:
                f.write("#!/bin/sh\necho 1.13.2\n")
            os.chmod(p, 0o755)
            os.symlink(p, os.path.join(d, "link"))
            self.assertEqual(cg.grants.version_of("ninja", "./ninja", d), (1, 13))
            with mock.patch.object(cg.grants.subprocess, "run", side_effect=AssertionError("probed twice")):
                self.assertEqual(cg.grants.version_of("ninja", "./link", d), (1, 13))
            self.assertIsNone(cg.grants.version_of("ninja", "./nope", d))
            self.assertIsNone(cg.grants.version_of("ninja", "./nope", d))
            with open(os.path.join(home, "logs", "cpu-guard.log")) as f:
                self.assertEqual(f.read().count("nope not found"), 1)
        finally:
            helpers.shutil.rmtree(d, ignore_errors=True)
            helpers.shutil.rmtree(home, ignore_errors=True)

    def test_what_each_tool_is_given(self):
        home = helpers.tempfile.mkdtemp(prefix="home-", dir=SPACELESS_ROOT)
        self.addCleanup(helpers.shutil.rmtree, home, True)
        env = mock.patch.dict(os.environ, {"CPU_GUARD_HOME": home})
        env.start()
        self.addCleanup(env.stop)
        g = cg.grants.grant_flags
        self.assertEqual(g("ninja", (1, 12), 4), ("-j", "4"))
        self.assertEqual(g("ninja", None, 4), ("-j", "4"))
        self.assertEqual(g("ninja", (1, 13), 4), ())
        self.assertEqual(g("ninja", (2, 0), 4), ())
        self.assertEqual(g("swift", None, 4), ("-j", "4"))
        self.assertEqual(g("xcodebuild", None, 4), ("-jobs", "4"))
        for tool in ("make", "gmake", "cargo", "cmake", "waf"):
            self.assertEqual(g(tool, None, 4), (), tool)
        self.assertEqual(g("go", None, 4), ("-p", "4"))

    def test_explicit_values_are_rewritten_and_missing_ones_injected(self):
        door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_fit")

        def rewrite(argv, jobs):
            return door.fit_argv(argv, dict(os.environ, CPU_GUARD_JOBS=str(jobs)), "/")

        self.assertEqual(rewrite(["swift", "build", "-j", "9", "-c", "release"], 3), ["swift", "build", "-j", "3", "-c", "release"])
        self.assertEqual(rewrite(["swift", "test"], 3), ["swift", "test", "-j", "3"])
        self.assertEqual(rewrite(["xcodebuild", "-jobs", "9", "x"], 3), ["xcodebuild", "-jobs", "3", "x"])
        self.assertEqual(rewrite(["xcodebuild", "x"], 3), ["xcodebuild", "-jobs", "3", "x"])
        self.assertEqual(rewrite(["make", "-j8", "all"], 3), ["make", "-j3", "all"])
        self.assertEqual(rewrite(["make", "all"], 3), ["make", "all"])
        self.assertEqual(rewrite(["make", "-j2", "a b", ""], 3), ["make", "-j2", "a b", ""])
        self.assertEqual(rewrite(["go", "build", "./..."], 3), ["go", "build", "-p", "3", "./..."])
        self.assertEqual(rewrite(["mytool", "-j", "8", "it's $HOME\n"], 3), ["mytool", "-j", "3", "it's $HOME\n"])
        self.assertEqual(rewrite(["env", "MAKEFLAGS=-k -j8", "make"], 3), ["env", "MAKEFLAGS=-k -j3", "make"])
        self.assertEqual(rewrite(["pytest", "-n", "auto"], 3), ["pytest", "-n", "3"])
        self.assertEqual(rewrite(["sh", "-c", "make -j2"], 3)[:2], ["sh", "-c"])
        self.assertEqual(rewrite(["env", "A=1"], 3), ["env", "A=1"])
        self.assertRaises(RecursionError, rewrite, ["sh", "-c", "$(" * 1000 + "make" + ")" * 1000], 3)


class TheFitStepNeverStopsTheJob(unittest.TestCase):
    argv = ["make", "-j9", "all"]

    def setUp(self):
        self.home = helpers.tempfile.mkdtemp(prefix="home-", dir=helpers.TMPROOT)
        self.addCleanup(helpers.shutil.rmtree, self.home, True)
        for patch in (mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home}), mock.patch.object(cg.rules, "_DOOR", [])):
            patch.start()
            self.addCleanup(patch.stop)

    def fit(self):
        return cg.cmd_run.fit_argv(self.argv, dict(os.environ, CPU_GUARD_JOBS="2"))

    def logged(self):
        with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
            return f.read().count("could not be capped")

    def door_file(self, text):
        path = os.path.join(self.home, "door.py")
        if text is not None:
            with open(path, "w") as f:
                f.write(text)
        patch = mock.patch.object(cg.rules, "door_path", lambda: path)
        patch.start()
        self.addCleanup(patch.stop)

    def runs_as_given(self, text, error):
        self.door_file(text)
        self.assertEqual(self.fit(), self.argv)
        self.assertEqual(self.logged(), 1)
        with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
            self.assertIn(error, f.read())

    def test_a_door_from_before_fit_argv(self):
        self.runs_as_given("X = 1\n", "AttributeError")

    def test_a_door_that_takes_other_arguments(self):
        self.runs_as_given("def fit_argv(argv):\n    return argv\n", "TypeError")

    def test_a_missing_door(self):
        self.runs_as_given(None, "GuardError")

    def test_a_door_that_does_not_compile(self):
        self.runs_as_given("def (:\n", "SyntaxError")

    def test_an_interrupt_is_not_swallowed(self):
        for stop in (KeyboardInterrupt(), cg.errors.Interrupted(15)):
            door = mock.Mock()
            door.fit_argv.side_effect = stop
            with mock.patch.object(cg.rules, "load_door", lambda: door):
                self.assertRaises(type(stop), self.fit)


FAKE_TOOL = '#!/bin/sh\nif [ "$1" = --version ]; then echo "${FAKE_NINJA_VERSION:-1.12.1}"; exit 0; fi\necho "args=[$*] J=[$CPU_GUARD_JOBS] CARGO=[$CARGO_BUILD_JOBS] CMAKE=[$CMAKE_BUILD_PARALLEL_LEVEL] FIFO=[${CPU_GUARD_JOBSERVER:+yes}]"\n'


class WhatEachToolGets(GuardCase):
    home_root = SPACELESS_ROOT

    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        self.bin = os.path.join(self.work, "bin")
        os.makedirs(self.bin)
        for tool in ("ninja", "swift", "xcodebuild", "cargo", "cmake", "gmake"):
            p = os.path.join(self.bin, tool)
            with open(p, "w") as f:
                f.write(FAKE_TOOL)
            os.chmod(p, 0o755)
        self.env["PATH"] = self.bin + os.pathsep + self.env["PATH"]

    def got(self, *argv, **env):
        r = self.cli("run", "--lane", "T", "--cores", "3", "--", *argv, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_ninja_before_1_13_is_given_j_and_from_1_13_joins_the_fifo(self):
        self.assertEqual(self.got("ninja", "all", FAKE_NINJA_VERSION="1.12.1"), "args=[-j 3 all] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")
        self.assertEqual(self.got("ninja", "all", FAKE_NINJA_VERSION="1.13.0"), "args=[all] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")
        self.assertEqual(self.got("ninja", "-j8", "all", FAKE_NINJA_VERSION="1.13.0"), "args=[-j3 all] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")

    def test_ninja_version_comes_from_the_program_launched_not_the_path(self):
        other = os.path.join(self.work, "other")
        os.makedirs(other)
        p = os.path.join(other, "ninja")
        with open(p, "w") as f:
            f.write(FAKE_TOOL.replace("${FAKE_NINJA_VERSION:-1.12.1}", "1.13.0"))
        os.chmod(p, 0o755)
        self.assertEqual(self.got(p, "all", FAKE_NINJA_VERSION="1.12.1"), "args=[all] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")

    def test_swift_and_xcodebuild_get_their_own_flag(self):
        self.assertIn("args=[build -j 3 -c release]", self.got("swift", "build", "-c", "release"))
        self.assertIn("args=[test -j 3]", self.got("swift", "test", "-j", "12"))
        self.assertIn("args=[-jobs 3 -scheme X]", self.got("xcodebuild", "-scheme", "X"))
        self.assertIn("args=[-jobs 3 -scheme X]", self.got("xcodebuild", "-jobs", "9", "-scheme", "X"))

    def test_cargo_and_cmake_get_their_environment_caps(self):
        self.assertEqual(self.got("cargo", "build"), "args=[build] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")
        self.assertEqual(self.got("cmake", "--build", "out"), "args=[--build out] J=[3] CARGO=[3] CMAKE=[3] FIFO=[yes]")

    def test_gmake_keeps_its_explicit_j_at_the_grant(self):
        self.assertIn("args=[-j3 all]", self.got("gmake", "-j64", "all"))

    def test_apples_make_caps_at_j_and_ignores_the_fifo(self):
        mk = self.write("Makefile", "all: a b c d e f\n\t@:\n" + "".join(
            "%s:\n\t@echo s >> %s; sleep 0.4; echo e >> %s\n" % (t, shlex.quote(os.path.join(self.work, "log")), shlex.quote(os.path.join(self.work, "log"))) for t in "abcdef"))
        for argv in (["make", "-f", mk, "-j8", "all"], ["make", "-f", mk, "all"]):
            open(os.path.join(self.work, "log"), "w").close()
            r = self.cli("run", "--lane", "T", "--cores", "3", "--", "/usr/bin/make", *argv[1:])
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.work, "log")) as f:
                marks = f.read().split()
            depth = peak = 0
            for m in marks:
                depth += 1 if m == "s" else -1
                peak = max(peak, depth)
            self.assertEqual(peak, 3, argv)


class SpacedHome(DoorCase):
    def setUp(self):
        DoorCase.setUp(self)
        self.env["CPU_GUARD_HOME"] = os.path.join(self.work, "home with space")

    def test_makeflags_never_carries_a_path_with_a_space_and_make_still_runs(self):
        mk = self.write("Makefile", "all:\n\t@echo \"$$MAKEFLAGS|$$CPU_GUARD_JOBSERVER\"\n")
        r = self.cli("run", "--lane", "T", "--cores", "3", "--", "/usr/bin/make", "-f", "Makefile", cwd=os.path.dirname(mk))
        self.assertEqual(r.returncode, 0, r.stderr)
        flags, server = r.stdout.strip().splitlines()[-1].split("|")
        self.assertNotIn("home with space", flags)
        self.assertIn("home with space", server)
        with open(os.path.join(self.env["CPU_GUARD_HOME"], "logs", "cpu-guard.log")) as f:
            self.assertIn("which MAKEFLAGS cannot carry", f.read())

    def test_a_new_ninja_gets_its_cap_as_a_flag_when_it_cannot_join(self):
        d = os.path.join(self.work, "bin")
        os.makedirs(d)
        p = self.write(os.path.join("bin", "ninja"), "#!/bin/sh\necho 1.13.0\n", 0o755)
        line, _ = self.gated("ninja all", path=os.path.dirname(p) + os.pathsep + self.env["PATH"])
        self.assertTrue(line.endswith('ninja -j "${CPU_GUARD_JOBS:-4}" all'), line)


class TheDoorEdits(DoorCase):
    home_root = SPACELESS_ROOT

    def fake_ninja(self, version):
        d = os.path.join(self.work, "bin")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "ninja")
        with open(p, "w") as f:
            f.write('#!/bin/sh\necho %s\n' % version)
        os.chmod(p, 0o755)
        return d + os.pathsep + self.env["PATH"]

    def test_a_relative_program_is_probed_from_the_commands_cwd(self):
        for name, version in (("a", "1.12.1"), ("b", "1.13.0")):
            d = os.path.join(self.work, name)
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "ninja")
            with open(p, "w") as f:
                f.write("#!/bin/sh\necho %s\n" % version)
            os.chmod(p, 0o755)
            subprocess.run([p], capture_output=True, check=True, timeout=60)
        line, _ = self.gated("cd a && ./ninja all")
        self.assertTrue(line.endswith('./ninja -j "${CPU_GUARD_JOBS:-4}" all'), line)
        line, _ = self.gated("cd b && ./ninja all")
        self.assertTrue(line.endswith('./ninja $([ -n "$CPU_GUARD_JOBSERVER" ] || echo -j"${CPU_GUARD_JOBS:-4}") all'), line)
        line, _ = self.gated("./ninja all", cwd=os.path.join(self.work, "b"))
        self.assertTrue(line.endswith('./ninja $([ -n "$CPU_GUARD_JOBSERVER" ] || echo -j"${CPU_GUARD_JOBS:-4}") all'), line)

    def test_the_door_reads_the_same_table(self):
        line, _ = self.gated("ninja all", path=self.fake_ninja("1.12.1"))
        self.assertTrue(line.endswith('ninja -j "${CPU_GUARD_JOBS:-4}" all'), line)
        line, _ = self.gated("ninja all", path=self.fake_ninja("1.13.0"))
        self.assertTrue(line.endswith('ninja $([ -n "$CPU_GUARD_JOBSERVER" ] || echo -j"${CPU_GUARD_JOBS:-4}") all'), line)
        line, _ = self.gated("ninja -j8 all", path=self.fake_ninja("1.13.0"))
        self.assertTrue(line.endswith('ninja -j"$((${CPU_GUARD_JOBS:-4}<8?${CPU_GUARD_JOBS:-4}:8))" all'), line)
        line, _ = self.gated("swift test")
        self.assertTrue(line.endswith('swift test -j "${CPU_GUARD_JOBS:-4}"'), line)
        line, _ = self.gated("xcodebuild -scheme X")
        self.assertTrue(line.endswith('xcodebuild -jobs "${CPU_GUARD_JOBS:-4}" -scheme X'), line)


if __name__ == "__main__":
    unittest.main()
