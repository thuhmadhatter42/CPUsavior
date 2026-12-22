import fcntl
import json
import os
import shlex
import signal
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase, ROOT
from test_backfill import FAKE_SYSCTL, queue_entry

cg = helpers.load_cli_module()
from cpuguard.cmd import argtypes
door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_for_lane_a_fixes")

NON_FINITE = ("nan", "inf", "-inf", "NaN", "Infinity")


def default_signals():
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class NonFinite(GuardCase):
    def files_intact(self):
        for name in ("state.json", "config.json"):
            path = os.path.join(self.home, name)
            if os.path.exists(path):
                with open(path) as f:
                    json.loads(f.read(), parse_constant=lambda c: self.fail("%s holds %s" % (name, c)))
        self.assertEqual([n for n in os.listdir(self.home) if ".corrupt-" in n or ".tmp." in n], [])

    def test_no_ram_option_takes_nan_or_inf(self):
        h = self.holder()
        keep = self.cli("enter", "--lane", "K", "--holder", str(h.pid), "--cores", "1")
        self.assertIn("CPU_GUARD_TICKET=t-1", keep.stdout, keep.stderr)
        for bad in NON_FINITE:
            for argv in (["enter", "--lane", "A", "--holder", str(h.pid), "--mem", bad], ["pool", "set-mem-reserve", bad],
                         ["lane", "set", "A", "--mem", bad]):
                self.assertEqual(self.cli(*argv).returncode, 2, argv)
        self.files_intact()
        self.assertEqual([r["ticket"] for r in self.status()["running"]], ["t-1"])

    def test_the_writers_refuse_a_non_finite_number_and_leave_no_temp_file(self):
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            for bad in (float("nan"), float("inf")):
                target = os.path.join(self.home, "state.json")
                with self.assertRaises(ValueError):
                    cg.store.atomic_write(target, {"x": bad})
                self.assertFalse(os.path.exists(target))
                with self.assertRaises(ValueError):
                    cg.history.record({"lane": "A", "cores": 1, "since_ts": 1.0, "mem_peak": bad}, 5.0, "exited", "h")
            self.assertIn("refused to write state.json", self.log_text())
            self.assertEqual([n for n in os.listdir(self.home) if ".tmp." in n], [])
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)

    def test_a_non_finite_number_already_in_a_file_is_corrupt_not_trusted(self):
        for name in ("state.json", "config.json"):
            with open(os.path.join(self.home, name), "w") as f:
                f.write('{"version": 1, "mem_avail": {"gb": Infinity, "at": 1}, "mem_reserve_gb": Infinity, "queue": [], "running": []}')
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            self.assertIsNone(cg.store.load_state()["mem_avail"])
            self.assertNotEqual(cg.store.load_config()["mem_reserve_gb"], float("inf"))
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)

    def test_a_state_entry_with_a_non_finite_since_ts_is_refused(self):
        entry = {"ticket": "t-1", "seq": 1, "lane": "A", "who": "", "label": "", "cores": 1, "pids": [os.getpid()], "since": "x", "since_ts": 1.0}
        self.assertEqual(cg.store._check_state({"running": [entry], "queue": []})["running"][0]["ticket"], "t-1")
        for bad in (float("nan"), float("inf"), "1", True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                cg.store._check_state({"running": [dict(entry, since_ts=bad)], "queue": []})
        with open(os.path.join(self.home, "state.json"), "w") as f:
            f.write(json.dumps({"version": 1, "running": [dict(entry, since_ts=1.0)], "queue": []}).replace('"since_ts": 1.0', '"since_ts": NaN'))
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            self.assertEqual(cg.store.load_state()["running"], [])
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)
        self.assertEqual(len([n for n in os.listdir(self.home) if n.startswith("state.json.corrupt-")]), 1)
        self.assertIn("state.json is corrupt", self.log_text())


    def test_state_level_numbers_refuse_non_finite_values(self):
        for bad in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                cg.store._check_state({"running": [], "queue": [], "cpu_idle": {"idle": 50, "at": bad}})
            with self.assertRaises(ValueError, msg=repr(bad)):
                cg.store._check_state({"running": [], "queue": [], "last_admit_ts": bad})
        with self.assertRaises(ValueError):
            cg.store._check_state({"running": [], "queue": [], "seq": True})
        self.assertFalse(cg.store.is_percent(float("nan")))
        self.assertFalse(cg.store.is_percent(True))

