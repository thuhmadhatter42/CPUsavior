import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase, ROOT, validate

cg = helpers.load_cli_module()

ME = 501
NOW = 1_000_000.0
CLAUDE_PATH = "/Users/x/.local/share/claude/versions/2.1.346/claude"
PRO_TOOLS = "/Applications/Pro Tools.app/Contents/MacOS/Pro Tools"
SHORTCUTS = "/System/Applications/Shortcuts.app/Contents/MacOS/Shortcuts"
BACKUPD = "/System/Library/CoreServices/backupd"
HOT = 90.0


def row(pid, ppid, cpu, name, args, uid=ME):
    return {"pid": pid, "ppid": ppid, "cpu": cpu, "rss_kb": 1000, "etime": "10:00", "name": name, "args": args, "uid": uid}


def fleet():
    return [
        row(1, 0, 0.0, "launchd", "/sbin/launchd", 0),
        row(100, 1, 5.0, "claude", "claude"),
        row(101, 100, 0.1, "zsh", "/bin/zsh -c pmset"),
        row(102, 101, HOT, "pmset", "/usr/bin/pmset -g log"),
        row(103, 100, 3.0, "node", "node /opt/modelcontextprotocol/server/index.js"),
        row(110, 1, 40.0, "Shortcuts", SHORTCUTS),
        row(111, 110, 10.0, "ShortcutsHelper", "/System/Library/PrivateFrameworks/Shortcuts.framework/Helper"),
        row(120, 1, 30.0, "backupd", BACKUPD, 0),
        row(121, 1, 20.0, "mds_stores", "/System/Library/Frameworks/CoreServices.framework/mds_stores", 89),
        row(130, 1, 120.0, "Pro Tools", PRO_TOOLS),
        row(140, 1, 2.0, "tool", "/usr/local/bin/tool --serve"),
        row(150, 1, 1.0, "Terminal", "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"),
        row(151, 150, 0.0, "zsh", "-zsh"),
        row(152, 151, 4.0, "vim", "vim notes.txt"),
    ]


def classes_of(rows, held=()):
    cls, _ = cg.meter.classify(rows, ME, set(held))
    return cls


def fresh_state():
    return cg.store.default_state()


def config(mode="on", cores=0.8, after=60):
    c = cg.store.default_config()
    c["renice"] = {"mode": mode, "cores": cores, "after_s": after}
    return c


def steady_identity(pid):
    return {"comm": "c%d" % pid, "start": "1.%06d" % pid}


class Recorder:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail or {}

    def __call__(self, pid):
        self.calls.append(pid)
        if pid in self.fail:
            raise self.fail[pid]


class Classes(unittest.TestCase):
    def test_every_process_lands_in_one_class(self):
        cls = classes_of(fleet())
        want = {100: "agent_runtime", 101: "agents_outside", 102: "agents_outside", 103: "agent_runtime", 110: "j_apps", 111: "j_apps",
                120: "system", 121: "system", 130: "j_apps", 140: "other", 150: "j_apps", 151: "j_apps", 152: "j_apps", 1: "system"}
        self.assertEqual(cls, want)

    def test_an_unknown_owner_is_named_without_reading_any_process(self):
        with mock.patch.object(cg.meter.proctable, "read_sessions", side_effect=AssertionError("read")):
            self.assertEqual(cg.meter.who_of(None), "unknown agent")

    def test_a_job_inside_the_door_is_in_line_before_anything_else(self):
        cls = classes_of(fleet(), held={102})
        self.assertEqual(cls[102], "in_line")
        self.assertEqual(cls[101], "agents_outside")

    def test_classes_sum_to_the_logical_cpus_and_idle_is_never_negative(self):
        rows = fleet()
        cls = classes_of(rows)
        t = cg.meter.tally(rows, cls, 10)
        self.assertAlmostEqual(sum(t.values()), 10, delta=0.1)
        self.assertGreater(t["idle"], 0)
        busy = cg.meter.tally(rows, cls, 2)
        self.assertEqual(busy["idle"], 0)
        self.assertAlmostEqual(sum(busy.values()), 2, delta=0.1)

    def test_tops_name_system_and_j_apps_with_approx(self):
        rows = [dict(r, approx=r["uid"] != ME) for r in fleet()]
        cls = classes_of(rows)
        self.assertEqual([(t["comm"], t["approx"]) for t in cg.meter.top_of(rows, cls, "system")][:2], [("backupd", True), ("mds_stores", True)])
        self.assertEqual(cg.meter.top_of(rows, cls, "j_apps")[0]["comm"], "Pro Tools")


