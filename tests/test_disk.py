import json
import os
import random
import signal
import subprocess
import unittest
from unittest import mock

import helpers
from helpers import GuardCase

cg = helpers.load_cli_module()

SOFIA = "hw.logicalcpu=24,hw.memsize=68719476736"
MACBOOK = "hw.logicalcpu=10,hw.memsize=34359738368"
T0 = 1000 * 3600.0


def feed(rec, count, start, seconds, cpus=24, step=50):
    t = start
    while t < start + seconds:
        rec = cg.disk.judge(rec, count(t) if callable(count) else count, t, cpus)
        t += step
    return rec


def learned(normal=6, hours=7, cpus=24):
    return feed(None, normal, T0, hours * 3600, cpus), T0 + hours * 3600


def jammed(start):
    return feed(learned()[0], 54, start - 10, 10, step=5)


def job(n, lane, **extra):
    e = {"ticket": "t-%d" % n, "seq": n, "lane": lane, "who": "", "label": "", "holder": 4242, "waiter": 4243, "since": "x", "since_ts": T0}
    e.update(extra)
    return e


def running(entry, cores, at, **extra):
    run = {"ticket": entry["ticket"], "seq": entry["seq"], "lane": entry["lane"], "who": "", "label": entry["label"], "cores": cores, "pids": [4242], "since": "x", "since_ts": at}
    run.update(cg.admission.marks(entry))
    run.update(extra)
    return run


class Sim:
    def __init__(self, config, queue=(), busy=(), disk=None):
        self.config = config
        self.state = dict(cg.store.default_state(), queue=list(queue), running=list(busy), disk=disk)
        self.admitted = []

    def tick(self, now, waiting, idle=100.0):
        cpu = {"user": 100 - idle, "system": 0.0, "idle": idle, "window_s": 0.0}
        readings = {"cpu": cpu, "level": 1, "now": now, "tick": 1.0, "disk_waiting": waiting}
        self.state["cpu_idle"] = None
        if not self.state["queue"]:
            self.state["disk"] = cg.disk.judge(self.state["disk"], waiting, now, cg.machine.logical_cpus())
        for entry in cg.admission.service_order(self.config, self.state["queue"]):
            busy, blocker = bool(cg.admission.local_running(self.state)), cg.admission.disk_blocker(self.state, entry)
            d = cg.admission.decide(self.config, self.state, readings, entry["ticket"])
            held, shut = cg.disk.holding(self.state), cg.disk.shut(self.state)
            cg.admission.settle(self.state, d, now)
            if d.admit:
                cores = cg.admission.need(self.config, entry, d.view.pool)
                self.state["queue"].remove(entry)
                self.state["running"].append(running(entry, cores, now))
                self.state["last_admit_ts"] = now
                self.admitted.append({"ticket": d.admit, "at": now, "busy": busy, "blocker": blocker, "held": held, "shut": shut, "disk": entry.get("disk", False)})
                return d.admit
        return None

    def end(self, ticket):
        self.state["running"] = [r for r in self.state["running"] if r["ticket"] != ticket]

    def order(self):
        return [a["ticket"] for a in self.admitted]


class Machine(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"CPU_GUARD_FAKE_SYSCTL": SOFIA})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.config = dict(cg.store.default_config(), lanes={})


FIVE = [(255, 2, 14.2), (256, 2, 10.0), (257, 10, 7.9), (258, 8, 11.5), (259, 6, 3.4)]