class DoorSizes(GuardCase):
    def test_a_tiny_learned_need_is_never_printed_as_a_size_the_parser_refuses(self):
        for need in (0.001, 0.03, 0.049, 0.05, 0.1, 7.46, 1e9):
            flags = door.size_flags({"place": {"needs": 2, "mem_needs": need}}, None)
            gb = float(flags.split("--mem ")[1].split()[0])
            self.assertEqual(argtypes.gb_arg(repr(gb)), gb)
            self.assertGreaterEqual(gb, 0.1, flags)
        for need in (None, 0, float("nan"), float("inf")):
            self.assertNotIn("--mem", door.size_flags({"place": {"needs": 2, "mem_needs": need}}, None))

    def test_the_printed_size_passes_the_real_enter_parser(self):
        flags = door.size_flags({"place": {"needs": 1, "mem_needs": 0.03}}, None)
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), *flags.split())
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)


class BadArguments(GuardCase):
    def test_an_argparse_failure_in_enter_is_logged(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--mem", "0")
        self.assertEqual(r.returncode, 2)
        self.assertRegex(self.log_text(), r"bad arguments, nothing was run: .*--mem")
        self.assertEqual(self.status()["running"], [])


class PassingOverAStalledHead(GuardCase):
    def test_every_job_behind_a_stalled_head_goes_in_without_waiting_again(self):
        old = os.environ.get("CPU_GUARD_FAKE_SYSCTL")
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = FAKE_SYSCTL
        try:
            cfg = {"pool": 8, "reserve": 2, "lanes": {}}
            now = time.time()
            st = {"version": 1, "seq": 9, "running": [], "cpu_idle": None, "last_admit_ts": 0,
                  "queue": [queue_entry("t-1", 1, "OLD"), queue_entry("t-2", 2, "NEW"), queue_entry("t-3", 3, "NEW")],
                  "head_ready": {"ticket": "t-1", "since": now - 11.0, "told": False}}
            rd = {"cpu": {"user": 0.0, "system": 0.0, "idle": 100.0, "window_s": 0.0}, "level": 1, "now": now, "tick": 1.0}
            first = cg.admission.decide(cfg, st, rd, "t-2")
            self.assertEqual(first.admit, "t-2")
            cg.admission.settle(st, first, now)
            self.assertEqual(st["head_ready"]["ticket"], "t-1")
            st["queue"] = [q for q in st["queue"] if q["ticket"] != "t-2"]
            rd = dict(rd, now=now + 2.5)
            second = cg.admission.decide(cfg, st, rd, "t-3")
            self.assertEqual((second.admit, second.how), ("t-3", "head"))
            cg.admission.settle(st, second, now + 2.5)
            self.assertEqual(st["head_ready"]["ticket"], "t-1")
            self.assertEqual(cg.admission.decide(cfg, st, dict(rd, now=now + 5.0), "t-1").admit, "t-1")
            cg.admission.settle(st, cg.admission.decide(cfg, st, dict(rd, now=now + 5.0), "t-1"), now + 5.0)
            self.assertIsNone(st["head_ready"])
        finally:
            if old is None:
                os.environ.pop("CPU_GUARD_FAKE_SYSCTL", None)
            else:
                os.environ["CPU_GUARD_FAKE_SYSCTL"] = old


class UnreadableHistory(GuardCase):
    def test_a_history_that_cannot_be_read_is_logged_and_the_guard_goes_on(self):
        os.mkdir(os.path.join(self.home, "history.jsonl"))
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--cores", "1")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        self.assertIn("how", self.status()["running"][0])
        self.assertIn("history.jsonl is unreadable", self.log_text())
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            self.assertEqual(cg.history.load(), [])
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)