class Attribution(GuardCase):
    def build(self, rows, sessions, cwds, meter=None):
        census = {"mine": ME, "sessions": sessions, "meter": meter or cg.meter.blank_meter(), "now": NOW}
        return cg.procs.build_procs(rows, cwds, [], [], 10, [1.0, 1.0, 1.0], os.path.basename, cg.rules.load_door(), census)

    def test_pmset_is_attributed_to_the_session_and_folder_that_spawned_it(self):
        d = self.build(fleet(), {100: "54a32719"}, {100: "/Users/x/proj"})
        a = d["agents"][0]
        self.assertEqual((a["claude_pid"], a["session"], a["folder"], a["lane"]), (100, "54a32719", "/Users/x/proj", "proj"))
        self.assertEqual(a["outside_cores"], round(a["ungated_cpu"] / 100.0, 2))
        self.assertIn("pmset", [t["comm"] for t in a["top"]])
        self.assertEqual(d["schema"], 2)
        self.assertEqual(validate(d, json.load(open(os.path.join(ROOT, "docs", "procs-schema.json")))), [], d)
        self.assertEqual([t["comm"] for t in d["system_top"]][:2], ["backupd", "mds_stores"])
        self.assertEqual(d["j_apps_top"][0]["comm"], "Pro Tools")

    def test_hot_since_and_reniced_come_from_the_meter_state(self):
        m = dict(cg.meter.blank_meter(), at=NOW - 5, streaks={"102:1.000102": NOW - 40.0}, reniced=[{"pid": 102, "comm": "pmset", "at": "2026-12-14T20:59:41-08:00"},
                 {"pid": 999, "comm": "gone", "at": "x"}])
        with mock.patch.object(cg.meter, "read_identity", steady_identity):
            a = self.build(fleet(), {}, {}, m)["agents"][0]
            reused = dict(m, streaks={"102:9.999999": NOW - 40.0})
            self.assertIsNone(self.build(fleet(), {}, {}, reused)["agents"][0]["hot_since"])
        self.assertEqual(a["hot_since"], cg.say.iso_of(NOW - 40.0))
        self.assertEqual(a["reniced"], [{"pid": 102, "comm": "pmset", "at": "2026-12-14T20:59:41-08:00"}])
        stale = dict(m, at=NOW - 500)
        with mock.patch.object(cg.meter, "read_identity", steady_identity):
            self.assertIsNone(self.build(fleet(), {}, {}, stale)["agents"][0]["hot_since"])

    def test_session_ids_are_read_from_the_claude_session_files(self):
        sd = os.path.join(self.work, "sessions")
        os.makedirs(sd)
        with open(os.path.join(sd, "100.json"), "w") as f:
            json.dump({"pid": 100, "sessionId": "54a32719-7760-452b-89db-5d4a9ffc2ed1"}, f)
        with open(os.path.join(sd, "200.json"), "w") as f:
            f.write("{bad")
        with mock.patch.dict(os.environ, {"CPU_GUARD_SESSION_DIRS": sd}):
            self.assertEqual(cg.proctable.read_sessions([100, 200, 300]), {100: "54a32719"})