class Jam(Machine):
    def replay(self, disk, after):
        sim = Sim(self.config, busy=[running(job(1, "Loops"), 2, T0 - 9000)], disk=disk)
        now = T0 + 100 * 3600
        for _ in range(3):
            sim.tick(now, 54)
            now += 5
        for n, cores, free in FIVE:
            sim.state["queue"].append(job(n, "lane-%d" % n, asked=cores))
            for _ in range(10):
                sim.tick(now, 54, 100.0 * (free + 2) / 24)
                now += 5
        during = sim.order()
        for _ in range(60):
            sim.tick(now, after)
            now += 5
        return during, sim.order()

    def test_the_jam_of_14_31_admits_nobody_and_all_go_in_order_once_it_falls(self):
        for disk, after in ((None, 20), (learned()[0], 6)):
            during, after_it = self.replay(disk, after)
            self.assertEqual(during, [])
            self.assertEqual(after_it, ["t-%d" % n for n, _, _ in FIVE])

    def test_a_job_is_let_in_after_ten_minutes_of_holding_and_the_next_ten_minutes_later(self):
        sim = Sim(self.config, [job(n, "l%d" % n, asked=2) for n in range(2, 7)], [running(job(1, "Loops"), 2, T0)], jammed(T0 + 7 * 3600))
        now = T0 + 7 * 3600
        since = sim.state["disk"]["since"]
        for _ in range(12 * 60):
            sim.tick(now, 54)
            now += 5
        times = [a["at"] for a in sim.admitted]
        self.assertEqual(sim.order(), ["t-2", "t-3", "t-4", "t-5", "t-6"])
        self.assertTrue(all(600 <= b - a < 620 for a, b in zip(times, times[1:])), times)
        self.assertGreaterEqual(times[0] - since, 600)

    def test_no_backfill_passes_the_head_while_the_timed_window_is_open(self):
        config = dict(self.config, backfill="easy")
        sim = Sim(config, [job(2, "big", asked=22), job(3, "small", asked=1)], [running(job(1, "Loops"), 30, T0)], jammed(T0 + 7 * 3600))
        now = T0 + 7 * 3600
        for _ in range(300):
            sim.tick(now, 54)
            now += 5
        self.assertEqual(sim.order(), [])
        sim.end("t-1")
        sim.state["running"].append(running(job(9, "x"), 2, T0))
        sim.tick(now, 54)
        self.assertEqual(sim.order(), ["t-2"])

    def test_with_nothing_of_ours_running_the_head_still_goes(self):
        sim = Sim(self.config, [job(2, "a")], disk=feed(None, 54, T0, 60))
        sim.tick(T0 + 60, 54)
        self.assertEqual(sim.order(), ["t-2"])

    def test_the_words(self):
        rec = dict(feed(None, 54, T0, 60), normal=19.0, limit=57.0)
        clock = cg.say.iso_of(rec["from"] + 600)[11:16]
        self.assertEqual(cg.say.wait_text("disk", 2, 9.0, 0.0, None, 1, 0.5, held=rec),
                         "disk: 54 programs waiting on disk, normal here 19, waits above 57, one job may go in from %s" % clock)
        self.assertIn("disk: ? programs", cg.say.wait_text("disk", 2, 9.0, 0.0, None, 1, 0.5, held=dict(rec, n=None)))
        self.assertEqual(cg.say.disk_job_text({"disk": True}, {"ticket": "t-12", "lane": "loops", "label": "recovery", "first": True}), "disk job: waits for t-12 loops (recovery, goes first)")
        self.assertEqual(cg.say.disk_job_text({"disk": True}, {"ticket": "t-12", "lane": "kitchen", "label": "x", "disk": True}), "disk job: waits for t-12 kitchen (also a disk job)")

    def test_one_log_line_per_change(self):
        rec = None
        with mock.patch.object(cg.disk.log, "info") as info:
            for i, count in enumerate([54] * 20 + [6] * 20):
                rec = cg.disk.judge(rec, count, T0 + i * 5, 24)
                cg.disk.tell(rec, T0 + i * 5)
        said = [c.args[0] for c in info.call_args_list]
        self.assertEqual([s.split(":")[0] for s in said], ["disk hold starts", "disk hold ends"])
        self.assertIn("54 programs waiting on disk, normal not learned yet, limit 48", said[0])

    def test_a_linked_mac_that_says_it_holds_takes_nothing_and_an_older_one_does(self):
        gate = {"start_fraction": 0.5, "ceiling_factor": 2.0, "load_limit": None, "memory_limit": "off", "memory_level": 1}
        peer = {"running": 1, "cores_in_use": 2, "pool": 22, "logical_cpus": 24, "cores_busy": 1.0, "cores_free": 20.0, "gate": gate}
        self.assertIsNone(cg.admission.peer_blocked_by(peer, 2))
        peer["gate"] = dict(gate, disk_holding=True)
        self.assertEqual(cg.admission.peer_blocked_by(peer, 2), "disk")
        status = {"version": "1", "logical_cpus": 24, "pool": 22, "cores_free": 20, "cores_busy": 1, "cores_in_use": 2, "running": [], "queue": [],
                  "mem_total_gb": 64, "mem_avail_gb": 30, "memory": {"level": 1}, "app": True, "disk_holding": True}
        for sent, got in ((status, True), (dict((k, v) for k, v in status.items() if k != "disk_holding"), False)):
            text = "@arch\nx86_64\n@os\n12.7\n@disk\nd 1 1 9000000 1%% /\n@status\n%s\n" % json.dumps(sent)
            self.assertEqual(cg.peers.parse("sofia", "h", text)[0]["gate"]["disk_holding"], got)


