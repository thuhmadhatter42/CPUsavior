"""J's acceptance test (PLAN section 4.2): concurrent fake builds queue in order; nothing is ever signalled;
waiters cost no CPU. Fake builds are sleeps that append start/end marks, so order is read off the marks."""
import os
import re
import signal
import time
import unittest

import helpers
from helpers import GuardCase, CLI, PY

FAKE_BUILD = r"""#!/bin/sh
# fake-build NAME SECONDS EXITCODE : a build that is just a sleep, with marks.
trap 'echo "SIGNAL $1 got a signal" >> "$MARKS"' TERM INT HUP USR1 USR2
s=$(date +%s)
echo "start $1" >> "$MARKS"
sleep "$2"
rc=$?
e=$(date +%s)
echo "end $1 sleeprc=$rc elapsed=$((e-s)) want=$2" >> "$MARKS"
exit "$3"
"""


class Acceptance(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.marks = os.path.join(self.work, "marks.txt")
        open(self.marks, "w").close()
        self.build = self.write("fake-build", FAKE_BUILD, 0o755)
        self.env["MARKS"] = self.marks
        self.cli("pool", "set", "8")

    def launch(self, lane, name, secs, code, stagger=0.35):
        p = self.popen_cli("run", "--lane", lane, "--label", name, "--who", "acc12345", "--", self.build, name, str(secs), str(code))
        time.sleep(stagger)
        return p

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
        """Every fake build finished with its own exit code and its full duration; nobody got a signal."""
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
        """No process the guard knows about is ever stopped ('T' in ps state)."""
        bad = []
        for pid in pids:
            st = helpers.ps_field(pid, "stat")
            if st.startswith("T"):
                bad.append((pid, st))
        return bad

    # ------------------------------------------------------------------------------------------
    def test_three_builds_one_lane_run_one_at_a_time_in_arrival_order(self):
        self.cli("lane", "set", "L", "--cores", "4")
        a = self.launch("L", "A", 4, 11)
        b = self.launch("L", "B", 2, 12)
        c = self.launch("L", "C", 2, 13)
        self.wait_until(lambda: "start A" in self.marks_list())
        # while A runs, B and C are waiting: no CPU, never stopped
        self.wait_until(lambda: len(self.status()["queue"]) == 2)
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

        self.assert_untouched([(a, 11), (b, 12), (c, 13)], "ABC")
        marks = self.marks_list()
        self.assertEqual([m.split()[0] + " " + m.split()[1] for m in marks], ["start A", "end A", "start B", "end B", "start C", "end C"],
                         "one per lane: no overlap, arrival order")
        queued = self.queued_in_log()
        admits = self.admits_in_log()
        self.assertEqual([t for t, _ in admits], [t for t, _ in queued], "entry order = arrival order")
        self.assertEqual(self.status()["running"], [])

    def test_waiting_messages_name_the_place_in_line(self):
        self.cli("lane", "set", "L", "--cores", "4")
        a = self.launch("L", "A", 1, 0)
        b = self.launch("L", "B", 1, 0)
        c = self.launch("L", "C", 1, 0)
        ob, eb = b.communicate(timeout=30)
        oc, ec = c.communicate(timeout=30)
        a.communicate(timeout=30)
        self.assertIn("waiting for a CPU slot (1 ahead, lane L, 4 cores). You're in line; don't retry.", eb)
        self.assertIn("(2 ahead, lane L, 4 cores)", ec)
        self.assertIn("in — lane L, 4 cores, waited", ec)

    def test_across_lanes_priority_decides_and_cores_cap_the_pool(self):
        # pool 8. A and B take 4 each. D (low), A2 (normal, lane A) and C (high) queue in that arrival order.
        # When A ends, C goes first (priority beats arrival); A2 before D; D waits for cores.
        for name, cores, prio in (("A", 4, "normal"), ("B", 4, "normal"), ("C", 4, "high"), ("D", 2, "low")):
            self.cli("lane", "set", name, "--cores", str(cores), "--priority", prio)
        jobs = [self.launch("A", "A1", 2, 21), self.launch("B", "B1", 3, 22)]
        self.wait_until(lambda: "start B1" in self.marks_list())
        jobs += [self.launch("D", "D1", 1, 24), self.launch("A", "A2", 1, 25), self.launch("C", "C1", 1, 23)]
        stopped = []
        while any(j.poll() is None for j in jobs):
            stopped += self.sample_states([j.pid for j in jobs if j.poll() is None])
            time.sleep(0.2)
        self.assert_untouched(list(zip(jobs, (21, 22, 24, 25, 23))), ["A1", "B1", "D1", "A2", "C1"])
        self.assertEqual(stopped, [])
        self.assertEqual(self.starts(), ["A1", "B1", "C1", "A2", "D1"])
        # replay the marks: never more than 8 cores, never two jobs of one lane at once
        cores = {"A1": 4, "A2": 4, "B1": 4, "C1": 4, "D1": 2}
        lane = {"A1": "A", "A2": "A", "B1": "B", "C1": "C", "D1": "D"}
        live = set()
        for m in self.marks_list():
            kind, name = m.split()[:2]
            if kind == "start":
                live.add(name)
                self.assertLessEqual(sum(cores[n] for n in live), 8, "over the pool: %s" % sorted(live))
                self.assertEqual(len([n for n in live if lane[n] == lane[name]]), 1, "two jobs in one lane: %s" % sorted(live))
            elif kind == "end":
                live.discard(name)
        # the log names the same order
        names = {"t-1": "A1", "t-2": "B1", "t-3": "D1", "t-4": "A2", "t-5": "C1"}
        self.assertEqual([names[t] for t, _ in self.admits_in_log()], ["A1", "B1", "C1", "A2", "D1"])

    def test_nobody_jumps_ahead_of_a_head_that_does_not_fit(self):
        # pool 8. H holds 4. E needs 6 and arrives first; F needs 2 and would fit now, but waits behind E.
        for name, cores in (("H", 4), ("E", 6), ("F", 2)):
            self.cli("lane", "set", name, "--cores", str(cores))
        h = self.launch("H", "H1", 4, 31)
        self.wait_until(lambda: "start H1" in self.marks_list())
        e = self.launch("E", "E1", 1, 32)
        f = self.launch("F", "F1", 1, 33)
        time.sleep(1.0)
        self.assertEqual(self.starts(), ["H1"], "F jumped ahead of E")
        q = self.status()["queue"]
        self.assertEqual([(x["label"], x["blocked_by"]) for x in q], [("E1", "cores"), ("F1", "cores")])
        self.assert_untouched([(h, 31), (e, 32), (f, 33)], ["H1", "E1", "F1"])
        self.assertEqual(self.starts(), ["H1", "E1", "F1"])
        marks = self.marks_list()
        end_h = [i for i, m in enumerate(marks) if m.startswith("end H1")][0]
        self.assertGreater(marks.index("start E1"), end_h)

    def test_a_closed_door_holds_a_lane_and_opening_it_lets_the_job_in(self):
        self.cli("lane", "set", "Z", "--door", "closed")
        z = self.launch("Z", "Z1", 1, 0)
        other = self.launch("Y", "Y1", 1, 0)  # a different lane is not held up
        other.communicate(timeout=20)
        self.assertEqual(self.starts(), ["Y1"])
        self.assertEqual(self.status()["queue"][0]["blocked_by"], "door closed")
        self.cli("lane", "set", "Z", "--door", "open")
        z.communicate(timeout=20)
        self.assertEqual(self.starts(), ["Y1", "Z1"])

    def test_the_guard_never_sends_a_signal(self):
        """Source check: the only kill calls are kill -0 liveness probes and the forward-to-child handler."""
        with open(CLI) as f:
            src = f.read()
        calls = [l.strip() for l in src.splitlines() if re.search(r"os\.kill\(|\.send_signal\(|\.terminate\(|\.kill\(\)|killpg", l)]
        self.assertEqual(sorted(calls), sorted(["os.kill(int(pid), 0)", "child.send_signal(signum)"]), calls)


if __name__ == "__main__":
    unittest.main()