class Renice(unittest.TestCase):
    def tick(self, rows, now, state=None, cfg=None, dry=False, set_nice=None, nice=0, ident=steady_identity):
        state = state if state is not None else fresh_state()
        set_nice = set_nice if set_nice is not None else Recorder()
        with mock.patch.object(cg.meter, "set_nice", set_nice), mock.patch.object(cg.meter, "current_nice", lambda pid: nice), \
                mock.patch.object(cg.meter, "read_identity", ident):
            res = cg.meter.tick(rows, cfg or config(), state, now, ME, 10, dry_run=dry)
        state["meter"] = res["meter"]
        return res, set_nice

    def test_lowered_only_after_the_whole_streak(self):
        state = fresh_state()
        rec = Recorder()
        for t in (0, 30, 59):
            res, _ = self.tick(fleet(), NOW + t, state, set_nice=rec)
            self.assertEqual(res["lowered"], [], t)
        self.assertEqual(rec.calls, [])
        res, _ = self.tick(fleet(), NOW + 61, state, set_nice=rec)
        self.assertEqual(rec.calls, [102])
        self.assertEqual([e["pid"] for e in res["lowered"]], [102])
        self.assertEqual(res["today"], 1)

    def test_a_dip_or_a_long_gap_restarts_the_streak(self):
        state = fresh_state()
        rec = Recorder()
        self.tick(fleet(), NOW, state, set_nice=rec)
        cool = [dict(r, cpu=10.0) if r["pid"] == 102 else r for r in fleet()]
        self.tick(cool, NOW + 30, state, set_nice=rec)
        self.tick(fleet(), NOW + 61, state, set_nice=rec)
        self.assertEqual(rec.calls, [])
        self.tick(fleet(), NOW + 100, state, set_nice=rec)
        self.tick(fleet(), NOW + 100 + 36 + 60, state, set_nice=rec)
        self.assertEqual(rec.calls, [])

    def test_the_threshold_is_in_cores(self):
        state = fresh_state()
        rec = Recorder()
        below = [dict(r, cpu=79.0) if r["pid"] == 102 else r for r in fleet()]
        for t in (0, 30, 61, 91):
            self.tick(below, NOW + t, state, set_nice=rec)
        self.assertEqual(rec.calls, [])

    def test_protected_processes_are_never_touched_under_a_claude_ancestor(self):
        rows = fleet() + [
            row(200, 102, 150.0, "Pro Tools", PRO_TOOLS),
            row(201, 102, 150.0, "AvidAudioServer", "/Library/Application Support/Avid/AvidAudioServer"),
            row(202, 102, 150.0, "coreaudiod", "/usr/sbin/coreaudiod", 202),
            row(203, 102, 150.0, "WindowServer", "/System/Library/WindowServer"),
            row(204, 102, 150.0, "Finder", "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"),
            row(205, 102, 150.0, "Dock", "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"),
            row(206, 102, 150.0, "rooted", "/usr/bin/sudo thing", 0),
            row(207, 200, 150.0, "plugin-host", "/opt/host --child"),
            row(208, 102, 150.0, "cpu-guard", "python3 /x/cpu-guard run -- make"),
            row(209, 208, 150.0, "make", "make -j4"),
            row(210, 102, 150.0, "waiter", "python3 waiter.py"),
            row(211, 210, 150.0, "queued-child", "child"),
        ]
        state = fresh_state()
        state["queue"] = [{"ticket": "t-9", "holder": 210, "waiter": 210, "lane": "L", "who": "", "label": "", "since": "x", "seq": 1, "since_ts": 1.0}]
        rec = Recorder()
        for t in (0, 30, 61, 91):
            self.tick(rows, NOW + t, state, set_nice=rec)
        self.assertEqual(sorted(set(rec.calls)), [102])

    def test_a_job_inside_the_door_is_never_touched(self):
        state = fresh_state()
        state["running"] = [{"ticket": "t-1", "lane": "L", "who": "", "label": "", "cores": 2, "pids": [101], "since": "x", "seq": 1, "since_ts": 1.0}]
        rec = Recorder()
        for t in (0, 30, 61, 91):
            self.tick(fleet(), NOW + t, state, set_nice=rec)
        self.assertEqual(rec.calls, [])

    def test_the_call_is_nice_10_on_the_pid_and_nothing_else(self):
        seen = []
        with mock.patch.object(os, "setpriority", lambda which, pid, prio: seen.append((which, pid, prio))), \
                mock.patch.object(cg.meter, "current_nice", lambda pid: 0):
            cg.meter.set_nice(4321)
        self.assertEqual(seen, [(os.PRIO_PROCESS, 4321, 10)])

    def test_no_signal_is_ever_sent_and_the_source_cannot_send_one(self):
        def boom(*a):
            raise AssertionError("signal sent %r" % (a,))
        state = fresh_state()
        with mock.patch.object(os, "kill", boom), mock.patch.object(os, "killpg", boom), mock.patch.object(signal, "raise_signal", boom):
            for t in (0, 30, 61):
                self.tick(fleet(), NOW + t, state)
        with open(os.path.join(ROOT, "lib", "cpuguard", "meter.py")) as f:
            src = f.read()
        for word in ("kill", "signal", "SIGSTOP", "SIGTERM", "taskpolicy", "QOS", "sudo", "subprocess"):
            self.assertNotIn(word, src, word)

    def test_off_changes_nothing_and_clears_the_streaks(self):
        state = fresh_state()
        rec = Recorder()
        self.tick(fleet(), NOW, state, set_nice=rec)
        self.assertTrue(state["meter"]["streaks"])
        for t in (30, 70, 140):
            res, _ = self.tick(fleet(), NOW + t, state, cfg=config("off"), set_nice=rec)
        self.assertEqual((rec.calls, res["lowered"], state["meter"]["streaks"]), ([], [], {}))

    def test_dry_run_reports_and_lowers_nothing(self):
        state = fresh_state()
        rec = Recorder()
        for t in (0, 30):
            self.tick(fleet(), NOW + t, state, set_nice=rec, dry=True)
        res, _ = self.tick(fleet(), NOW + 61, state, set_nice=rec, dry=True)
        self.assertEqual((rec.calls, res["lowered"], [e["pid"] for e in res["would_lower"]], res["today"]), ([], [], [102], 0))

    def test_a_process_already_at_nice_10_is_not_hot(self):
        state = fresh_state()
        rec = Recorder()
        for t in (0, 30):
            self.tick(fleet(), NOW + t, state, set_nice=rec, nice=10)
        res, _ = self.tick(fleet(), NOW + 61, state, set_nice=rec, nice=10)
        self.assertEqual((rec.calls, res["hot"]), ([], []))

    def test_eperm_is_logged_and_never_retried_for_that_pid(self):
        state = fresh_state()
        rec = Recorder({102: PermissionError(1, "Operation not permitted")})
        with mock.patch.object(cg.log, "error") as err:
            for t in (0, 30, 61, 90, 120, 150, 200):
                self.tick(fleet(), NOW + t, state, set_nice=rec)
        self.assertEqual(rec.calls, [102])
        self.assertEqual(len(err.mock_calls), 1)
        self.assertIn(102, state["meter"]["refused"])

    def test_a_pid_that_exited_is_skipped_quietly(self):
        state = fresh_state()
        rec = Recorder({102: ProcessLookupError(3, "No such process")})
        with mock.patch.object(cg.log, "error") as err:
            for t in (0, 30, 61):
                res, _ = self.tick(fleet(), NOW + t, state, set_nice=rec)
        self.assertEqual((res["lowered"], err.mock_calls, state["meter"]["refused"]), ([], [], []))

    def test_the_count_is_per_local_day(self):
        state = fresh_state()
        for t in (0, 30, 61):
            self.tick(fleet(), NOW + t, state)
        self.assertEqual(cg.meter.today_count(state["meter"], NOW + 61), 1)
        self.assertEqual(cg.meter.today_count(state["meter"], NOW + 86400 * 2), 0)