class NonFiniteHistory(GuardCase):
    def test_a_row_with_a_non_finite_number_takes_the_corrupt_path(self):
        good = {"lane": "A", "wall_s": 1.0, "end_ts": 2.0}
        for field, bad in (("wall_s", "NaN"), ("end_ts", "Infinity"), ("mem_peak", "Infinity"), ("mem_need", "-Infinity"), ("cores", "NaN"),
                           ("mem_peak", '"NaN"'), ("mem_need", '"Infinity"'), ("cores", '"2"')):
            for name in os.listdir(self.home):
                if name.startswith("history.jsonl"):
                    os.remove(os.path.join(self.home, name))
            with open(os.path.join(self.home, "history.jsonl"), "w") as f:
                f.write(json.dumps(good) + "\n" + json.dumps(good).replace("}", ', "%s": %s}' % (field, bad)) + "\n")
            os.environ["CPU_GUARD_HOME"] = self.home
            try:
                self.assertEqual(cg.history.load(), [], field)
            finally:
                os.environ.pop("CPU_GUARD_HOME", None)
            self.assertEqual(len([n for n in os.listdir(self.home) if ".corrupt-" in n]), 1, field)
            self.assertIn("history.jsonl is corrupt", self.log_text())
            for n in os.listdir(self.home):
                if ".corrupt-" in n:
                    os.remove(os.path.join(self.home, n))

    def test_a_finite_row_with_empty_optional_numbers_loads(self):
        with open(os.path.join(self.home, "history.jsonl"), "w") as f:
            f.write(json.dumps({"lane": "A", "wall_s": 1.0, "end_ts": 2.0, "mem_peak": None, "mem_need": None, "cores": 2}) + "\n")
        os.environ["CPU_GUARD_HOME"] = self.home
        try:
            self.assertEqual(len(cg.history.load()), 1)
        finally:
            os.environ.pop("CPU_GUARD_HOME", None)


