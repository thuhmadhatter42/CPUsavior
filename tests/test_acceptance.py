import ast
import os
import re
import signal
import subprocess
import time
import unittest

import helpers
from helpers import GuardCase, CLI, PY, ROOT

FAKE_BUILD = r"""#!/bin/sh
trap 'echo "SIGNAL $1 got a signal" >> "$MARKS"' TERM INT HUP USR1 USR2
echo "start $1" >> "$MARKS"
while [ -e "$MARKS.hold.$1" ]; do sleep 0.05; done
s=$(date +%s)
sleep "$2"
rc=$?
e=$(date +%s)
echo "end $1 sleeprc=$rc elapsed=$((e-s)) want=$2" >> "$MARKS"
exit "$3"
"""


SIGNAL_NAMES = ("kill", "killpg", "send_signal", "terminate", "pidfd_send_signal", "raise_signal")


def signal_calls():
    lib = os.path.join(ROOT, "lib", "cpuguard")
    paths = [(CLI, "bin/cpu-guard")]
    for folder, _, files in os.walk(lib):
        paths.extend((os.path.join(folder, f), os.path.relpath(os.path.join(folder, f), lib)) for f in files if f.endswith(".py"))
    found = []

    def walk(node, name, inside, calls):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inside = node.name
        if isinstance(node, ast.Call):
            calls[id(node.func)] = node
        word = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if word in SIGNAL_NAMES:
            found.append((name, inside, ast.unparse(calls.get(id(node), node))))
        if isinstance(node, ast.ImportFrom):
            found.extend((name, inside, "from %s import %s" % (node.module, a.name)) for a in node.names if a.name in SIGNAL_NAMES)
        for child in ast.iter_child_nodes(node):
            walk(child, name, inside, calls)

    for path, name in paths:
        with open(path) as f:
            walk(ast.parse(f.read()), name, "", {})
    return found


