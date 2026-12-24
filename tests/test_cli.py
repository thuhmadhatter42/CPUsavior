import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase, ROOT, CLI, PY, VERSION, validate, SPACELESS_ROOT

BANNED = ("please", "you can", "allows you to", "lets you", "simply", "easily", "in order to", "this will")


def schema():
    with open(os.path.join(ROOT, "docs", "status-schema.json")) as f:
        return json.load(f)


class Surface(GuardCase):
    def test_version_prints_the_version_file(self):
        r = self.cli("--version")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, VERSION))
        with open(CLI) as f:
            self.assertIn('__version__ = "%s"' % VERSION, f.read())

    def test_help_exists_for_every_command_and_follows_board_talk(self):
        for args in ([], ["enter"], ["leave"], ["run"], ["status"], ["lane"], ["lane", "set"], ["lane", "rm"], ["pool"], ["pool", "set"], ["pool", "auto"], ["pool", "set-load"], ["pool", "set-memory"], ["pool", "set-start-fraction"], ["pool", "set-ceiling"], ["pool", "reserve"], ["adopt"],
                     ["procs"], ["rule"], ["rule", "add"], ["rule", "ls"], ["rule", "rm"], ["meter"], ["meter", "tick"], ["meter", "set"]):
            r = self.cli(*(args + ["--help"]))
            self.assertEqual(r.returncode, 0, "%s: %s" % (args, r.stderr))
            low = r.stdout.lower()
            for w in BANNED:
                self.assertNotIn(w, low, "%s help says %r" % (args, w))
        out = self.cli("--help").stdout
        for sub in ("enter", "leave", "run", "status", "lane", "pool", "procs", "rule", "adopt", "meter"):
            self.assertIn(sub, out)
        sub_lines = [l for l in out.splitlines() if re.match(r"^    (enter|leave|run|status|lane|pool|procs|rule|adopt|link|meter) ", l)]
        self.assertEqual(len(sub_lines), 11)
        for l in sub_lines:
            self.assertLessEqual(len(l.split(None, 1)[1].strip()), 60, l)

    def test_status_json_matches_the_frozen_schema_and_sample(self):
        with open(os.path.join(ROOT, "docs", "status-sample.json")) as f:
            sample = json.load(f)
        self.assertEqual(validate(sample, schema()), [])
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        holder = self.holder()
        self.cli("lane", "set", "Jtools", "--cores", "3", "--priority", "high")
        r = self.cli("enter", "--lane", "Jtools", "--holder", str(holder.pid), "--who", "54a32719", "--label", "waf build")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)
        w = self.popen_cli("enter", "--lane", "Jtools", "--holder", str(holder.pid), "--who", "54a32719", "--label", "waf test")
        self.wait_until(lambda: self.status()["queue"])
        s = self.status()
        self.assertEqual(validate(s, schema()), [], s)
        self.assertEqual(set(s), set(sample))
        self.assertEqual(set(s), set(k for k, v in schema()["properties"].items() if not v.get("x-pending")))
        self.assertEqual(set(s["running"][0]), set(sample["running"][0]))
        self.assertEqual(set(s["queue"][0]), set(sample["queue"][0]))
        self.assertEqual(set(s["lanes"][0]), set(sample["lanes"][0]))
        self.assertEqual(s["version"], VERSION)
        self.assertEqual(s["cores_in_use"], 3)
        self.assertEqual(s["running"][0]["pids"], [holder.pid])
        self.assertEqual((s["queue"][0]["position"], s["queue"][0]["blocked_by"], s["queue"][0]["needs"]), (1, "cores", 3))
        self.assertEqual(s["queue"][0]["reason"], "0.0 free, needs 1.5 to start (3 cores); 6.5 cores busy outside the line")
        self.assertEqual(s["start_fraction"], 0.5)
        self.assertEqual((s["queue"][0]["behind"], s["queue"][0]["asked"], s["running"][0]["asked"]), (None, None, None))
        self.assertEqual((s["running"][0]["starting"], s["cores_starting"], s["ramp_s"], s["ceiling"]), (True, 3, 30, int(2.0 * s["pool"])))
        self.assertEqual((s["cores_busy"], s["cpu_idle_smoothed"]), (9.5, 5.0))
        self.assertIsInstance(s["running"][0]["cores_used"], float)
        self.assertEqual(s["lanes"][0], {"name": "Jtools", "cores": 3, "priority": "high", "door": "open", "mem_gb": None, "offload": "tests", "sofia": "auto", "running": 1, "waiting": 1})
        w.terminate()
        w.wait()

    def test_a_job_whose_use_cannot_be_read_shows_null_and_logs_why(self):
        self.cli("enter", "--lane", "L", "--holder", str(self.holder().pid))
        s = json.loads(self.cli("status", "--json", env={"CPU_GUARD_FAKE_PS": os.path.join(self.work, "no-such-ps")}).stdout)
        self.assertIsNone(s["running"][0]["cores_used"])
        self.assertIn("status: job CPU unread, the process table failed: FileNotFoundError", self.log_text())
        self.assertIn("(using ?, starting)", self.cli("status", env={"CPU_GUARD_FAKE_PS": os.path.join(self.work, "no-such-ps")}).stdout)
        fresh = self.holder().pid
        ps = self.write("ps.txt", "%d 1 80.0 1000 01:00 sleep\tsleep 30\n4242424 %d 70.5 1000 01:00 cc\tcc -c x.c\n" % (fresh, fresh))
        self.cli("enter", "--lane", "M", "--holder", str(fresh), "--cores", "1")
        s = json.loads(self.cli("status", "--json", env={"CPU_GUARD_FAKE_PS": ps}).stdout)
        self.assertEqual([r["cores_used"] for r in s["running"] if r["lane"] == "M"], [1.5])

    def test_empty_status_and_text_status_lists_log_paths(self):
        s = self.status()
        self.assertEqual((s["running"], s["queue"], s["lanes"]), ([], [], []))
        t = self.cli("status").stdout
        self.assertIn(os.path.join(self.home, "logs", "cpu-guard.log"), t)
        self.assertIn(os.path.join(self.home, "logs", "door-errors.log"), t)

    def test_the_suite_never_inherits_a_held_slot(self):
        probe = ("import json, os, sys; before = set(os.environ); sys.path.insert(0, %r); import helpers; "
                 "print(json.dumps([sorted(before), sorted(os.environ)]))" % os.path.join(ROOT, "tests"))
        script = 'out="$(%s %s enter --lane S --holder $$)" && printf "%%s\\n" "$out" | head -1 && eval "$out" && %s -c %s' % (
            shlex.quote(PY), shlex.quote(CLI), shlex.quote(PY), shlex.quote(probe))
        r = subprocess.run(["/bin/sh", "-c", script], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        first, last = r.stdout.splitlines()[0], r.stdout.splitlines()[-1]
        exported = set(kv.split("=", 1)[0] for kv in shlex.split(first)[1:])
        self.assertTrue({"CPU_GUARD_HELD", "CPU_GUARD_TICKET", "MAKEFLAGS"} <= exported, first)
        before, after = (set(x) for x in json.loads(last))
        self.assertEqual(exported - before, set())
        self.assertEqual(exported & after, set())

    def test_status_sends_the_lane_default_the_engine_uses(self):
        d = self.status()["default_cores"]
        h = self.holder()
        self.cli("enter", "--lane", "Fresh", "--holder", str(h.pid))
        self.assertEqual(self.status()["lanes"][0]["cores"], d)
        cg = helpers.load_cli_module()
        self.assertEqual(d, cg.lanes.LANE_DEFAULTS["cores"])

    def test_lane_and_pool_admin(self):
        self.assertEqual(self.cli("pool", "set", "6").returncode, 0)
        self.assertEqual(self.status()["pool"], 6)
        self.assertEqual(self.cli("lane", "set", "X", "--cores", "2", "--priority", "low", "--door", "closed").returncode, 0)
        lane = [l for l in self.status()["lanes"] if l["name"] == "X"][0]
        self.assertEqual((lane["cores"], lane["priority"], lane["door"]), (2, "low", "closed"))
        self.assertEqual(self.cli("lane", "set", "X", "--door", "open").returncode, 0)
        lane = [l for l in self.status()["lanes"] if l["name"] == "X"][0]
        self.assertEqual((lane["cores"], lane["priority"], lane["door"]), (2, "low", "open"))
        self.assertEqual(self.cli("lane", "rm", "X").returncode, 0)
        self.assertEqual(self.status()["lanes"], [])
        self.assertEqual(self.cli("pool", "set", "auto").returncode, 0)
        self.assertGreaterEqual(self.status()["pool"], 1)
        for bad in (["pool", "set", "0"], ["pool", "set", "x"], ["pool", "set", "default"], ["lane", "set", "X", "--cores", "0"],
                    ["lane", "set", "X", "--priority", "urgent"], ["lane", "set", "X", "--door", "ajar"], ["lane", "rm", "nope"]):
            self.assertNotEqual(self.cli(*bad).returncode, 0, bad)
        for line in ("pool set", "lane set X"):
            self.assertIn(line, self.log_text())

    def test_nothing_touches_the_live_home(self):
        fake_home = os.path.realpath(tempfile.mkdtemp(prefix="cghome-"))
        self.addCleanup(shutil.rmtree, fake_home, True)
        env = {"HOME": fake_home}
        for args in (["status"], ["status", "--json"], ["lane", "set", "X", "--cores", "2"], ["lane", "rm", "X"]):
            self.assertEqual(self.cli(*args, env=env).returncode, 0, args)
        self.assertFalse(os.path.exists(os.path.join(fake_home, ".cpu-guard")))
        self.assertEqual([n for n in os.listdir(fake_home) if n != "Library"], [])
        self.assertIn("lane set X", self.log_text())


class EnterLeave(GuardCase):
    home_root = SPACELESS_ROOT

    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"

    def test_enter_prints_exports_and_a_trap_and_leave_frees(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h.pid), "--who", "ab12cd34", "--label", "x")
        self.assertEqual(r.returncode, 0)
        lines = r.stdout.splitlines()
        fifo = os.path.join(self.home, "slots", "t-1.fifo")
        self.assertEqual(lines[0], "export CPU_GUARD_TICKET=t-1 CPU_GUARD_JOBS=4 MAKEFLAGS=%s JOBS=4 CMAKE_BUILD_PARALLEL_LEVEL=4 CARGO_BUILD_JOBS=4 CPU_GUARD_HELD=1 CPU_GUARD_JOBSERVER=%s" % (
            shlex.quote("-j4 --jobserver-auth=fifo:" + fifo), shlex.quote("fifo:" + fifo)))
        self.assertTrue(lines[1].startswith("trap '") and lines[1].endswith(" leave --ticket t-1; unset __cg_rc' EXIT"), lines[1])
        self.assertIn("leave --ticket t-1 --rc $__cg_rc 2>/dev/null || ", lines[1])
        self.assertIn("waited", r.stderr)
        self.assertEqual(len(self.status()["running"]), 1)
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        self.assertEqual(self.status()["running"], [])
        self.assertEqual(self.cli("leave", "--ticket", "t-1").returncode, 0)
        log = self.log_text()
        for word in ("queued t-1", "admit t-1", "release t-1"):
            self.assertIn(word, log)

    def test_nested_held_goes_straight_through(self):
        r = self.cli("enter", "--lane", "L", env={"CPU_GUARD_HELD": "1"})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(self.status()["running"], [])

    def test_the_trap_in_a_real_shell_releases_on_exit_and_default_holder_is_the_shell(self):
        for shell in ("sh", "bash", "zsh"):
            if not shutil.which(shell):
                continue
            script = 'eval "$(%s %s enter --lane S)" && %s %s status --json && echo shell=$$' % (
                shlex.quote(PY), shlex.quote(CLI), shlex.quote(PY), shlex.quote(CLI))
            r = subprocess.run([shell, "-c", script], capture_output=True, text=True, env=self.env, timeout=60)
            self.assertEqual(r.returncode, 0, (shell, r.stderr))
            inner = json.loads(r.stdout.splitlines()[0])
            shell_pid = int(r.stdout.splitlines()[1].split("=")[1])
            self.assertEqual(inner["running"][0]["pids"], [shell_pid], "%s: holder should be the shell itself" % shell)
            env_ok = subprocess.run([shell, "-c", 'eval "$(%s %s enter --lane S)" && echo "$MAKEFLAGS $CPU_GUARD_JOBS $JOBS"' % (shlex.quote(PY), shlex.quote(CLI))],
                                    capture_output=True, text=True, env=self.env, timeout=60)
            self.assertRegex(env_ok.stdout.strip(), r"^-j4 --jobserver-auth=fifo:.+\.fifo 4 4$", shell)
            self.assertEqual(self.status()["running"], [], "%s: the EXIT trap should have released" % shell)

    def test_a_waiter_whose_shell_was_killed_says_nothing_runs(self):
        self.cli("enter", "--lane", "L", "--cores", "1", "--holder", str(self.holder().pid))
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        shell = self.holder()
        w = self.popen_cli("enter", "--lane", "L", "--holder", str(shell.pid))
        self.wait_until(lambda: self.status()["queue"])
        shell.kill()
        shell.wait()
        out, err = w.communicate(timeout=30)
        self.assertEqual((w.returncode, out), (0, ""), err)
        self.assertIn("the holder of t-2 (pid %d) is gone; it left the line and nothing runs" % shell.pid, self.log_text())
        self.assertNotIn("ungated", self.log_text())

    def test_enter_takes_the_cores_the_job_asks_for(self):
        holder = self.holder()
        r = self.cli("enter", "--lane", "L", "--cores", "2", "--holder", str(holder.pid))
        self.assertIn("CPU_GUARD_JOBS=2 MAKEFLAGS='-j2 --jobserver-auth=fifo:", r.stdout, r.stderr)
        s = self.status()
        self.assertEqual((s["running"][0]["cores"], s["running"][0]["asked"], s["running"][0]["cores_changed"]), (2, 2, False))
        self.assertIn("asked=2", self.log_text())
        for bad in ("0", "-1", "x"):
            self.assertEqual(self.cli("enter", "--lane", "L", "--cores", bad).returncode, 2, bad)
        helpers.reap(holder)
        rr = self.cli("run", "--lane", "R", "--cores", "3", "--", "sh", "-c", 'echo "$CPU_GUARD_JOBS"')
        self.assertEqual(rr.stdout.strip(), "3", rr.stderr)

    def cores(self, n):
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=%d,hw.memsize=68719476736" % n

    def test_enter_waits_in_order_then_announces(self):
        self.cores(10)
        h = self.holder()
        a = self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        self.assertIn("t-1", a.stdout)
        h2 = self.holder()
        w = self.popen_cli("enter", "--lane", "L", "--holder", str(h2.pid))
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(0.7)
        self.cli("leave", "--ticket", "t-1")
        out, err = w.communicate(timeout=10)
        self.assertIn("CPU_GUARD_TICKET=t-2", out)
        self.assertEqual(err.count("CPU Savior: you're #"), 1, err)
        self.assertIn("you're #1 in line for 4 cores (nobody ahead); 0.0 free now. t-2, lane L. You're in line; don't retry.", err)
        self.assertIn("CPU Savior: you're in — t-2, lane L, 4 cores, waited", err)

    def test_position_message_repeats_only_when_n_changes(self):
        self.position_messages(10)

    def test_a_head_turning_ready_prints_no_extra_line_on_a_big_mac(self):
        self.position_messages(24)

    def position_messages(self, cores):
        self.cores(cores)
        h = self.holder()
        self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        h2, h3 = self.holder(), self.holder()
        w2 = self.popen_cli("enter", "--lane", "L", "--holder", str(h2.pid))
        self.wait_until(lambda: len(self.status()["queue"]) == 1)
        w3 = self.popen_cli("enter", "--lane", "L", "--holder", str(h3.pid))
        self.wait_until(lambda: len(self.status()["queue"]) == 2)
        self.cli("leave", "--ticket", "t-1")
        o2, e2 = w2.communicate(timeout=10)
        self.assertIn("t-2", o2)
        time.sleep(0.8)
        self.cli("leave", "--ticket", "t-2")
        o3, e3 = w3.communicate(timeout=10)
        self.assertIn("you're #2 in line for 4 cores (1 job ahead: t-2 L)", e3)
        self.assertIn("you're #1 in line for 4 cores (nobody ahead)", e3)
        self.assertEqual(e3.count("in line for"), 2, e3)

    def test_interrupted_waiter_leaves_the_line_and_cancels_the_job(self):
        h = self.holder()
        self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        h2 = self.holder()
        w = self.popen_cli("enter", "--lane", "L", "--holder", str(h2.pid))
        self.wait_until(lambda: self.status()["queue"])
        w.send_signal(signal.SIGTERM)
        out, err = w.communicate(timeout=10)
        self.assertEqual(w.returncode, 143)
        self.assertEqual(out.strip(), "exit 143")
        self.assertEqual(self.status()["queue"], [])
        self.assertEqual(len(self.status()["running"]), 1)

    def test_a_cancel_before_the_line_is_a_cancel_too(self):
        cg = helpers.load_cli_module()
        saved = dict((s, signal.getsignal(s)) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
        real = cg.lanes.resolve_lane

        def interrupted_lane(explicit=None, cwd=None):
            os.kill(os.getpid(), signal.SIGINT)
            return real(explicit, cwd)
        cg.lanes.resolve_lane = interrupted_lane
        out = []
        real_write = cg.say.out
        env = mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        try:
            cg.say.out = lambda text: out.append(text) or True
            args = cg.build_parser().parse_args(["enter", "--lane", "L", "--holder", str(self.holder().pid)])
            rc = cg.cmd_enter.run(args, None)
        finally:
            cg.say.out = real_write
            for s, h in saved.items():
                signal.signal(s, h)
        self.assertEqual((rc, "".join(out)), (130, "exit 130\n"))
        self.assertEqual(self.status()["queue"] + self.status()["running"], [])

    def test_default_holder_never_guesses(self):
        cg = helpers.load_cli_module()

        def broken(pid):
            raise OSError("ps failed")
        cg.proctable._ps_parent = broken
        with self.assertRaises(OSError):
            cg.proctable.default_holder()

    def test_who_comes_from_the_flag_only(self):
        h = self.holder()
        self.cli("enter", "--lane", "L", "--holder", str(h.pid), env={"CPU_GUARD_WHO": "fromenv"})
        self.assertEqual(self.status()["running"][0]["who"], "")


class FailOpen(GuardCase):
    def test_enter_prints_nothing_and_exits_0_when_the_home_is_unusable(self):
        blocker = self.write("not-a-dir", "x")
        r = self.cli("enter", "--lane", "L", "--holder", str(os.getpid()), env={"CPU_GUARD_HOME": os.path.join(blocker, "sub")})
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_corrupt_state_is_moved_aside_and_the_door_keeps_working(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "state.json"), "w") as f:
            f.write('{"queue": [oops')
        h = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        self.assertEqual(r.returncode, 0)
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout)
        aside = [n for n in os.listdir(self.home) if n.startswith("state.json.corrupt-")]
        self.assertEqual(len(aside), 1)
        self.assertIn("state.json is corrupt", self.log_text())

    def test_corrupt_config_is_moved_aside_too(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            f.write("not json")
        self.assertEqual(self.status()["lanes"], [])
        self.assertTrue([n for n in os.listdir(self.home) if n.startswith("config.json.corrupt-")])

    def test_wrong_shape_counts_as_corrupt(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "state.json"), "w") as f:
            json.dump({"running": "nope", "queue": []}, f)
        self.assertEqual(self.status()["running"], [])
        self.assertTrue([n for n in os.listdir(self.home) if n.startswith("state.json.corrupt-")])

    def test_a_wrong_value_is_a_corrupt_file_never_a_quiet_default(self):
        for cfg, why in (({"lanes": {"X": {"cores": "8"}}}, "lane 'X' cores"), ({"lanes": {"X": {"door": "ajar"}}}, "lane 'X' door"),
                         ({"lanes": {"X": {"priority": "urgent"}}}, "lane 'X' priority"), ({"pool": 0}, "pool 0"),
                         ({"pool": True}, "pool True"), ({"load_gate": 0.2}, "load_gate 0.2"), ({"reserve": -1}, "reserve -1"), ({"rule_seq": "3"}, "rule_seq")):
            with open(os.path.join(self.home, "config.json"), "w") as f:
                json.dump(cfg, f)
            s = self.status()
            self.assertEqual(s["lanes"], [], cfg)
            self.assertIn(why, self.log_text())
            aside = [n for n in os.listdir(self.home) if n.startswith("config.json.corrupt-")]
            self.assertTrue(aside, cfg)
            for n in aside:
                shutil.move(os.path.join(self.home, n), os.path.join(self.work, n + str(time.time())))
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"lanes": {"X": {"cores": 2}}}, f)
        self.assertEqual(self.status()["lanes"][0], {"name": "X", "cores": 2, "priority": "normal", "door": "open", "mem_gb": None, "running": 0, "waiting": 0, "offload": "tests", "sofia": "auto"})

    def test_a_state_entry_missing_a_field_is_corrupt_never_counted_as_zero(self):
        live = self.holder().pid
        entry = {"ticket": "t-1", "seq": 1, "lane": "A", "who": "", "label": "", "pids": [live], "since": "x", "since_ts": 1.0}
        for e, why in ((entry, "cores None"), (dict(entry, cores=4, pids=[0]), "pids/cores"), (dict(entry, cores=4, who=None), "who None")):
            with open(os.path.join(self.home, "state.json"), "w") as f:
                json.dump({"version": 1, "seq": 1, "running": [e], "queue": []}, f)
            s = self.status()
            self.assertEqual((s["running"], s["cores_in_use"]), ([], 0), e)
            self.assertIn(why, self.log_text())
            for n in [n for n in os.listdir(self.home) if n.startswith("state.json.corrupt-")]:
                shutil.move(os.path.join(self.home, n), os.path.join(self.work, n + str(time.time())))
        for bad in ("0", "1", "-1", "x"):
            r = self.cli("enter", "--lane", "L", "--holder", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("a process id", r.stderr)

    def test_a_house_log_that_cannot_open_is_said_out_loud_and_gating_goes_on(self):
        with open(os.path.join(self.home, "logs"), "w") as f:
            f.write("not a folder")
        h = self.holder()
        r = self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        self.assertIn("export CPU_GUARD_TICKET=", r.stdout)
        self.assertIn("house log unavailable", r.stderr)
        self.assertEqual(len(self.status()["running"]), 1)
        kit = os.path.join(self.work, "kit")
        os.makedirs(os.path.join(kit, "bin"))
        os.makedirs(os.path.join(kit, "lib"))
        shutil.copy(os.path.join(helpers.ROOT, "bin", "cpu-guard"), os.path.join(kit, "bin", "cpu-guard"))
        shutil.copytree(os.path.join(helpers.ROOT, "lib", "cpuguard"), os.path.join(kit, "lib", "cpuguard"))
        r = subprocess.run([PY, os.path.join(kit, "bin", "cpu-guard"), "pool", "set", "3"], capture_output=True, text=True,
                           env=dict(os.environ, CPU_GUARD_HOME=os.path.join(self.work, "home2")), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("houselog.py is not beside the CLI", r.stderr)

    def test_admin_commands_fail_loudly_with_the_log_path(self):
        blocker = self.write("not-a-dir2", "x")
        r = self.cli("pool", "set", "3", env={"CPU_GUARD_HOME": os.path.join(blocker, "sub")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("cpu-guard.log", r.stderr)


class Run(GuardCase):
    home_root = SPACELESS_ROOT

    def test_exit_code_passes_through(self):
        for code in (0, 7, 42):
            r = self.cli("run", "--lane", "R", "--", "sh", "-c", "exit %d" % code)
            self.assertEqual(r.returncode, code)
        self.assertEqual(self.status()["running"], [])
        self.assertEqual(self.cli("run", "--lane", "R", "--", "/no/such/tool").returncode, 127)
        self.assertEqual(self.status()["running"], [])

    def test_run_needs_a_command(self):
        self.assertEqual(self.cli("run", "--lane", "R").returncode, 2)

    def test_caps_reach_the_child_and_numeric_j_is_rewritten(self):
        self.cli("lane", "set", "R", "--cores", "3")
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", 'echo "$MAKEFLAGS $JOBS $CPU_GUARD_HELD $CARGO_BUILD_JOBS"')
        self.assertRegex(r.stdout.strip(), r"^-j3 --jobserver-auth=fifo:.+\.fifo 3 1 3$")
        r = self.cli("run", "--lane", "R", "--", "echo", "-j8", "--jobs", "12", "-j", "5", "--jobs=9", "-jobs", "7", "-jq", "x")
        self.assertEqual(r.stdout.strip(), "-j3 --jobs 3 -j 3 --jobs=3 -jobs 3 -jq x")

    def test_one_label_shaper_for_enter_run_and_the_door(self):
        long = "build   the\tthing " + "y" * 100
        shaped = helpers.load_cli_module().lanes.clean_label(long)
        self.assertEqual((len(shaped), shaped[:15]), (helpers.load_cli_module().lanes.LABEL_MAX, "build the thing"))
        self.assertEqual(helpers.load_cli_module().lanes.clean_label(None), "")
        p = self.popen_cli("run", "--lane", "R", "--label", long, "--", "sleep", "2")
        s = self.wait_until(lambda: self.status()["running"] and self.status())
        self.assertEqual(s["running"][0]["label"], shaped)
        p.communicate(timeout=10)
        p = self.popen_cli("run", "--lane", "R", "--", "sh", "-c", "sleep 2 # " + "z" * 100)
        s = self.wait_until(lambda: self.status()["running"] and self.status())
        self.assertEqual(len(s["running"][0]["label"]), helpers.load_cli_module().lanes.LABEL_MAX)
        p.communicate(timeout=10)
        h = self.spawn(["sleep", "30"])
        r = self.cli("enter", "--lane", "E", "--holder", str(h.pid), "--label", long)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.status()["running"][0]["label"], shaped)

    def test_the_slot_is_held_while_the_child_runs_and_pids_are_recorded(self):
        p = self.popen_cli("run", "--lane", "R", "--label", "nap", "--", "sleep", "2")
        s = self.wait_until(lambda: self.status()["running"] and self.status())
        self.assertEqual(s["running"][0]["label"], "nap")
        self.assertIn(p.pid, s["running"][0]["pids"])
        self.assertEqual(len(s["running"][0]["pids"]), 2)
        p.communicate(timeout=10)
        self.assertEqual(self.status()["running"], [])

    def test_sigterm_goes_to_the_child_only_and_its_exit_code_comes_back(self):
        script = 'trap "echo child-got-TERM; exit 42" TERM; echo ready; n=0; while [ $n -lt 600 ]; do n=$((n+1)); sleep 0.1; done'
        p = self.popen_cli("run", "--lane", "R", "--", "sh", "-c", script)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, 42)
        self.assertIn("child-got-TERM", out)
        self.assertEqual(self.status()["running"], [])

    def test_run_fails_open_when_the_guard_is_broken(self):
        blocker = self.write("not-a-dir3", "x")
        r = self.cli("run", "--lane", "R", "--", "sh", "-c", "echo ran; exit 5", env={"CPU_GUARD_HOME": os.path.join(blocker, "sub")})
        self.assertEqual((r.returncode, r.stdout.strip()), (5, "ran"))

    def test_nested_run_takes_no_second_slot(self):
        r = self.cli("run", "--lane", "R", "--", PY, CLI, "run", "--lane", "R", "--", "sh", "-c", "echo inner-ok")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "inner-ok"))


class IdleWaiter(GuardCase):
    poll = "2"

    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"

    def test_a_waiter_uses_no_cpu_with_the_default_two_second_poll(self):
        h = self.holder()
        self.cli("enter", "--lane", "L", "--holder", str(h.pid))
        w = self.popen_cli("enter", "--lane", "L", "--holder", str(self.holder().pid))
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(1.0)
        c1 = helpers.cpu_seconds(w.pid)
        time.sleep(4.0)
        c2 = helpers.cpu_seconds(w.pid)
        self.assertIsNotNone(c1)
        self.assertLessEqual(c2 - c1, 0.05, "waiter burned %.2fs of CPU in 4 s" % (c2 - c1))
        self.cli("leave", "--ticket", "t-1")
        w.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