class Guards(GuardCase):
    def tick_hot(self, rows, ident=steady_identity, steps=(0, 30, 61), cfg=None):
        rec = Recorder()
        state = fresh_state()
        for t in steps:
            with mock.patch.object(cg.meter, "set_nice", rec), mock.patch.object(cg.meter, "current_nice", lambda pid: 0), \
                    mock.patch.object(cg.meter, "read_identity", ident):
                res = cg.meter.tick(rows, cfg or config(), state, NOW + t, ME, 10)
            state["meter"] = res["meter"]
        return rec, state

    def test_a_hot_j_app_or_system_process_is_never_reniced(self):
        rows = fleet() + [row(153, 151, 150.0, "vim", "vim big.txt"), row(154, 150, 160.0, "TermChild", "/usr/bin/yes"),
                          row(155, 1, 170.0, "kernelish", "/usr/libexec/hotd", 0), row(156, 1, 180.0, "sysd", "/System/Library/CoreServices/sysd")]
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"CPU_GUARD_HOME": home}), \
                mock.patch.object(cg.proctable, "read_sessions", lambda pids: {}), mock.patch.object(cg.proctable, "read_cwds_soft", lambda pids: {}):
            cg.meter.log.reset_logs()
            rec, _ = self.tick_hot(rows, steps=(0, 30, 61, 90, 120))
            text = ""
            for name in os.listdir(os.path.join(home, "logs")):
                with open(os.path.join(home, "logs", name)) as f:
                    text += f.read()
            cg.meter.log.reset_logs()
        self.assertEqual(rec.calls, [102], text)

    def test_the_log_names_who_and_why_for_renice_and_failure(self):
        with mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home}):
            rows = fleet() + [row(160, 100, HOT, "yes", "/usr/bin/yes")]
            rec = Recorder({160: PermissionError(1, "Operation not permitted")})
            state = fresh_state()
            with mock.patch.object(cg.proctable, "read_sessions", lambda pids: {100: "54a32719"}), \
                    mock.patch.object(cg.proctable, "read_cwds_soft", lambda pids: {100: "/Users/x/proj"}), \
                    mock.patch.object(cg.meter, "set_nice", rec), mock.patch.object(cg.meter, "current_nice", lambda pid: 0), \
                    mock.patch.object(cg.meter, "read_identity", steady_identity):
                for t in (0, 30, 61):
                    state["meter"] = cg.meter.tick(rows, config(), state, NOW + t, ME, 10)["meter"]
            text = ""
            for name in os.listdir(os.path.join(self.home, "logs")):
                with open(os.path.join(self.home, "logs", name)) as f:
                    text += f.read()
        lowered = [l for l in text.splitlines() if "lowered pid 102" in l]
        failed = [l for l in text.splitlines() if "could not lower pid 160" in l]
        self.assertEqual((len(lowered), len(failed)), (1, 1), text)
        for line in lowered + failed:
            for want in ("agent pid 100", "session 54a32719", "folder /Users/x/proj", "lane proj", "cores for 61s"):
                self.assertIn(want, line)

    def test_a_reused_pid_is_not_reniced_and_logs_the_skip(self):
        calls = []

        def ident(pid):
            calls.append(pid)
            return {"comm": "c%d" % pid, "start": "1.%06d" % (len(calls) if len(calls) > 3 else 1)}
        with mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home}):
            rec, _ = self.tick_hot(fleet(), ident=ident)
            text = open(os.path.join(self.home, "logs", "cpu-guard.log")).read()
        self.assertEqual(rec.calls, [])
        self.assertIn("skipped pid 102", text)

    def test_a_reused_pid_never_inherits_the_old_streak(self):
        gen = {"n": 1}
        state = fresh_state()
        rec = Recorder()
        for t, n in ((0, 1), (30, 1), (61, 2)):
            gen["n"] = n
            with mock.patch.object(cg.meter, "set_nice", rec), mock.patch.object(cg.meter, "current_nice", lambda pid: 0), \
                    mock.patch.object(cg.meter, "read_identity", lambda pid: {"comm": "pmset", "start": "%d.000000" % gen["n"]}):
                res = cg.meter.tick(fleet(), config(), state, NOW + t, ME, 10)
            state["meter"] = res["meter"]
        self.assertEqual((rec.calls, res["lowered"]), ([], []))
        self.assertEqual(list(state["meter"]["streaks"]), ["102:2.000000"])
        self.assertEqual(state["meter"]["streaks"]["102:2.000000"], NOW + 61)

    def test_an_approx_row_is_never_lowered(self):
        rows = [dict(r, approx=True) if r["pid"] == 102 else r for r in fleet()]
        rec, _ = self.tick_hot(rows, steps=(0, 30, 61, 90, 120))
        self.assertEqual(rec.calls, [])

    def test_a_process_whose_identity_is_gone_is_not_hot(self):
        rec, state = self.tick_hot(fleet(), ident=lambda pid: None, steps=(0, 30, 61))
        self.assertEqual((rec.calls, state["meter"]["streaks"]), ([], {}))


