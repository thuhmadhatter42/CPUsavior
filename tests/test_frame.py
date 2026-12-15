import json
import os
import time
import unittest

import helpers
from helpers import GuardCase, ROOT, validate

cg = helpers.load_cli_module()


def doc(name):
    with open(os.path.join(ROOT, "docs", name)) as f:
        return json.load(f)


def run_entry(**extra):
    base = {"ticket": "t-1", "seq": 1, "lane": "L", "who": "", "label": "", "cores": 2, "pids": [4242],
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


def queue_entry(**extra):
    base = {"ticket": "t-2", "seq": 2, "lane": "L", "who": "", "label": "", "holder": 4242, "waiter": 4243,
            "since": "2026-12-14T17:00:00-08:00", "since_ts": 1.0}
    base.update(extra)
    return base


class OptionalFields(unittest.TestCase):
    def accepted(self, check, **fields):
        self.assertEqual(check(fields), fields)

    def refused(self, check, **fields):
        with self.assertRaises(ValueError):
            check(fields)

    def test_the_defaults_carry_every_new_config_field(self):
        c = cg.store.default_config()
        self.assertEqual((c["mem_reserve_gb"], c["backfill"], c["links"]), (None, "safe", {}))
        self.assertEqual(c["link"], {"enabled": True, "default": True, "cap_pct": 75})
        self.assertEqual(c["renice"], {"mode": "on", "cores": 0.8, "after_s": 60})
        self.assertEqual(cg.store._check_config(c), c)

    def test_the_defaults_carry_every_new_state_field(self):
        s = cg.store.default_state()
        self.assertEqual((s["mem_avail"], s["backfill_delay"], s["meter"]), (None, None, {"streaks": {}, "reniced": []}))
        self.assertEqual(cg.store._check_state(s), s)

    def test_config_accepts_every_new_field(self):
        full = {"mem_reserve_gb": 8.0, "backfill": "easy", "renice": {"mode": "off", "cores": 1.5, "after_s": 30},
                "links": {"sofia": {"host": "js-mac-pro", "enabled": True, "offer": "tests"}},
                "link": {"enabled": False, "default": True, "cap_pct": 50},
                "lanes": {"A": {"cores": 2, "mem_gb": 6, "offload": "all", "offload_return": ["build/*.o"], "sofia": "yes"},
                          "B": {"mem_gb": None, "offload": "off", "offload_return": []}}}
        self.accepted(cg.store._check_config, **full)

    def test_config_refuses_a_bad_new_field(self):
        for bad in ({"mem_reserve_gb": -1}, {"mem_reserve_gb": "8"}, {"backfill": "hard"}, {"renice": {"mode": "maybe"}},
                    {"renice": {"cores": 0}}, {"renice": []}, {"links": {"s": {"host": ""}}}, {"links": {"s": {"enabled": "yes"}}},
                    {"links": []}, {"lanes": {"A": {"offload": "some"}}}, {"lanes": {"A": {"mem_gb": 0}}}, {"lanes": {"A": {"sofia": "maybe"}}}, {"link": {"cap_pct": 90}}, {"link": {"cap_pct": 0}}, {"link": {"enabled": "on"}},
                    {"lanes": {"A": {"offload_return": "x"}}}):
            self.refused(cg.store._check_config, **bad)

    def test_a_config_from_before_this_version_loads_and_reads_the_defaults(self):
        old = {"version": 1, "pool": None, "reserve": 2, "lanes": {"A": {"cores": 4, "priority": "normal", "door": "open"}}, "rules": [], "rule_seq": 0}
        checked = cg.store._check_config(dict(old))
        self.assertEqual(checked, old)
        self.assertEqual(cg.lanes.lane_option(checked, "A", "mem_gb"), None)
        self.assertEqual(cg.lanes.lane_option(checked, "A", "offload"), "tests")
        self.assertEqual(cg.lanes.lane_option(checked, "A", "offload_return"), [])
        self.assertEqual(cg.lanes.lane_option(checked, "A", "sofia"), "auto")
        self.assertEqual(cg.lanes.lane_option(checked, "nope", "offload"), "tests")

    def test_state_accepts_every_new_field(self):
        top = {"mem_avail": {"gb": 12.5, "at": 5.0}, "backfill_delay": {"head": "t-3", "since": 9.0},
               "meter": {"streaks": {"4242": 61.0}, "reniced": [{"pid": 4242, "comm": "pmset", "at": "2026-12-14T17:00:00-08:00"}]}}
        s = dict(cg.store.default_state(), **top)
        s["running"] = [run_entry(kind="swift", mem_need=8.0, mem_source="learned", mem_now=3.1, mem_peak=4.0, how="backfill",
                                  keeper={"pid": 4300, "lock": "slots/t-1.lock", "fifo": "slots/t-1.fifo"}, host="sofia",
                                  remote={"peer": "sofia", "cores": 4, "phase": "running", "tmp": "/x", "rc": None}, est_end=None)]
        s["queue"] = [queue_entry(kind="make", mem_asked=6, route="auto", returns=["out/a"])]
        self.assertEqual(cg.store._check_state(s), s)

    def test_state_refuses_a_bad_new_field(self):
        base = cg.store.default_state()
        for top in ({"mem_avail": {"gb": -1, "at": 1}}, {"mem_avail": 3}, {"backfill_delay": {"head": "", "since": 1}}, {"meter": {"streaks": []}}):
            self.refused(cg.store._check_state, **dict(base, **top))
        for extra in ({"how": "front"}, {"mem_source": "guess"}, {"mem_need": -2}, {"keeper": {"pid": 1}}, {"remote": {"phase": "gone"}}, {"kind": 3}):
            self.refused(cg.store._check_state, **dict(base, running=[run_entry(**extra)]))
        for extra in ({"route": "remote"}, {"mem_asked": 0}, {"returns": "x"}):
            self.refused(cg.store._check_state, **dict(base, queue=[queue_entry(**extra)]))

    def test_state_written_before_this_version_reads_without_the_new_fields(self):
        s = {"version": 1, "seq": 2, "running": [run_entry()], "queue": [queue_entry()], "cpu_idle": None, "last_admit_ts": 0}
        self.assertEqual(cg.store._check_state(dict(s)), s)


class ViewAndDecision(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.old = dict((k, os.environ.get(k)) for k in ("CPU_GUARD_HOME", "CPU_GUARD_FAKE_SYSCTL", "CPU_GUARD_FAKE_CPU"))
        os.environ["CPU_GUARD_HOME"] = self.home
        os.environ["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"
        os.environ["CPU_GUARD_FAKE_CPU"] = "0,0,100"

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        GuardCase.tearDown(self)

    def readings(self, idle=100.0, now=None):
        return {"cpu": {"user": 100 - idle, "system": 0.0, "idle": idle, "window_s": 0.0}, "level": 1, "now": now or time.time(), "tick": 2.0}

    def state(self, running=(), queue=()):
        return {"version": 1, "seq": 9, "running": list(running), "queue": list(queue), "cpu_idle": None, "last_admit_ts": 0}

    def test_the_view_holds_todays_numbers_and_take_and_give_are_pure(self):
        config = cg.store.default_config()
        now = time.time()
        running = [run_entry(cores=4, since_ts=now - 100)]
        v = cg.admission.view(config, self.state(running), self.readings(80.0, now), now)
        self.assertEqual((v.pool, v.booked, v.ceiling, v.running, v.mem_free_gb), (8, 4, 16, 1, None))
        self.assertAlmostEqual(v.cores_free, cg.admission.free_cores(config, self.state(running), 80.0, now))
        t = v.take(3)
        self.assertEqual((t.booked, t.running, round(t.cores_free - v.cores_free, 6)), (7, 2, -3))
        g = t.give(running[0])
        self.assertEqual((g.booked, g.running, round(g.cores_free, 6)), (3, 1, round(v.cores_free + 4 - 3, 6)))
        self.assertEqual((v.booked, v.running), (4, 1))

    def test_decide_admits_exactly_the_ticket_pick_head_picks(self):
        config = cg.store.default_config()
        now = time.time()
        for idle, running in ((100.0, []), (20.0, [run_entry(cores=4, since_ts=now - 100)]), (100.0, [run_entry(cores=16, since_ts=now - 100)])):
            queue = [queue_entry(ticket="t-2", seq=2), queue_entry(ticket="t-3", seq=3, lane="K")]
            state = self.state(running, queue)
            r = self.readings(idle, now)
            v = cg.admission.view(config, state, r, now)
            head = cg.admission.pick_head(config, state, v.pool, v.busy, v.level, v.cores_free)
            for q in queue:
                d = cg.admission.decide(config, state, r, q["ticket"])
                self.assertEqual(d.admit, q["ticket"] if head is not None and head["ticket"] == q["ticket"] else None, (idle, q["ticket"]))
                self.assertEqual(d.places[q["ticket"]]["position"], cg.admission.line_place(config, state, q, v.pool, v.busy, v.level, v.cores_free)["position"])

    def test_decide_holds_a_head_that_the_pacing_rule_holds(self):
        config = cg.store.default_config()
        now = time.time()
        state = self.state([], [queue_entry(ticket="t-2", seq=2)])
        state["last_admit_ts"] = now - 0.5
        self.assertIsNone(cg.admission.decide(config, state, self.readings(100.0, now), "t-2").admit)
        state["last_admit_ts"] = now - 5
        self.assertEqual(cg.admission.decide(config, state, self.readings(100.0, now), "t-2").admit, "t-2")

    def test_preview_reads_the_line_without_writing_anything(self):
        before = sorted(os.listdir(self.home))
        p = cg.admission.preview("L")
        self.assertEqual((p["place"]["position"], p["running"]), (1, 0))
        self.assertEqual(sorted(os.listdir(self.home)), before)


class SchemaFreeze(GuardCase):
    def test_every_pending_status_field_is_in_the_next_sample_and_validates(self):
        schema, sample = doc("status-schema.json"), doc("status-sample-next.json")
        self.assertEqual(validate(sample, schema), [])
        pending = [k for k, v in schema["properties"].items() if v.get("x-pending")]
        self.assertTrue(pending)
        self.assertEqual(set(sample) - set(doc("status-sample.json")), set(pending))
        for part, field in (("running", "running"), ("queue", "queue"), ("lanes", "lanes")):
            items = schema["properties"][part]["items"]["properties"]
            new = set(k for k, v in items.items() if v.get("x-pending"))
            self.assertEqual(set(sample[part][0]) - set(doc("status-sample.json")[part][0]), new, part)

    def test_what_the_engine_sends_is_exactly_the_properties_that_are_not_pending(self):
        schema = doc("status-schema.json")
        s = self.status()
        sent = set(s)
        settled = set(k for k, v in schema["properties"].items() if not v.get("x-pending"))
        self.assertEqual(sent, settled)
        self.assertEqual(validate(s, schema), [])

    def test_procs_schema_two_is_frozen_with_its_own_sample(self):
        schema, sample = doc("procs-schema.json"), doc("procs-sample-2.json")
        self.assertEqual(validate(sample, schema), [])
        pending = set(k for k, v in schema["properties"].items() if v.get("x-pending"))
        self.assertEqual(pending, {"schema", "classes", "system_top", "j_apps_top"})
        self.assertEqual(set(sample) - set(doc("procs-sample.json")), pending)
        agent = schema["properties"]["agents"]["items"]["properties"]
        self.assertEqual(set(k for k, v in agent.items() if v.get("x-pending")), {"session", "outside_cores", "hot_since", "reniced"})
        self.assertAlmostEqual(sum(sample["classes"].values()), sample["logical_cpus"], places=6)

    def test_the_status_frame_lists_its_parts_and_each_part_returns_its_keys(self):
        self.assertEqual([p.__name__ for p in cg.status.STATUS_PARTS], ["machine_part", "pool_part", "lanes_part", "running_part", "queue_part"])
        s = self.status()
        for key in ("version", "host", "cpu", "memory", "pool", "ceiling", "lanes", "running", "queue"):
            self.assertIn(key, s)


class LaneFlags(GuardCase):
    def test_lane_set_writes_mem_and_sofia_and_refuses_bad_values(self):
        self.assertEqual(self.cli("lane", "set", "A", "--mem", "6", "--sofia", "no").returncode, 0)
        with open(os.path.join(self.home, "config.json")) as f:
            lane = json.load(f)["lanes"]["A"]
        self.assertEqual((lane["mem_gb"], lane["sofia"]), (6.0, "no"))
        self.assertEqual(self.cli("lane", "set", "A", "--mem", "auto").returncode, 0)
        with open(os.path.join(self.home, "config.json")) as f:
            self.assertIsNone(json.load(f)["lanes"]["A"]["mem_gb"])
        for bad in (["--mem", "0"], ["--mem", "x"], ["--sofia", "maybe"]):
            self.assertNotEqual(self.cli("lane", "set", "A", *bad).returncode, 0, bad)


if __name__ == "__main__":
    unittest.main()