class Normal(Machine):
    def test_busy_but_fine_is_never_held(self):
        for rec, start in ((None, T0), learned()):
            rec = feed(rec, lambda t: 17 + int(t / 50) % 6, start, 3600)
            self.assertEqual((rec["holding"], rec["since"]), (False, None))

    def test_a_quiet_macbook_is_never_held(self):
        for rec, start in ((None, T0), learned(0, cpus=10), learned(1, cpus=10)):
            rec = feed(rec, lambda t: int(t / 50) % 4, start, 3600, cpus=10)
            self.assertFalse(rec["holding"])
        self.assertEqual((learned(0, cpus=10)[0]["limit"], learned(1, cpus=10)[0]["limit"], learned()[0]["limit"]), (24, 25, 36))

    def test_fewer_than_six_counted_hours_is_not_learned(self):
        rec = feed(None, 6, T0, 5 * 3600)
        self.assertEqual((rec["normal"], rec["limit"]), (None, 48))
        rec = feed(None, 6, T0, 6 * 3600)
        self.assertEqual((rec["normal"], rec["limit"]), (6, 36))

    def test_an_hour_counts_its_lowest_quarter_and_needs_three_samples(self):
        self.assertIsNone(cg.disk.figure([1, 2]))
        self.assertEqual(cg.disk.figure([54, 6, 50]), 6)
        self.assertEqual(cg.disk.figure(list(range(12))), 2)

    def test_one_spike_never_holds_and_the_second_high_reading_does(self):
        for rec, start in ((None, T0), learned()):
            rec = cg.disk.judge(rec, 200, start, 24)
            self.assertFalse(rec["holding"])
            rec = cg.disk.judge(rec, 6, start + 2, 24)
            self.assertFalse(rec["holding"])
            rec = cg.disk.judge(rec, 200, start + 90, 24)
            self.assertFalse(rec["holding"])
            self.assertTrue(cg.disk.judge(rec, 200, start + 92, 24)["holding"])

    def test_two_waiters_reading_the_same_moment_count_once(self):
        rec = cg.disk.judge(None, 200, T0, 24)
        self.assertFalse(cg.disk.judge(rec, 200, T0 + 0.1, 24)["holding"])

    def test_it_lets_go_below_four_fifths_of_the_limit_so_busy_but_fine_frees_the_line(self):
        rec, at = learned()
        rec = feed(rec, 54, at, 30, step=5)
        self.assertTrue(feed(rec, 30, at + 30, 30, step=5)["holding"])
        self.assertFalse(feed(rec, 22, at + 30, 80, step=5)["holding"])

    def test_a_swinging_count_does_not_flap(self):
        rng = random.Random(1)
        for name, count in (("37/27", lambda t: 37 if int(t / 2) % 2 else 27), ("20 to 50", lambda t: rng.randint(20, 50)), ("around 36", lambda t: max(0, int(rng.gauss(36, 6))))):
            rec, at = learned()
            changes, was = 0, False
            for i in range(43200):
                rec = cg.disk.judge(rec, count(at + i * 2), at + i * 2, 24)
                changes, was = changes + (rec["holding"] != was), rec["holding"]
            self.assertLess(changes, 100, name)

    def test_a_mac_quiet_at_night_is_not_held_by_day_after_a_spike(self):
        rec = None
        for day in range(7):
            rec = feed(rec, 1, T0 + day * 86400, 8 * 3600)
            rec = feed(rec, 22, T0 + day * 86400 + 8 * 3600, 16 * 3600)
        self.assertEqual((rec["normal"], rec["limit"]), (1, 36))
        at = T0 + 7 * 86400
        for busy in (22, 30):
            spiked = feed(rec, 50, at, 120, step=5)
            self.assertTrue(spiked["holding"])
            self.assertFalse(feed(spiked, busy, at + 120, 660, step=5)["holding"], busy)
            self.assertFalse(feed(rec, busy, at, 3600)["holding"], busy)

    def test_a_12_hour_jam_leaves_the_normal_and_still_holds(self):
        rec, at = learned()
        rec = feed(rec, 54, at, 12 * 3600)
        self.assertEqual((rec["normal"], rec["limit"], rec["holding"]), (6, 36, True))

    def test_five_hours_just_under_the_limit_do_not_move_the_normal(self):
        for hours in (6, 7 * 24):
            rec, at = learned(6, hours)
            rec = feed(rec, 29, at, 5 * 3600)
            self.assertEqual((rec["normal"], rec["holding"]), (6, False), hours)

    def test_a_long_climb_just_under_the_limit_cannot_teach_the_jam(self):
        rec, at = learned()
        for count in (22, 28, 29, 35):
            crept = feed(rec, count, at, 12 * 3600)
            self.assertEqual((crept["normal"], crept["limit"]), (6, 36), count)
            self.assertTrue(feed(crept, 54, at + 12 * 3600, 30, step=5)["holding"], count)

    def test_readings_minutes_apart_do_not_teach_the_jam(self):
        rec = None
        for minute in range(0, 12 * 60, 2):
            rec = cg.disk.judge(rec, 54, T0 + minute * 60, 24)
        self.assertEqual((rec["normal"], rec["limit"]), (None, 48))

    def test_a_jam_before_anything_is_learned_is_held_and_not_learned(self):
        rec = feed(None, 54, T0, 8 * 3600)
        self.assertEqual((rec["normal"], rec["limit"], rec["holding"]), (None, 48, True))
        rec = feed(rec, 6, T0 + 8 * 3600, 6 * 3600)
        self.assertEqual(rec["normal"], 6)

    def test_25_hours_unbroken_is_a_new_normal_and_the_hold_ends(self):
        rec, at = learned()
        rec = feed(rec, 54, at, 23 * 3600)
        self.assertEqual((rec["normal"], rec["holding"]), (6, True))
        rec = feed(rec, 54, at + 23 * 3600, 2 * 3600)
        self.assertEqual((rec["normal"], rec["limit"], rec["holding"]), (54, 162, False))

    def test_the_timed_admission_does_not_break_the_hold(self):
        rec = feed(None, 54, T0, 700)
        since = rec["since"]
        self.assertIsNotNone(cg.disk.let_in(rec, T0 + 700, "t-1", "a"))
        self.assertEqual((rec["since"], rec["shut"]), (since, True))

    def test_samples_only_while_jobs_run_with_gaps_of_a_night(self):
        rec = None
        for day in range(4):
            rec = feed(rec, 6, T0 + day * 86400, 2 * 3600)
        self.assertEqual((rec["normal"], rec["limit"]), (6, 36))

    def test_figures_older_than_seven_days_are_dropped(self):
        rec, at = learned(6, 8)
        rec = feed(rec, 2, at + 8 * 86400, 6 * 3600)
        self.assertEqual(rec["normal"], 2)

    def test_a_clock_going_back_never_holds_or_keeps_the_future(self):
        rec, at = learned()
        rec = feed(rec, 54, at, 60, step=5)
        back = at - 5 * 3600
        rec = cg.disk.judge(rec, 54, back, 24)
        self.assertFalse(rec["holding"])
        self.assertTrue(all(h[0] < back // 3600 for h in rec["hours"]))

    def test_an_unreadable_count_keeps_a_hold_for_a_minute_only_and_never_starts_one(self):
        self.assertFalse(cg.disk.judge(None, None, T0, 24)["holding"])
        self.assertFalse(cg.disk.judge(learned()[0], None, T0 + 7 * 3600, 24)["holding"])
        rec = feed(None, 54, T0, 100, step=5)
        since = rec["since"]
        for t in range(100, 155, 5):
            rec = cg.disk.judge(rec, None, T0 + t, 24)
            self.assertEqual((rec["holding"], rec["shut"], rec["since"]), (True, True, since), t)
        self.assertEqual(cg.disk.judge(rec, 54, T0 + 155, 24)["since"], since)
        gone = cg.disk.judge(rec, None, T0 + 156, 24)
        self.assertEqual((gone["holding"], gone["shut"]), (False, False))
        self.assertFalse(cg.disk.judge(rec, 54, T0 + 900, 24)["holding"])

    def test_ps_failures_and_the_fake_read_as_unknown(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("CPU_GUARD_FAKE_DISK_WAIT", None)
            rows = [{"state": x} for x in ("U", "U+", "Ss", "R")]
            with mock.patch.object(cg.proctable, "read_table", return_value=rows):
                self.assertEqual(cg.admission.read_processes(), (2, rows))
            for boom in (cg.errors.GuardError("ps did not answer"), OSError("no ps")):
                with mock.patch.object(cg.proctable, "read_table", side_effect=boom):
                    self.assertEqual(cg.admission.read_processes(), (None, None))
            os.environ["CPU_GUARD_FAKE_DISK_WAIT"] = "many"
            self.assertIsNone(cg.admission.read_processes()[0])
            os.environ["CPU_GUARD_FAKE_DISK_WAIT"] = "7"
            self.assertEqual(cg.disk.waiting(None), 7)

    def test_the_real_ps_answers(self):
        self.assertIn(os.getpid(), [r["pid"] for r in cg.proctable.read_table()])
        with mock.patch.object(cg.proctable.subprocess, "run", side_effect=subprocess.TimeoutExpired("ps", 2)):
            self.assertRaises(cg.errors.GuardError, cg.proctable.read_table)

    def test_state_files_old_new_and_corrupt(self):
        base = {"running": [], "queue": []}
        cg.store._check_state(dict(base))
        cg.store._check_state(dict(base, disk=None))
        cg.store._check_state(dict(base, disk=feed(None, 54, T0, 9000)))
        for bad in ("x", {"hours": [[1]]}, {"recent": [-1]}, {"limit": None}, {"shut": 1}):
            with self.assertRaises(ValueError, msg=bad):
                cg.store._check_state(dict(base, disk=bad))
        self.assertIsNone(cg.store.default_state()["disk"])


class Marks(Machine):
    def test_one_disk_job_at_a_time_and_others_pass_the_held_one(self):
        sim = Sim(self.config, [job(1, "a", disk=True), job(2, "b", disk=True), job(3, "c")])
        for i in range(5):
            sim.tick(T0 + i * 5, 0)
        self.assertEqual(sim.order(), ["t-1", "t-3"])
        place = cg.admission.line_place(self.config, sim.state, sim.state["queue"][0], 22)
        self.assertEqual((place["position"], place["wait"]["why"], place["wait"]["behind"]), (1, "disk job", None))
        sim.end("t-1")
        sim.tick(T0 + 60, 0)
        self.assertEqual(sim.order(), ["t-1", "t-3", "t-2"])

    def test_the_held_disk_job_does_not_count_as_ahead_of_a_later_one(self):
        sim = Sim(self.config, [job(2, "b", disk=True), job(3, "c")], [running(job(1, "a", disk=True), 2, T0)])
        self.assertEqual(cg.admission.line_place(self.config, sim.state, sim.state["queue"][1], 22)["position"], 1)

    def test_a_disk_job_waits_for_first_jobs_which_outrank_every_priority(self):
        self.config["lanes"] = {"hi": {"priority": "high"}, "lo": {"priority": "low"}}
        sim = Sim(self.config, [job(1, "hi", disk=True), job(2, "lo", first=True), job(3, "lo", first=True)])
        self.assertEqual([e["ticket"] for e in cg.admission.service_order(self.config, sim.state["queue"])], ["t-2", "t-3", "t-1"])
        for i in range(5):
            sim.tick(T0 + i * 5, 0)
        self.assertEqual(sim.order(), ["t-2", "t-3"])
        sim.end("t-2")
        sim.tick(T0 + 60, 0)
        self.assertEqual(sim.order(), ["t-2", "t-3"])
        sim.end("t-3")
        sim.tick(T0 + 70, 0)
        self.assertEqual(sim.order(), ["t-2", "t-3", "t-1"])

    def test_a_first_job_waits_for_a_running_disk_job_and_the_line_passes_it(self):
        sim = Sim(self.config, [job(2, "rec", first=True), job(3, "c")], [running(job(1, "a", disk=True), 2, T0)])
        place = cg.admission.line_place(self.config, sim.state, sim.state["queue"][0], 22)
        self.assertEqual((place["wait"]["why"], place["wait"]["reason"]), ("disk job", "goes first once disk job t-1 a ends"))
        for i in range(5):
            sim.tick(T0 + i * 5, 0)
        self.assertEqual(sim.order(), ["t-3"])
        sim.state["queue"].append(job(4, "d", disk=True))
        sim.end("t-1")
        for i in range(5):
            sim.tick(T0 + 60 + i * 5, 0)
        self.assertEqual(sim.order(), ["t-3", "t-2"])

    def test_a_marked_job_started_inside_the_first_job_does_not_wait_for_it(self):
        first = running(job(1, "rec", first=True), 2, T0, pids=[77])
        state = {"running": [first]}
        self.assertEqual(cg.admission.turned_away(self.config, state, job(2, "a", disk=True, parents=[80, 90])), "disk job")
        self.assertIsNone(cg.admission.turned_away(self.config, state, job(2, "a", disk=True, parents=[80, 77])))
        state["running"].append(running(job(3, "b", disk=True), 2, T0, pids=[78]))
        self.assertEqual(cg.admission.turned_away(self.config, state, job(2, "a", disk=True, parents=[80, 77])), "disk job")

    def test_ancestors(self):
        up = cg.proctable.ancestors(os.getpid())
        self.assertEqual(up[0], os.getppid())
        self.assertNotIn(1, up)
        self.assertEqual(cg.proctable.ancestors(2 ** 30), [])

    def test_backfill_goes_on_past_a_held_disk_job(self):
        sim = Sim(self.config, [job(2, "d", disk=True), job(3, "big", asked=22), job(4, "s", asked=1)],
                  [running(job(1, "first", first=True), 40, T0 - 9000)])
        for i in range(5):
            sim.tick(T0 + i * 5, 0, 50.0)
        self.assertEqual(sim.order(), ["t-4"])

    def test_the_shortcut_cannot_see_a_blocker(self):
        remote = running(job(1, "a", first=True, disk=True), 0, T0, remote={"cores": 2})
        self.assertIsNone(cg.admission.disk_blocker({"running": [remote]}, job(2, "b", disk=True)))
        self.assertIsNone(cg.admission.blocked_by(self.config, {"running": [remote]}, job(2, "b", disk=True), 22))

    def test_marked_jobs_never_go_to_a_linked_mac(self):
        config = dict(self.config, links={"sofia": {"host": "h"}})
        for mark in ("disk", "first"):
            a = cg.offload.assess(config, "L", ["make", "check"], helpers.ROOT, "yes", [], {mark: True})
            self.assertEqual((a["route"], a["offload"]), ("local", "a --%s job stays on this Mac, where its disks and its line are" % mark))

    def test_2000_seeded_mixes(self):
        for seed in range(2000):
            rng = random.Random(seed)
            jobs = [job(n, rng.choice("abc"), asked=rng.choice((1, 2, 8)), **dict((m, True) for m in ("disk", "first") if rng.random() < 0.3))
                    for n in range(1, rng.randint(3, 6))]
            sim = Sim(self.config)
            arrive = sorted((rng.randrange(0, 40), e["seq"], e) for e in jobs)
            ends, now, level = {}, T0, 0
            for step in range(2000):
                while arrive and arrive[0][0] <= step:
                    sim.state["queue"].append(arrive.pop(0)[2])
                if rng.random() < 0.03:
                    level = rng.choice((0, 6, 20, 54, 90, None))
                if step > 600:
                    level = 0
                got = sim.tick(now, level)
                if got:
                    ends[got] = step + rng.randint(1, 60)
                for ticket, end in list(ends.items()):
                    if end <= step:
                        sim.end(ticket)
                        del ends[ticket]
                now += 20
                if rng.random() < 0.01:
                    now += rng.choice((-7200, -90, 90, 7200))
                if not arrive and not sim.state["queue"] and not ends:
                    break
            self.assertEqual(sorted(sim.order()), sorted(e["ticket"] for e in jobs), seed)
            for a in sim.admitted:
                self.assertIsNone(a["blocker"], seed)
                if a["held"] and a["busy"]:
                    self.assertFalse(a["shut"], seed)


class CommandLine(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.count = self.write("waiting", "0")
        self.env["CPU_GUARD_FAKE_DISK_WAIT"] = "@" + self.count
        self.env["CPU_GUARD_FAKE_SYSCTL"] = MACBOOK

    def enter(self, lane, *extra):
        holder = self.holder()
        return holder, self.popen_cli("enter", "--lane", lane, "--holder", str(holder.pid), "--cores", "1", *extra)

    def test_a_waiter_is_held_by_the_disk_and_let_in_when_it_clears(self):
        self.env["CPU_GUARD_DISK_CALM"] = "1"
        self.enter("a")[1].communicate(timeout=30)
        self.write("waiting", "90")
        self.wait_until(lambda: self.status()["disk_holding"])
        _, waiter = self.enter("b")
        self.wait_until(lambda: [q for q in self.status()["queue"] if q["blocked_by"] == "disk"])
        s = self.status()
        self.assertEqual((s["disk_waiting"], s["disk_normal"], s["disk_limit"], s["disk_holding"]), (90, None, 20, True))
        self.assertTrue(s["disk_opens_at"])
        self.assertIn("disk: 90 programs waiting on disk · normal not learned yet · waits above 20 · holding", self.cli("status").stdout)
        self.write("waiting", "0")
        out, err = waiter.communicate(timeout=30)
        self.assertIn("CPU_GUARD_TICKET", out)
        self.assertIn("disk: 90 programs", err)
        log = self.log_text()
        self.assertEqual((log.count("disk hold starts:"), log.count("disk hold ends:")), (1, 1))
        self.assertRegex(log, r"admit t-2 .* disk=0/20")

    def test_a_first_job_killed_frees_the_disk_job(self):
        first, p = self.enter("loops", "--first", "--label", "recovery")
        p.communicate(timeout=30)
        _, waiter = self.enter("kitchen", "--disk")
        self.wait_until(lambda: self.status()["queue"])
        self.assertEqual(self.status()["queue"][0]["reason"], "disk job: waits for t-1 loops (recovery, goes first)")
        _, plain = self.enter("plain")
        self.assertIn("CPU_GUARD_TICKET", plain.communicate(timeout=30)[0])
        first.send_signal(signal.SIGKILL)
        first.wait()
        self.assertIn("CPU_GUARD_TICKET", waiter.communicate(timeout=30)[0])

    def test_adopt_first_holds_disk_jobs(self):
        recovery = self.holder()
        self.assertEqual(self.cli("adopt", str(recovery.pid), "--lane", "loops", "--first").returncode, 0)
        _, waiter = self.enter("kitchen", "--disk")
        self.wait_until(lambda: self.status()["queue"])
        self.assertEqual(self.status()["queue"][0]["blocked_by"], "disk job")
        recovery.send_signal(signal.SIGKILL)
        recovery.wait()
        self.assertIn("CPU_GUARD_TICKET", waiter.communicate(timeout=30)[0])

    def test_a_disk_job_inside_an_adopted_recovery_runs(self):
        self.assertEqual(self.cli("adopt", str(os.getpid()), "--lane", "loops", "--first").returncode, 0)
        r = self.cli("run", "--lane", "loops", "--disk", "--", "/bin/echo", "inside", timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, "inside\n"), r.stderr)
        self.cli("leave", "--ticket", "t-1")

    def test_an_unreadable_count_is_logged_once_over_many_calls(self):
        for _ in range(3):
            self.cli("status", env={"CPU_GUARD_FAKE_DISK_WAIT": "abc"})
        self.assertEqual(self.log_text().count("disk wait reading unreadable"), 1)

    def test_a_reading_that_works_again_is_logged_once(self):
        with mock.patch.dict(os.environ, self.env), mock.patch.object(cg.log, "info") as info:
            cg.log.failing("unreadable-x", "x")
            cg.log.recovered("unreadable-x", "x works again")
            self.assertEqual(info.call_count, 0)
            stamp = os.path.join(self.home, "logs", ".failing-unreadable-x")
            os.utime(stamp, (1, 1))
            cg.log.recovered("unreadable-x", "x works again")
            cg.log.recovered("unreadable-x", "x works again")
        self.assertEqual([c.args[0] for c in info.call_args_list], ["x works again"])

    def test_run_keeps_both_flags_on_the_job(self):
        p = self.popen_cli("run", "--lane", "a", "--disk", "--first", "--", "/bin/cat", stdin=subprocess.PIPE)
        self.wait_until(lambda: self.status()["running"])
        with open(os.path.join(self.home, "state.json")) as f:
            entry = json.load(f)["running"][0]
        self.assertEqual((entry["disk"], entry["first"]), (True, True))
        p.communicate("", timeout=30)

    def test_the_resume_path_keeps_both_flags(self):
        holder = self.holder()
        seen = {}
        real = cg.slots.running_entry

        def spy(*a, **k):
            seen.update(k["marks"])
            return real(*a, **k)

        with mock.patch.dict(os.environ, self.env), mock.patch.object(cg.slots, "running_entry", spy), mock.patch.object(cg.keeper, "launch", lambda r: r), \
                mock.patch.object(cg.say, "tell", lambda m: None):
            entry = job(1, "a", holder=holder.pid, waiter=os.getpid(), disk=True, first=True)
            with open(os.path.join(self.home, "state.json"), "w") as f:
                json.dump(dict(cg.store.default_state(), seq=1, queue=[entry]), f)
            cg.slots.acquire("a", "", "", holder.pid, resume="t-1")
        self.assertEqual(seen, {"disk": True, "first": True})

    def test_status_never_promises_a_time_that_has_passed(self):
        s = {"disk_waiting": 54, "disk_normal": 6, "disk_limit": 30, "disk_holding": True, "disk_opens_at": "2020-01-01T10:00:00-08:00"}
        self.assertEqual(cg.status.disk_line(s), "disk: 54 programs waiting on disk · normal 6 · waits above 30 · holding, one job may go in now")

    def test_help(self):
        for command in ("run", "enter"):
            out = self.cli(command, "--help").stdout
            self.assertIn("--disk", out)
            self.assertIn("--first", out)
        out = self.cli("adopt", "--help").stdout
        self.assertIn("--first", out)
        self.assertNotIn("--disk", out)


if __name__ == "__main__":
    unittest.main()