class UnreadableUsage(GuardCase):
    def test_an_odd_errno_skips_that_process_logs_it_and_carries_on(self):
        class Lib:
            def proc_pid_rusage(self, pid, flavor, buf):
                if pid == 7:
                    import ctypes
                    ctypes.set_errno(5)
                    return -1
                buf[2] = 1_000_000_000
                return 0
        with mock.patch.dict(os.environ, {"CPU_GUARD_HOME": self.home}), mock.patch.object(cg.proctable, "libproc", lambda: Lib()), \
                mock.patch.object(cg.proctable, "timebase", lambda: (1, 1)):
            out = cg.proctable.cpu_times([7, 8])
            text = open(os.path.join(self.home, "logs", "cpu-guard.log")).read()
        self.assertEqual(list(out), [8])
        self.assertIn("skipped pid 7", text)


class Measure(unittest.TestCase):
    def test_exact_deltas_for_own_processes_and_ps_for_the_rest(self):
        rows = [row(1, 0, 50.0, "a", "a"), row(2, 0, 70.0, "b", "b", 0)]
        reads = [{1: 10.0}, {1: 11.0}]
        clock = iter([0.0, 2.0])
        out = cg.meter.measure(rows, ME, read_times=lambda pids: reads.pop(0), sleep=lambda s: None, clock=lambda: next(clock))
        self.assertEqual([(r["cpu"], r["approx"]) for r in out], [(50.0, False), (70.0, True)])

    def test_an_unreadable_own_process_falls_back_to_ps_flagged_approx(self):
        out = cg.meter.measure([row(1, 0, 33.0, "a", "a")], ME, read_times=lambda pids: {}, sleep=lambda s: None)
        self.assertEqual((out[0]["cpu"], out[0]["approx"]), (33.0, True))


class Command(GuardCase):
    def fake(self, rows):
        ps = os.path.join(self.work, "ps.txt")
        with open(ps, "w") as f:
            f.write("\n".join("%d %d %.1f %d 10:00 %s\t%s" % (r["pid"], r["ppid"], r["cpu"], r["rss_kb"], r["name"], r["args"]) for r in rows))
        uids = os.path.join(self.work, "uids.txt")
        with open(uids, "w") as f:
            f.write("\n".join("%d %d" % (r["pid"], r["uid"]) for r in rows))
        return {"CPU_GUARD_FAKE_PS": ps, "CPU_GUARD_FAKE_UIDS": uids, "CPU_GUARD_FAKE_LSOF": os.path.join(self.work, "lsof.txt"),
                "CPU_GUARD_SESSION_DIRS": os.path.join(self.work, "none")}

    def uid_rows(self):
        return [dict(r, uid=os.getuid() if r["uid"] == ME else r["uid"]) for r in fleet()]

    def setUp(self):
        GuardCase.setUp(self)
        with open(os.path.join(self.work, "lsof.txt"), "w") as f:
            f.write("p100\nfcwd\nn%s\n" % self.work)

    def test_set_writes_the_knob_and_refuses_bad_values(self):
        self.assertEqual(self.cli("meter", "set", "--renice", "off", "--cores", "1.5", "--after", "30").returncode, 0)
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertEqual(json.load(f)["renice"], {"mode": "off", "cores": 1.5, "after_s": 30})
        self.assertEqual(self.cli("meter", "set", "--renice", "on").returncode, 0)
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertEqual(json.load(f)["renice"], {"mode": "on", "cores": 1.5, "after_s": 30})
        self.assertEqual(self.status()["renice"], "on")
        for bad in (["--renice", "maybe"], ["--cores", "0"], ["--cores", "x"], ["--after", "-1"], []):
            self.assertNotEqual(self.cli("meter", "set", *bad).returncode, 0, bad)

    def test_tick_json_has_the_classes_and_the_frozen_names(self):
        r = self.cli("meter", "tick", "--json", env=self.fake(self.uid_rows()))
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(set(d), {"at", "renice", "dry_run", "reniced_today", "lowered", "would_lower", "hot", "classes"})
        self.assertEqual((d["renice"], d["dry_run"], d["reniced_today"], d["lowered"]), ("on", False, 0, []))
        self.assertEqual(set(d["classes"]), {"in_line", "agents_outside", "agent_runtime", "j_apps", "system", "other", "idle"})
        self.assertEqual(d["classes"]["system"], 0.5)
        with open(os.path.join(self.home, "state.json")) as f:
            self.assertIsNotNone(json.load(f)["meter"]["at"])

    def test_dry_run_writes_nothing(self):
        r = self.cli("meter", "tick", "--json", "--dry-run", env=self.fake(self.uid_rows()))
        self.assertEqual((r.returncode, json.loads(r.stdout)["dry_run"]), (0, True))
        self.assertFalse(os.path.exists(os.path.join(self.home, "state.json")))

    def test_status_and_procs_json_carry_the_meter_fields(self):
        env = self.fake(self.uid_rows())
        self.cli("meter", "tick", "--json", env=env)
        s = self.status()
        self.assertEqual((s["renice"], s["reniced_today"]), ("on", 0))
        r = self.cli("procs", "--json", env=env)
        d = json.loads(r.stdout)
        self.assertEqual(d["schema"], 2)
        a = d["agents"][0]
        self.assertEqual((a["claude_pid"], a["hot_since"], a["reniced"]), (100, None, []))
        self.assertGreater(a["outside_cores"], 0.8)

    def test_a_failing_read_is_json_exit_0_and_logged(self):
        r = self.cli("meter", "tick", "--json", env={"CPU_GUARD_FAKE_PS": os.path.join(self.work, "nope.txt")})
        self.assertEqual(r.returncode, 0)
        self.assertIn("error", json.loads(r.stdout))
        self.assertIn("meter tick failed", self.log_text())

    def test_text_output(self):
        r = self.cli("meter", "tick", "--dry-run", env=self.fake(self.uid_rows()))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("agents_outside", r.stdout)