class Acceptance(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.marks = os.path.join(self.work, "marks.txt")
        open(self.marks, "w").close()
        self.build = self.write("fake-build", FAKE_BUILD, 0o755)
        self.env["MARKS"] = self.marks
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        self.cli("pool", "set", "8")

    def busy_mac(self):
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"

    def launch(self, lane, name, secs, code, hold=False, told=False):
        if hold:
            open(self.hold_path(name), "w").close()
        f = open(self.told_path(name), "w") if told else None
        try:
            p = self.popen_cli("run", "--lane", lane, "--label", name, "--who", "acc12345", "--", self.build, name, str(secs), str(code),
                               stderr=f or subprocess.PIPE)
        finally:
            if f:
                f.close()
        self.wait_until(lambda: str(p.pid) in self.queued_holders())
        return p

    def hold_path(self, name):
        return "%s.hold.%s" % (self.marks, name)

    def release(self, name):
        os.remove(self.hold_path(name))

    def told_path(self, name):
        return os.path.join(self.work, "told-%s.txt" % name)

    def told(self, name):
        with open(self.told_path(name)) as f:
            return f.read()

    def queued_holders(self):
        return re.findall(r"queued t-\d+ .* holder=(\d+)", self.log_text())

    def marks_list(self):
        with open(self.marks) as f:
            return [l.strip() for l in f if l.strip()]

    def starts(self):
        return [m.split()[1] for m in self.marks_list() if m.startswith("start ")]

    def admits_in_log(self):
        return re.findall(r"admit (t-\d+) lane=(\S+)", self.log_text())

    def queued_in_log(self):
        return re.findall(r"queued (t-\d+) lane=(\S+)", self.log_text())

    def assert_untouched(self, procs_codes, names):
        for p, code in procs_codes:
            p.communicate(timeout=30)
            self.assertEqual(p.returncode, code, "exit code must pass through")
        marks = self.marks_list()
        self.assertEqual([m for m in marks if m.startswith("SIGNAL")], [], "a build received a signal")
        for n in names:
            end = [m for m in marks if m.startswith("end %s " % n)]
            self.assertEqual(len(end), 1, marks)
            kv = dict(x.split("=") for x in end[0].split()[2:])
            self.assertEqual(kv["sleeprc"], "0", "the sleep was cut short")
            self.assertGreaterEqual(int(kv["elapsed"]), int(kv["want"]), "build did not get its full duration")

    def sample_states(self, pids):
        bad = []
        for pid in pids:
            st = helpers.ps_field(pid, "stat")
            if st.startswith("T"):
                bad.append((pid, st))
        return bad

    def test_on_a_busy_mac_three_builds_run_one_at_a_time_in_arrival_order(self):
        self.busy_mac()
        self.cli("lane", "set", "L", "--cores", "4")
        a = self.launch("L", "A", 1, 11, hold=True)
        b = self.launch("L", "B", 2, 12)
        c = self.launch("L", "C", 2, 13)
        self.wait_until(lambda: "start A" in self.marks_list())
        self.assertEqual(len(self.status()["queue"]), 2)
        self.assertEqual(self.status()["running"][0]["label"], "A")
        self.assertEqual([q["label"] for q in self.status()["queue"]], ["B", "C"])
        time.sleep(0.3)
        cpu1 = [helpers.cpu_seconds(p.pid) for p in (b, c)]
        t1 = time.time()
        stopped = []
        while time.time() - t1 < 1.0:
            stopped += self.sample_states([p.pid for p in (a, b, c)])
            time.sleep(0.2)
        cpu2 = [helpers.cpu_seconds(p.pid) for p in (b, c)]
        dt = time.time() - t1
        for before, after in zip(cpu1, cpu2):
            self.assertLessEqual((after - before) / dt, 0.05, "a waiter used %.1f%% CPU" % (100 * (after - before) / dt))
        for p in (b, c):
            pct = float(helpers.ps_field(p.pid, "%cpu") or 0)
            self.assertLess(pct, 10.0, "ps %%cpu of a waiter = %s" % pct)
        self.assertEqual(stopped, [], "something was SIGSTOPped")
        self.release("A")
        self.assert_untouched([(a, 11), (b, 12), (c, 13)], "ABC")
        marks = self.marks_list()
        self.assertEqual([m.split()[0] + " " + m.split()[1] for m in marks], ["start A", "end A", "start B", "end B", "start C", "end C"],
                         "busy Mac: no overlap, arrival order")
        queued = self.queued_in_log()
        admits = self.admits_in_log()
        self.assertEqual([t for t, _ in admits], [t for t, _ in queued], "entry order = arrival order")
        self.assertEqual(self.status()["running"], [])

    def test_waiting_messages_name_the_place_in_line(self):
        self.busy_mac()
        self.cli("lane", "set", "L", "--cores", "4")
        a = self.launch("L", "A", 1, 0, hold=True)
        b = self.launch("L", "B", 1, 0, told=True)
        c = self.launch("L", "C", 1, 0, told=True)
        for name in ("B", "C"):
            self.wait_until(lambda: "in line for" in self.told(name))
        self.release("A")
        for p in (a, b, c):
            p.communicate(timeout=30)
        eb, ec = self.told("B"), self.told("C")
        self.assertIn("CPU Savior: you're #1 in line for 4 cores (nobody ahead); 0.0 free now. t-2, lane L. You're in line; don't retry.", eb)
        self.assertIn("CPU Savior: you're #2 in line for 4 cores (1 job ahead: t-2 L); 0.0 free now. t-3, lane L.", ec)
        self.assertIn("CPU Savior: you're #1 in line for 4 cores (nobody ahead)", ec)
        self.assertIn("CPU Savior: you're in — t-3, lane L, 4 cores, waited", ec)

    def test_across_lanes_priority_decides_and_the_ceiling_caps_the_booking(self):
        for name, cores, prio in (("A", 4, "normal"), ("B", 4, "normal"), ("C", 4, "high"), ("D", 2, "low")):
            self.cli("lane", "set", name, "--cores", str(cores), "--priority", prio)
        jobs = [self.launch("A", "A1", 1, 21, hold=True)]
        self.wait_until(lambda: "start A1" in self.marks_list())
        jobs.append(self.launch("B", "B1", 1, 22, hold=True))
        self.wait_until(lambda: "start B1" in self.marks_list())
        jobs += [self.launch("D", "D1", 1, 24), self.launch("A", "A2", 1, 25), self.launch("C", "C1", 1, 23)]
        self.release("A1")
        held_b = True
        stopped = []
        while any(j.poll() is None for j in jobs):
            stopped += self.sample_states([j.pid for j in jobs if j.poll() is None])
            if held_b and "start A2" in self.marks_list():
                self.release("B1")
                held_b = False
            time.sleep(0.2)
        self.assert_untouched(list(zip(jobs, (21, 22, 24, 25, 23))), ["A1", "B1", "D1", "A2", "C1"])
        self.assertEqual(stopped, [])
        self.assertEqual(self.starts(), ["A1", "B1", "C1", "A2", "D1"])
        cores = {"A1": 4, "A2": 4, "B1": 4, "C1": 4, "D1": 2}
        live = set()
        for m in self.marks_list():
            kind, name = m.split()[:2]
            if kind == "start":
                live.add(name)
                self.assertLessEqual(sum(cores[n] for n in live), 10, "more booked than the Mac has: %s" % sorted(live))
            elif kind == "end":
                live.discard(name)
        names = {"t-1": "A1", "t-2": "B1", "t-3": "D1", "t-4": "A2", "t-5": "C1"}
        self.assertEqual([names[t] for t, _ in self.admits_in_log()], ["A1", "B1", "C1", "A2", "D1"])

    def test_nobody_jumps_ahead_of_a_head_that_does_not_fit(self):
        self.busy_mac()
        for name, cores in (("H", 4), ("E", 6), ("F", 2)):
            self.cli("lane", "set", name, "--cores", str(cores))
        h = self.launch("H", "H1", 1, 31, hold=True)
        self.wait_until(lambda: "start H1" in self.marks_list())
        e = self.launch("E", "E1", 1, 32)
        f = self.launch("F", "F1", 1, 33, told=True)
        self.wait_until(lambda: "in line for" in self.told("F1"))
        self.assertEqual(self.starts(), ["H1"], "F jumped ahead of E")
        q = self.status()["queue"]
        self.assertEqual([(x["label"], x["blocked_by"]) for x in q], [("E1", "cores"), ("F1", "cores")])
        self.release("H1")
        self.assert_untouched([(h, 31), (e, 32), (f, 33)], ["H1", "E1", "F1"])
        self.assertEqual([t for t, _ in self.admits_in_log()], ["t-1", "t-2", "t-3"])
        marks = self.marks_list()
        end_h = [i for i, m in enumerate(marks) if m.startswith("end H1")][0]
        self.assertGreater(marks.index("start E1"), end_h)

    def test_a_closed_door_holds_a_lane_and_opening_it_lets_the_job_in(self):
        self.cli("lane", "set", "Z", "--door", "closed")
        z = self.launch("Z", "Z1", 1, 0)
        other = self.launch("Y", "Y1", 1, 0)
        other.communicate(timeout=20)
        self.assertEqual(self.starts(), ["Y1"])
        self.assertEqual(self.status()["queue"][0]["blocked_by"], "door closed")
        self.cli("lane", "set", "Z", "--door", "open")
        z.communicate(timeout=20)
        self.assertEqual(self.starts(), ["Y1", "Z1"])

    def test_two_jobs_from_one_lane_run_together_when_the_cpu_is_free(self):
        self.cli("lane", "set", "L", "--cores", "3")
        a = self.launch("L", "A", 1, 0, hold=True)
        self.wait_until(lambda: "start A" in self.marks_list())
        b = self.launch("L", "B", 1, 0, hold=True)
        self.wait_until(lambda: "start B" in self.marks_list())
        s = self.status()
        self.assertEqual(([r["lane"] for r in s["running"]], s["queue"]), (["L", "L"], []))
        self.release("A")
        self.release("B")
        self.assert_untouched([(a, 0), (b, 0)], ["A", "B"])

    def test_a_job_asks_for_its_own_cores_and_hears_its_place(self):
        self.busy_mac()
        a = self.launch("L", "A", 1, 0, hold=True)
        self.wait_until(lambda: "start A" in self.marks_list())
        f = open(self.told_path("B"), "w")
        b = self.popen_cli("run", "--lane", "K", "--cores", "2", "--label", "B", "--", self.build, "B", "1", "0", stderr=f)
        f.close()
        self.wait_until(lambda: "#1 in line" in self.told("B"))
        self.assertEqual(self.status()["queue"][0]["needs"], 2)
        self.assertIn("CPU Savior: you're #1 in line for 2 cores (nobody ahead); 0.0 free now. t-2, lane K.", self.told("B"))
        self.release("A")
        self.assert_untouched([(a, 0), (b, 0)], ["A", "B"])
        self.assertIn("CPU Savior: you're in — t-2, lane K, 2 cores, waited", self.told("B"))
        self.assertIn("admit t-2 lane=K cores=2", self.log_text())

    def test_the_guard_never_sends_a_signal(self):
        allowed = [("cmd/run.py", "forward", "child.send_signal(signum)"),
                   ("transport.py", "interrupt", "child.send_signal(signum)"),
                   ("transport.py", "ssh_capture", "hung_probe.kill()")]
        self.assertEqual(sorted(signal_calls()), allowed)


if __name__ == "__main__":
    unittest.main()