class Cause(GuardCase):
    def rows(self):
        try:
            with open(os.path.join(self.home, "history.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def left(self, *extra):
        h = self.holder()
        r = self.cli("enter", "--lane", "A", "--holder", str(h.pid), "--cores", "1")
        ticket = r.stdout.split("CPU_GUARD_TICKET=")[1].split()[0]
        self.assertEqual(self.cli("leave", "--ticket", ticket, *extra).returncode, 0)
        return self.rows()[-1]["cause"]

    def test_leave_records_what_happened(self):
        self.assertEqual(self.left(), "exited")
        self.assertEqual(self.left("--rc", "0"), "exited")
        self.assertEqual(self.left("--rc", "2"), "failed")
        self.assertEqual(self.left("--rc", "143"), "killed")
        self.assertEqual(self.left("--rc", "200"), "failed")
        self.assertEqual(self.left("--rc", "137"), "killed")

    def test_a_killed_shell_records_killed_in_every_shell_and_frees_the_slot(self):
        enter = "%s enter --holder $$ --lane A --cores 1" % shlex.quote(os.path.join(ROOT, "bin", "cpu-guard"))
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            if not os.path.exists(shell):
                continue
            for sig, want in (("TERM", "killed"), ("INT", "killed"), ("HUP", "killed")):
                before = len(self.rows())
                p = subprocess.run([shell, "-c", 'eval "$(%s)"; kill -%s $$; sleep 5' % (enter, sig)], env=self.env, capture_output=True, text=True, timeout=30, preexec_fn=default_signals)
                rows = self.rows()
                self.assertEqual(len(rows), before + 1, (shell, sig, p.stderr))
                self.assertEqual(rows[-1]["cause"], want, (shell, sig))
                self.assertEqual(self.status()["running"], [], (shell, sig))

    def test_a_signal_after_exit_calls_leave_exactly_once(self):
        counter = os.path.join(self.home, "leave-calls")
        wrapper = os.path.join(self.home, "slow-leave")
        with open(wrapper, "w") as f:
            f.write('#!/bin/sh\necho call >> %s\nsleep 1\nexec %s %s "$@"\n' % (shlex.quote(counter), shlex.quote(helpers.PY), shlex.quote(helpers.CLI)))
        os.chmod(wrapper, 0o755)
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            if os.path.exists(counter):
                os.remove(counter)
            swap = "import sys; sys.stdout.write(sys.stdin.read().replace(sys.argv[1], sys.argv[2]))"
            inside = lambda path: shlex.quote(path).replace("'", "'\"'\"'")
            enter = '%s %s enter --holder $$ --lane A --cores 1 | %s -c %s %s %s' % (
                shlex.quote(helpers.PY), shlex.quote(helpers.CLI), shlex.quote(helpers.PY), shlex.quote(swap),
                shlex.quote(inside(helpers.CLI)), shlex.quote(inside(wrapper)))
            p = subprocess.Popen([shell, "-c", 'eval "$(%s)"; echo ready; read x; exit 3' % enter], env=self.env, stdin=subprocess.PIPE, preexec_fn=default_signals,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.procs.append(p)
            self.assertEqual(p.stdout.readline().strip(), "ready")
            p.stdin.write("\n")
            p.stdin.flush()
            time.sleep(0.5)
            try:
                os.kill(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            p.wait(timeout=15)
            time.sleep(4.0)
            with open(counter) as f:
                self.assertEqual(f.read().split(), ["call"], shell)
            self.assertEqual(self.status()["running"], [], shell)

    def shell_in_line(self, shell, after):
        enter = "%s enter --holder $$ --lane A --cores 1" % shlex.quote(os.path.join(ROOT, "bin", "cpu-guard"))
        p = subprocess.Popen([shell, "-c", 'eval "$(%s)"; echo ready; read x; %s' % (enter, after)], env=self.env, stdin=subprocess.PIPE, preexec_fn=default_signals,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        return p

    def hold_lock(self):
        fd = os.open(os.path.join(self.home, "lock"), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def rows_after_leave(self, p, want):
        p.wait(timeout=15)
        deadline = time.time() + 15
        while time.time() < deadline and len(self.rows()) < want:
            time.sleep(0.1)
        time.sleep(1.0)
        return self.rows()

    def test_a_signal_while_the_exit_trap_is_leaving_leaves_once(self):
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            before = len(self.rows())
            p = self.shell_in_line(shell, "exit 3")
            fd = self.hold_lock()
            p.stdin.write("\n")
            p.stdin.flush()
            time.sleep(1.0)
            os.kill(p.pid, signal.SIGTERM)
            time.sleep(0.5)
            os.close(fd)
            rows = self.rows_after_leave(p, before + 1)
            self.assertEqual(len(rows), before + 1, shell)
            self.assertEqual(rows[-1]["cause"], "failed", shell)
            self.assertEqual(self.status()["running"], [], shell)

    def test_a_second_signal_while_a_signal_trap_is_leaving_leaves_once(self):
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            before = len(self.rows())
            p = self.shell_in_line(shell, "kill -TERM $$; sleep 5")
            fd = self.hold_lock()
            p.stdin.write("\n")
            p.stdin.flush()
            time.sleep(1.0)
            os.kill(p.pid, signal.SIGINT)
            time.sleep(0.5)
            os.close(fd)
            rows = self.rows_after_leave(p, before + 1)
            self.assertEqual(len(rows), before + 1, shell)
            self.assertEqual(rows[-1]["cause"], "killed", shell)
            self.assertEqual(self.status()["running"], [], shell)

    def test_a_shell_killed_with_sigkill_has_its_slot_reclaimed(self):
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            p = self.shell_in_line(shell, "sleep 5")
            self.assertEqual(len(self.status()["running"]), 1, shell)
            os.kill(p.pid, signal.SIGKILL)
            p.wait(timeout=10)
            self.assertEqual(self.status()["running"], [], shell)

    def test_an_old_waiter_without_rc_still_leaves_cleanly(self):
        self.assertEqual(self.left(), "exited")

    def test_the_trap_in_a_real_shell_passes_the_exit_status(self):
        for shell, code, cause in (("/bin/sh", 0, "exited"), ("/bin/bash", 3, "failed"), ("/bin/zsh", 3, "failed")):
            if not os.path.exists(shell):
                continue
            h = self.holder()
            enter = "%s enter --holder $$ --lane A --cores 1" % shlex.quote(os.path.join(ROOT, "bin", "cpu-guard"))
            subprocess.run([shell, "-c", 'eval "$(%s)"; exit %d' % (enter, code)], env=self.env, capture_output=True, text=True, timeout=30, preexec_fn=default_signals)
            self.assertEqual(self.rows()[-1]["cause"], cause, shell)

    def test_the_exit_trap_leaves_no_variable_behind_and_still_passes_the_status(self):
        for shell in ("/bin/sh", "/bin/bash", "/bin/zsh"):
            if not os.path.exists(shell):
                continue
            h = self.holder()
            out = self.cli("enter", "--holder", str(h.pid), "--lane", "A", "--cores", "1").stdout
            handler = shlex.split(out.splitlines()[1])[1]
            before = len(self.rows())
            r = subprocess.run([shell, "-c", '(exit 3); %s\necho "var=${__cg_rc-unset}"' % handler], env=self.env, capture_output=True, text=True, timeout=30, preexec_fn=default_signals)
            self.assertIn("var=unset", r.stdout, (shell, r.stdout, r.stderr))
            self.assertEqual(len(self.rows()), before + 1, shell)
            self.assertEqual(self.rows()[-1]["cause"], "failed", shell)

    def test_run_records_the_real_cause(self):
        self.assertEqual(self.cli("run", "--lane", "A", "--", "true").returncode, 0)
        self.assertEqual(self.rows()[-1]["cause"], "exited")
        self.assertEqual(self.cli("run", "--lane", "A", "--", "false").returncode, 1)
        self.assertEqual(self.rows()[-1]["cause"], "failed")

    def test_failed_runs_do_not_teach_time_or_ram(self):
        row = {"lane": "A", "kind": "k", "host": "h", "cores": 2, "mem_need": 2.0, "mem_peak": 50.0, "wall_s": 0.1, "waited_s": 0.0, "how": "head", "cause": "failed", "end_ts": 1.0, "delayed_head_s": 0}
        rows = [dict(row, end_ts=float(i)) for i in range(10)]
        self.assertIsNone(cg.history.estimates(rows, "A", "k"))
        self.assertEqual(cg.history.learned_mem(rows), {})

    def test_every_optional_number_in_a_history_row_must_be_finite(self):
        row = {"lane": "A", "kind": "k", "wall_s": 1.0, "end_ts": 1.0}
        self.assertTrue(cg.history.row_ok(row))
        for key in ("mem_peak", "mem_need", "cores", "waited_s", "delayed_head_s"):
            self.assertTrue(cg.history.row_ok(dict(row, **{key: None})), key)
            for bad in (float("nan"), float("inf"), "1", True):
                self.assertFalse(cg.history.row_ok(dict(row, **{key: bad})), (key, bad))

    def test_a_non_finite_peak_never_teaches_ram(self):
        row = {"lane": "A", "kind": "k", "host": "h", "cores": 2, "mem_need": 2.0, "wall_s": 0.1, "waited_s": 0.0, "how": "head", "cause": "exited", "end_ts": 1.0, "delayed_head_s": 0}
        self.assertEqual(cg.history.learned_mem([dict(row, mem_peak=float("inf"), end_ts=float(i)) for i in range(10)]), {})
        self.assertEqual(cg.history.learned_mem([dict(row, mem_peak=float("nan"), end_ts=float(i)) for i in range(10)]), {})


if __name__ == "__main__":
    unittest.main()