BUSY = "while :; do :; done"


class Adopted(unittest.TestCase):
    def row(self, pid, ppid, args, **kw):
        return dict({"pid": pid, "ppid": ppid, "name": args.split(" ")[0].rsplit("/", 1)[-1], "args": args, "uid": ME, "cpu": 100.0}, **kw)

    def test_an_orphan_and_its_children_go_to_the_agent_of_the_session_they_inherited(self):
        rows = [self.row(100, 1, "claude", sid="aaaa1111"), self.row(10, 1, "python3 build.py", env_sid="aaaa1111"),
                self.row(20, 1, "tmux new -d make", env_sid="aaaa1111"), self.row(21, 20, "-zsh"), self.row(22, 21, "clang -c a.c"),
                self.row(30, 1, "python3 mine.py"), self.row(31, 1, "python3 old.py", env_sid="dead0000")]
        cls, owner = cg.meter.classify(rows, ME, set())
        self.assertEqual([owner.get(p) for p in (10, 20, 21, 22)], [100, 100, 100, 100])
        self.assertEqual(cls[22], "agents_outside")
        self.assertEqual((owner.get(30), owner.get(31)), (None, None))

    def test_the_nearest_claude_above_beats_the_inherited_session(self):
        rows = [self.row(100, 1, "claude", sid="aaaa1111"), self.row(200, 1, "claude", sid="bbbb2222"),
                self.row(201, 200, "python3 x.py", env_sid="aaaa1111")]
        self.assertEqual(cg.meter.classify(rows, ME, set())[1][201], 200)

    def test_the_session_is_read_from_the_environment_not_the_arguments(self):
        head = (2).to_bytes(4, "little") + b"/usr/bin/x\0\0\0x\0CLAUDE_CODE_SESSION_ID=argument\0"
        self.assertIsNone(cg.proctable.session_in_procargs(head + b"HOME=/h\0"))
        self.assertEqual(cg.proctable.session_in_procargs(head + b"CLAUDE_CODE_SESSION_ID=feedc0de-1\0"), "feedc0de")


class OrphanedApps(unittest.TestCase):
    BREW_PYTHON = "/opt/homebrew/Cellar/python@3.15/3.15.3/Frameworks/Python.framework/Versions/3.15/Resources/Python.app/Contents/MacOS/Python"
    XCODE_PYTHON = "/Applications/Xcode.app/Contents/Developer/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python"
    ELECTRON_HELPER = "/Applications/Notes.app/Contents/Frameworks/Notes Helper.app/Contents/MacOS/Notes Helper"

    def classes(self, *extra):
        rows = [dict(r, sid="aaaa1111") if r["pid"] == 100 else r for r in fleet()]
        rows += [dict(row(pid, ppid, cpu, "p%d" % pid, args), env_sid="aaaa1111") for pid, ppid, cpu, args in extra]
        cls = classes_of(rows)
        return rows, cls

    def test_an_orphaned_app_that_inherited_a_session_stays_in_js_apps_with_its_helpers(self):
        rows, cls = self.classes((900, 1, 400.0, "/Applications/Notes.app/Contents/MacOS/Notes"),
                                 (901, 900, 5.0, "/usr/local/bin/helper"), (902, 1, 5.0, self.ELECTRON_HELPER))
        self.assertEqual([cls[p] for p in (900, 901, 902)], ["j_apps"] * 3)
        self.assertGreaterEqual(cg.meter.tally(rows, cls, 64)["j_apps"], 4.0)

    def test_an_orphaned_framework_python_or_script_argument_still_shows_under_its_agent(self):
        _, cls = self.classes((910, 1, 90.0, self.BREW_PYTHON + " job.py"), (911, 1, 90.0, self.XCODE_PYTHON + " job.py"),
                              (912, 1, 90.0, "/usr/bin/python3 /Applications/Notes.app/Contents/Resources/x.py"))
        self.assertEqual([cls[p] for p in (910, 911, 912)], ["agents_outside"] * 3)


class DisplayOnly(unittest.TestCase):
    def test_an_orphan_shown_under_an_agent_is_never_a_renice_candidate(self):
        def made(pid, ppid, args, cpu=400.0, **kw):
            return dict({"pid": pid, "ppid": ppid, "name": args.split(" ")[0].rsplit("/", 1)[-1], "args": args, "uid": ME, "cpu": cpu}, **kw)

        rows = [made(100, 1, "claude", 0.0, sid="aaaa1111"), made(101, 100, "python3 child.py"),
                made(10, 1, "python3 build.py", env_sid="aaaa1111"),
                made(20, 1, "/Applications/Notes.app/Contents/MacOS/Notes", env_sid="aaaa1111"), made(21, 20, "helper")]
        cls, owner = cg.meter.classify(rows, ME, set())
        self.assertEqual([owner.get(p) for p in (10, 20, 21)], [100, None, None])
        with mock.patch.object(cg.meter, "current_nice", lambda pid: 0):
            self.assertEqual(sorted(cg.meter.hot_rows(rows, cls, ME, set(), 0.8, set())), [101])


class Live(GuardCase):
    def test_a_childless_agent_still_gets_its_orphan(self):
        sessions = os.path.join(self.work, "sessions")
        os.makedirs(sessions)
        agent = self.spawn(["/bin/sh", "-c", "exec -a claude /bin/sleep 30"])
        with open(os.path.join(sessions, "%d.json" % agent.pid), "w") as f:
            json.dump({"sessionId": "feedc0de-0000"}, f)
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="feedc0de-0000")
        shell = self.spawn(["/bin/sh", "-c", '"$0" -c "import time; time.sleep(30)" >/dev/null 2>&1 & echo $!', sys.executable],
                           env=env, stdout=subprocess.PIPE, text=True)
        orphan = int(shell.stdout.readline())
        shell.wait(timeout=10)
        with mock.patch.dict(os.environ, {"CPU_GUARD_SESSION_DIRS": sessions}):
            time.sleep(0.5)
            rows = cg.meter.read_rows(os.getuid())
        self.assertEqual([r["pid"] for r in rows if r["ppid"] == agent.pid], [])
        self.assertEqual(cg.meter.classify(rows, os.getuid(), set())[1].get(orphan), agent.pid)

    def test_a_real_orphan_of_a_build_is_listed_under_its_agent(self):
        sessions = os.path.join(self.work, "sessions")
        os.makedirs(sessions)
        agent = self.spawn(["/bin/sh", "-c", "exec -a claude /bin/sh -c 'sleep 30; true'"])
        with open(os.path.join(sessions, "%d.json" % agent.pid), "w") as f:
            json.dump({"sessionId": "feedc0de-0000"}, f)
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="feedc0de-0000")
        shell = self.spawn(["/bin/sh", "-c", '"$0" -c "import time; time.sleep(30)" >/dev/null 2>&1 & echo $!', sys.executable],
                           env=env, stdout=subprocess.PIPE, text=True)
        orphan = int(shell.stdout.readline())
        shell.wait(timeout=10)
        before = os.environ.get("CPU_GUARD_SESSION_DIRS")
        os.environ["CPU_GUARD_SESSION_DIRS"] = sessions
        try:
            time.sleep(0.5)
            rows = cg.meter.read_rows(os.getuid())
        finally:
            if before is None:
                del os.environ["CPU_GUARD_SESSION_DIRS"]
            else:
                os.environ["CPU_GUARD_SESSION_DIRS"] = before
        self.assertEqual([r["ppid"] for r in rows if r["pid"] == orphan], [1])
        self.assertEqual(cg.meter.classify(rows, os.getuid(), set())[1].get(orphan), agent.pid)

    def spawn_agent(self):
        inner = "%s -c 'while True: pass'; true" % shlex.quote(sys.executable)
        return self.spawn(["/bin/sh", "-c", "exec -a claude /bin/sh -c %s" % shlex.quote(inner)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_the_agent_starts_from_a_python_path_with_a_space_and_an_apostrophe(self):
        d = os.path.join(self.work, "it's a dir")
        os.makedirs(d)
        link = os.path.join(d, "python3")
        os.symlink(sys.executable, link)
        with mock.patch.object(sys, "executable", link):
            p = self.spawn_agent()
        self.wait_until(lambda: len(self.tree_rows(p.pid)[0]) > 1)

    def test_the_cleanups_survive_a_group_that_refuses_the_signal(self):
        p = self.spawn_agent()
        self.wait_until(lambda: len(self.tree_rows(p.pid)[0]) > 1)
        with mock.patch.object(os, "killpg", side_effect=PermissionError(1, "Operation not permitted")):
            self.doCleanups()
        os.killpg(p.pid, signal.SIGKILL)
        self.assertIsNotNone(p.poll())

    def tree_rows(self, root_pid):
        mine = os.getuid()
        rows = cg.meter.read_rows(mine)
        keep, grew = {root_pid}, True
        while grew:
            grew = False
            for r in rows:
                if r["ppid"] in keep and r["pid"] not in keep:
                    keep.add(r["pid"])
                    grew = True
        return [r for r in rows if r["pid"] in keep], mine

    def test_a_busy_loop_under_a_claude_ancestor_reaches_nice_10_and_keeps_running(self):
        own = os.getpriority(os.PRIO_PROCESS, 0)
        p = self.spawn_agent()
        time.sleep(1.0)
        rows, mine = self.tree_rows(p.pid)
        busy = [r for r in rows if r["pid"] != p.pid]
        self.assertTrue(busy, rows)
        pid = busy[0]["pid"]
        state = fresh_state()
        cfg = config(cores=0.2, after=1)
        now = time.time()
        first = cg.meter.tick(rows, cfg, state, now, mine, 10)
        state["meter"] = first["meter"]
        self.assertEqual(first["lowered"], [])
        rows, mine = self.tree_rows(p.pid)
        second = cg.meter.tick(rows, cfg, state, now + 2, mine, 10)
        self.assertEqual([e["pid"] for e in second["lowered"]], [pid] if own < cg.meter.NICE else [])
        self.assertEqual(os.getpriority(os.PRIO_PROCESS, pid), max(own, cg.meter.NICE))
        self.assertEqual(os.getpriority(os.PRIO_PROCESS, p.pid), own)
        out = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        self.assertNotIn("T", out)
        self.assertIsNone(p.poll())

    def test_the_knob_off_changes_no_nice_value(self):
        p = self.spawn_agent()
        time.sleep(1.0)
        rows, mine = self.tree_rows(p.pid)
        pid = [r for r in rows if r["pid"] != p.pid][0]["pid"]
        before = os.getpriority(os.PRIO_PROCESS, pid)
        state = fresh_state()
        for dt in (0, 2, 4):
            res = cg.meter.tick(rows, config("off", after=1), state, time.time() + dt, mine, 10)
            state["meter"] = res["meter"]
        self.assertEqual(os.getpriority(os.PRIO_PROCESS, pid), before)

    def test_live_classes_sum_to_the_logical_cpus(self):
        mine = os.getuid()
        rows = cg.meter.read_rows(mine)
        cls, _ = cg.meter.classify(rows, mine, set())
        t = cg.meter.tally(rows, cls, cg.machine.logical_cpus())
        n = cg.machine.logical_cpus()
        self.assertLessEqual(abs(sum(t.values()) - n), 0.1 * n, t)


class RepeatedFailuresLogOnce(GuardCase):
    def gone(self):
        return {"CPU_GUARD_FAKE_PS": os.path.join(self.work, "nope.txt")}

    def test_the_same_ps_failure_is_one_line_across_many_reads(self):
        self.assertEqual(self.cli("run", "--lane", "K", "--", "true").returncode, 0)
        h = self.holder()
        self.assertEqual(self.cli("enter", "--lane", "K", "--holder", str(h.pid)).returncode, 0)
        for _ in range(3):
            self.assertEqual(self.cli("status", "--json", env=self.gone()).returncode, 0)
            for args in (("procs", "--json"), ("meter", "tick", "--json")):
                r = self.cli(*args, env=self.gone())
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("error", json.loads(r.stdout))
        log = self.log_text()
        for line in ("job CPU unread", "procs failed", "meter tick failed"):
            self.assertEqual(log.count(line), 1, line)

    def test_the_failure_logs_again_after_the_quiet_time(self):
        for _ in range(2):
            self.cli("procs", "--json", env=self.gone())
        stamp = os.path.join(self.home, "logs", ".failing-procs")
        old = time.time() - 301
        os.utime(stamp, (old, old))
        self.cli("procs", "--json", env=self.gone())
        self.assertEqual(self.log_text().count("procs failed"), 2)

    def test_an_lsof_timeout_keeps_the_snapshot_and_logs_once(self):
        rows = self.write("ps.txt", "100 1 50.0 1000 00:10 claude\\t/usr/local/bin/claude\n".replace("\\t", "\t"))
        late = subprocess.TimeoutExpired(["/usr/sbin/lsof"], 5)
        env = {"CPU_GUARD_HOME": self.home, "CPU_GUARD_FAKE_PS": rows, "CPU_GUARD_FAKE_UIDS": self.write("uids", "100 %d\n" % os.getuid()),
               "CPU_GUARD_SESSION_DIRS": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(cg.proctable.subprocess, "run", side_effect=late), \
                mock.patch.object(cg.machine, "logical_cpus", lambda: 10):
            for _ in range(3):
                got = cg.procs.collect_procs()
        self.assertEqual([(a["claude_pid"], a["folder"]) for a in got["agents"]], [(100, "")])
        self.assertEqual(self.log_text().count("could not read the folders"), 1)


if __name__ == "__main__":
    unittest.main()
