"""cpu-guard procs (PLAN section 9): attribution to the agent, gated vs ungated, kind/gate_rule, schema, errors."""
import json
import os
import shutil
import subprocess
import time
import unittest

from helpers import CLI, GuardCase, PY, ROOT, load_cli_module, validate

cg = load_cli_module()


def schema():
    with open(os.path.join(ROOT, "docs", "procs-schema.json")) as f:
        return json.load(f)


def table(rows):
    """rows: (pid, ppid, cpu, rss_kb, name, args) -> the ps text the CLI parses."""
    return "\n".join("%d %d %.1f %d 10:00 %s\t%s" % r for r in rows)


CHROME = "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper --type=renderer"
RENDER = "/usr/bin/python3 /Users/x/.claude/skills/real-search/render.py http://example.com"


def synthetic(holder=101):
    """Two agents (100, 200), a nested session (500) under 200, a Chrome native host, a stranger.
    Agent 100: a gated make (holder shell 101 -> make 102 -> 2 clang) and ungated Chrome swarm, render.py, ffmpeg."""
    return [
        (1, 0, 0.0, 1000, "launchd", "/sbin/launchd"),
        (100, 1, 0.5, 900000, "claude", "claude"),
        (holder, 100, 0.1, 3000, "zsh", "/bin/zsh -c eval enter"),
        (102, holder, 0.2, 2000, "make", "make -j8 all"),
        (103, 102, 150.0, 50000, "clang", "clang -c a.c"),
        (104, 102, 140.0, 50000, "clang", "clang -c b.c"),
        (110, 100, 1.0, 4000, "python3", RENDER),
        (111, 110, 90.0, 300000, "Google Chrome Helper", CHROME),
        (112, 110, 90.0, 300000, "Google Chrome Helper", CHROME),
        (113, 110, 90.0, 300000, "Google Chrome Helper", CHROME),
        (120, 100, 40.0, 20000, "ffmpeg", "ffmpeg -i a.mov b.mp4"),
        (130, 100, 0.1, 2000, "claude", "/Users/x/.local/bin/claude --chrome-native-host"),
        (200, 1, 2.0, 800000, "claude", "claude"),
        (201, 200, 30.0, 10000, "node", "node server.js"),
        (500, 201, 3.0, 500000, "claude", "claude"),
        (501, 500, 20.0, 5000, "sleep", "sleep 100"),
        (300, 1, 25.0, 400000, "WindowServer", "/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer"),
        (301, 1, 0.0, 400, "idle", "idle"),
    ]


def build(rows, running=(), rules=(), cwds=None):
    return cg.build_procs(cg.parse_ps(table(rows)), cwds if cwds is not None else {100: "/Users/x/proj", 200: "/Users/x/other", 500: "/Users/x/other/sub"},
                          list(running), list(rules), 10, [9.1, 8.0, 7.5], lambda f: os.path.basename(f), cg.load_door(), at="2026-12-08T21:20:00-08:00")


class Attribution(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self._home = os.environ.get("CPU_GUARD_HOME")
        os.environ["CPU_GUARD_HOME"] = self.home
        cg.reset_logs()

    def tearDown(self):
        if self._home is None:
            os.environ.pop("CPU_GUARD_HOME", None)
        else:
            os.environ["CPU_GUARD_HOME"] = self._home
        cg.reset_logs()
        GuardCase.tearDown(self)

    def agent(self, d, pid):
        return [a for a in d["agents"] if a["claude_pid"] == pid][0]

    def test_door_classifier_is_the_one_in_the_hook_file(self):
        door = cg.load_door()
        self.assertIsNotNone(door)
        self.assertTrue(door.__file__.endswith(os.path.join("hooks", "cpu-guard-door.py")))

    def test_every_process_goes_to_the_nearest_claude(self):
        d = build(synthetic())
        self.assertEqual([a["claude_pid"] for a in d["agents"]], [100, 200, 500])  # sorted by cpu
        a100, a200, a500 = self.agent(d, 100), self.agent(d, 200), self.agent(d, 500)
        # agent 100 owns 101-104, 110-113, 120, 130 (the native host is not a session) and itself
        self.assertEqual(a100["procs"], 11)
        self.assertEqual(a100["cpu"], round(0.5 + 0.1 + 0.2 + 150 + 140 + 1.0 + 270 + 40 + 0.1, 1))
        self.assertEqual(a100["rss_mb"], int((900000 + 3000 + 2000 + 100000 + 4000 + 900000 + 20000 + 2000) / 1024))
        # the nested session takes its own subtree, not the outer one
        self.assertEqual((a500["procs"], a500["cpu"]), (2, 23.0))
        self.assertEqual((a200["procs"], a200["cpu"]), (2, 32.0))
        self.assertEqual(a100["folder"], "/Users/x/proj")
        self.assertEqual(a100["lane"], "proj")
        # non-agents: the stranger, not launchd (0 cpu) and not anything that belongs to an agent
        self.assertEqual([o["comm"] for o in d["other"]], ["WindowServer"])
        self.assertEqual(d["logical_cpus"], 10)
        self.assertEqual(d["load"], [9.1, 8.0, 7.5])

    def test_gated_is_the_admitted_jobs_holder_tree(self):
        d = build(synthetic(), running=[{"ticket": "t-1", "lane": "proj", "cores": 4, "pids": [101]}])
        a = self.agent(d, 100)
        self.assertEqual(a["gated_cpu"], round(0.1 + 0.2 + 150 + 140, 1))
        self.assertEqual(a["ungated_cpu"], round(a["cpu"] - a["gated_cpu"], 1))
        self.assertNotIn("clang", [t["comm"] for t in a["top"]])  # in line: not a suggestion
        cl = [t for t in a["top"] if t["comm"] == "claude"][0]  # the session itself is shown, never offered
        self.assertEqual((cl["kind"], cl["gate_rule"]), ("agent-runtime", None))
        d = build(synthetic())
        a = self.agent(d, 100)
        self.assertEqual(a["gated_cpu"], 0.0)
        self.assertIn("clang", [t["comm"] for t in a["top"]])

    def test_top_groups_kind_and_gate_rule(self):
        d = build(synthetic())
        top = dict((t["comm"], t) for t in self.agent(d, 100)["top"])
        chrome = top["Google Chrome Helper"]
        self.assertEqual((chrome["count"], chrome["cpu"], chrome["kind"], chrome["gate_rule"]), (3, 270.0, None, None))
        self.assertEqual(chrome["rss_mb"], int(900000 / 1024))
        self.assertEqual(chrome["pid"], 111)
        py = top["python3"]
        self.assertEqual((py["kind"], py["gate_rule"]), ("browser", "builtin:browser"))
        mk = [r for r in cg.parse_ps(table(synthetic())) if r["pid"] == 102][0]  # too quiet to make the top 5
        self.assertEqual(cg.classify_proc(cg.load_door(), mk, []), ("build", "builtin:make"))
        self.assertIsNone(top["ffmpeg"]["gate_rule"])
        cpus = [t["cpu"] for t in self.agent(d, 100)["top"]]
        self.assertEqual(cpus, sorted(cpus, reverse=True))  # biggest first
        self.assertLessEqual(len(self.agent(d, 100)["top"]), 5)

    def test_custom_rules_classify_as_custom(self):
        rules = [{"id": "r-1", "comm": "ffmpeg", "label": ""}, {"id": "r-2", "match": "Chrome Helper", "label": ""}]
        d = build(synthetic(), rules=rules)
        top = dict((t["comm"], t) for t in self.agent(d, 100)["top"])
        self.assertEqual((top["ffmpeg"]["kind"], top["ffmpeg"]["gate_rule"]), ("custom", "custom:r-1"))
        self.assertEqual((top["Google Chrome Helper"]["kind"], top["Google Chrome Helper"]["gate_rule"]), ("custom", "custom:r-2"))
        self.assertEqual(top["python3"]["gate_rule"], "builtin:browser")  # built-in first

    def test_gate_rule_is_the_rule_the_door_matched(self):
        # the door strips `nice -n 5` and matches the program, ffmpeg -> r-2; r-1 matches the raw line but is not what gates it
        door = cg.load_door()
        rules = [{"id": "r-1", "match": "nice *", "label": ""}, {"id": "r-2", "comm": "ffmpeg", "label": ""}]
        row = {"pid": 9, "name": "ffmpeg", "args": "nice -n 5 ffmpeg -i a b"}
        hit = door.analyze(row["args"], rules)[1][0][1]
        self.assertEqual((hit.kind, hit.rule["id"], hit.gate_rule()), ("custom", "r-2", "custom:r-2"))
        self.assertEqual(cg.classify_proc(door, row, rules), ("custom", "custom:r-2"))
        # a program name ps shows differently: the door's own match, never "custom:?"
        row = {"pid": 9, "name": "ffmpeg-bin", "args": "nice -n 5 ffmpeg -i a b"}
        self.assertEqual(cg.classify_proc(door, row, [rules[1]]), ("custom", "custom:r-2"))
        # a built-in hit carries no rule
        self.assertEqual(door.analyze("make -j8", rules)[1][0][1].gate_rule(), "builtin:make")

    def test_matches_the_schema_and_the_sample(self):
        d = build(synthetic(), running=[{"ticket": "t-1", "lane": "p", "cores": 4, "pids": [101]}], rules=[{"id": "r-1", "comm": "ffmpeg", "label": ""}])
        self.assertEqual(validate(d, schema()), [], d)
        with open(os.path.join(ROOT, "docs", "procs-sample.json")) as f:
            sample = json.load(f)
        self.assertEqual(validate(sample, schema()), [])
        self.assertEqual(set(d), set(sample))
        self.assertEqual(set(d["agents"][0]), set(sample["agents"][0]))
        self.assertEqual(set(d["agents"][0]["top"][0]), set(sample["agents"][0]["top"][0]))
        self.assertEqual(set(d["other"][0]), set(sample["other"][0]))

    def test_parse_ps_keeps_names_with_spaces_and_survives_junk(self):
        rows = cg.parse_ps("garbage line\n\n" + table([(7, 1, 1.5, 100, "Google Chrome Helper (Renderer)", CHROME)]) + "\n 9 1 x y")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["name"], rows[0]["pid"], rows[0]["cpu"]), ("Google Chrome Helper (Renderer)", 7, 1.5))
        self.assertTrue(rows[0]["args"].startswith("/Applications/Google Chrome.app"))

    def test_cycles_and_orphans_do_not_hang(self):
        rows = [(10, 11, 1.0, 10, "a", "a"), (11, 10, 1.0, 10, "b", "b"), (12, 12, 1.0, 10, "c", "c"), (13, 999, 1.0, 10, "d", "d")]
        d = build(rows, cwds={})
        self.assertEqual(d["agents"], [])
        self.assertEqual(len(d["other"]), 4)

    def test_no_folder_means_empty_lane(self):
        d = build(synthetic(), cwds={})
        self.assertEqual((self.agent(d, 100)["folder"], self.agent(d, 100)["lane"]), ("", ""))


class Command(GuardCase):
    def fake(self, rows, cwds):
        ps = os.path.join(self.work, "ps.txt")
        with open(ps, "w") as f:
            f.write(table(rows))
        lsof = os.path.join(self.work, "lsof.txt")
        with open(lsof, "w") as f:
            f.write("".join("p%d\nfcwd\nn%s\n" % kv for kv in cwds.items()))
        return {"CPU_GUARD_FAKE_PS": ps, "CPU_GUARD_FAKE_LSOF": lsof}

    def snap(self, env=None):
        r = self.cli("procs", "--json", env=env or {})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_end_to_end_with_a_real_admitted_job(self):
        h = self.holder()
        r = self.cli("enter", "--lane", "proj", "--holder", str(h.pid), "--label", "make")
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        proj = os.path.join(self.work, "proj")
        os.makedirs(proj)
        env = self.fake(synthetic(holder=h.pid), {100: proj, 200: self.work})
        d = self.snap(env)
        self.assertEqual(validate(d, json.load(open(os.path.join(ROOT, "docs", "procs-schema.json")))), [], d)
        a = [x for x in d["agents"] if x["claude_pid"] == 100][0]
        self.assertEqual(a["gated_cpu"], 290.3)
        self.assertEqual(a["lane"], "proj")  # derive_lane on a real folder
        self.assertEqual(a["folder"], proj)
        self.assertEqual([x["claude_pid"] for x in d["agents"]], [100, 200, 500])
        # read only: the state file is exactly as enter left it
        self.assertEqual(self.status()["running"][0]["ticket"], "t-1")

    def test_custom_rule_shows_in_procs(self):
        self.assertEqual(self.cli("rule", "add", "--comm", "ffmpeg").returncode, 0)
        env = self.fake(synthetic(), {100: self.work})
        a = [x for x in self.snap(env)["agents"] if x["claude_pid"] == 100][0]
        ff = [t for t in a["top"] if t["comm"] == "ffmpeg"][0]
        self.assertEqual((ff["kind"], ff["gate_rule"]), ("custom", "custom:r-1"))

    def test_text_output(self):
        env = self.fake(synthetic(), {100: self.work})
        r = self.cli("procs", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Agents", r.stdout)
        self.assertIn("WindowServer", r.stdout)

    def test_a_failing_snapshot_is_json_exit_0_and_logged(self):
        r = self.cli("procs", "--json", env={"CPU_GUARD_FAKE_PS": os.path.join(self.work, "nope.txt")})
        self.assertEqual(r.returncode, 0)
        self.assertIn("error", json.loads(r.stdout))
        self.assertIn("procs failed", self.log_text())
        r = self.cli("procs", env={"CPU_GUARD_FAKE_PS": os.path.join(self.work, "nope.txt")})
        self.assertEqual(r.returncode, 0)

    def test_a_source_that_cannot_be_read_is_an_error_never_a_half_snapshot(self):
        # before: an unreadable line showed every admitted job as ungated, bad rules showed no rule, a failed lsof
        # showed every agent with no folder; each was logged and the half picture sent as the truth
        env = self.fake(synthetic(), {100: self.work})
        for name, text, why in (("state.json", "{not json", "state.json"), ("config.json", '{"rules": "oops"}', "rules is not a list")):
            with open(os.path.join(self.home, name), "w") as f:
                f.write(text)
            r = self.cli("procs", "--json", env=env)
            self.assertEqual(r.returncode, 0)
            self.assertIn(why, json.loads(r.stdout)["error"])
            self.assertTrue(os.path.exists(os.path.join(self.home, name)))  # procs never moves files
            os.rename(os.path.join(self.home, name), os.path.join(self.work, name + ".bad"))
        r = self.cli("procs", "--json", env=dict(env, CPU_GUARD_FAKE_LSOF=os.path.join(self.work, "no-lsof.txt")))
        self.assertIn("no-lsof.txt", json.loads(r.stdout)["error"])

    def test_the_classifier_is_the_door_beside_the_cli_or_an_error(self):
        kit = os.path.join(self.work, "kit")
        os.makedirs(os.path.join(kit, "bin"))
        shutil.copy(CLI, os.path.join(kit, "bin", "cpu-guard"))
        shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(kit, "lib"))
        cli = os.path.join(kit, "bin", "cpu-guard")
        env = dict(os.environ, CPU_GUARD_HOME=self.home, CPU_GUARD_DOOR=os.path.join(ROOT, "hooks", "cpu-guard-door.py"))
        r = subprocess.run([PY, cli, "rule", "ls"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)  # before: "(no custom rules)", exit 0
        self.assertIn("is not beside the CLI", r.stderr)

    def test_unreadable_folders_still_give_agents(self):
        env = self.fake(synthetic(), {})
        d = self.snap(env)
        self.assertEqual(len(d["agents"]), 3)
        self.assertEqual(d["agents"][0]["folder"], "")

    def test_live_snapshot_is_valid_and_fast_enough(self):
        t0 = time.time()
        d = self.snap()
        elapsed = time.time() - t0
        self.assertNotIn("error", d)
        self.assertEqual(validate(d, json.load(open(os.path.join(ROOT, "docs", "procs-schema.json")))), [], d)
        self.assertLess(elapsed, 2.0, "procs took %.2fs" % elapsed)  # the 300 ms target is measured by hand on a quiet Mac


VERSIONED = "/Users/x/.local/share/claude/versions/2.1.335"


class VersionedBinary(GuardCase):
    """Claude Code's own binary has its version number as its program name (comm = "2.1.335")."""

    def rows(self):
        return [
            (1, 0, 0.0, 100, "launchd", "/sbin/launchd"),
            (700, 1, 1.0, 50000, "claude", "/Users/x/.local/share/claude/ClaudeCode.app/Contents/MacOS/claude --bg-pty-host /tmp/s.sock 200 50 -- " + VERSIONED),
            (701, 700, 4.0, 500000, "2.1.335", VERSIONED + " --session x"),
            (702, 701, 0.5, 40000, "node", "node /Users/x/.npm/_npx/abc/node_modules/.bin/chrome-devtools-mcp --no-usage"),
            (703, 701, 0.2, 40000, "npm exec chrome-devtools-mcp@1.11.0", "npm exec chrome-devtools-mcp@1.11.0"),
            (704, 701, 0.2, 40000, "node", "node /opt/homebrew/lib/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js /vault"),
            (705, 701, 0.1, 2000, "zsh", "/bin/zsh -c ffmpeg -i a b"),
            (706, 705, 60.0, 20000, "ffmpeg", "ffmpeg -i a b"),
            (707, 701, 80.0, 30000, "python3", "/usr/bin/python3 /Users/x/.claude/skills/real-search/render.py http://x"),
            (708, 701, 70.0, 30000, "node", "node build/server.js"),
        ]

    def test_versioned_binary_is_the_agent_and_gets_its_own_name(self):
        rows = cg.parse_ps(table(self.rows()))
        by = dict((r["pid"], r) for r in rows)
        self.assertEqual(by[701]["name"], "claude")          # not "2.1.335"
        self.assertTrue(cg.is_agent_row(by[701]))
        self.assertFalse(cg.is_agent_row(by[700]))           # the pty host only launches it
        self.assertEqual(cg.readable_name("2.1.335", "/opt/tool/2.1.335 --x"), "tool")
        self.assertEqual(cg.readable_name("Google Chrome Helper", "/Applications/Google Chrome.app/x --y"), "Google Chrome Helper")
        d = cg.build_procs(rows, {701: "/Users/x/vault/proj"}, [], [], 10, [1.0, 1.0, 1.0], lambda f: os.path.basename(f), cg.load_door())
        self.assertEqual([a["claude_pid"] for a in d["agents"]], [701])
        a = d["agents"][0]
        self.assertEqual((a["procs"], a["lane"]), (8, "proj"))  # 701..708, not the host
        self.assertEqual([o["pid"] for o in d["other"]], [700])  # the host is left over, with its 1 %
        top = dict((t["comm"], t) for t in a["top"])
        self.assertEqual((top["claude"]["kind"], top["claude"]["gate_rule"]), ("agent-runtime", None))
        # the MCP servers and npm helpers are Claude Code's own: no gate suggestion
        runtime = [t for t in a["top"] if t["kind"] == "agent-runtime"]
        self.assertGreaterEqual(len(runtime), 2)  # claude and the node MCP servers (the top 5 cuts the rest)
        for t in runtime:
            self.assertIsNone(t["gate_rule"])
        # real work stays suggestible: render.py is a browser job, node build/server.js is a plain group, ffmpeg is plain
        self.assertEqual((top["python3"]["kind"], top["python3"]["gate_rule"]), ("browser", "builtin:browser"))
        self.assertEqual((top["ffmpeg"]["kind"], top["ffmpeg"]["gate_rule"]), (None, None))
        node_groups = [t for t in a["top"] if t["comm"] == "node" and t["kind"] != "agent-runtime"]
        self.assertEqual(len(node_groups), 1)
        self.assertEqual(node_groups[0]["cpu"], 70.0)
        self.assertEqual(validate(d, schema()), [], d)

    def test_a_custom_rule_never_offers_the_runtime(self):
        rules = [{"id": "r-1", "comm": "node", "label": ""}]
        rows = cg.parse_ps(table(self.rows()))
        d = cg.build_procs(rows, {701: "/Users/x/p"}, [], rules, 10, [1.0, 1.0, 1.0], lambda f: "p", cg.load_door())
        for t in d["agents"][0]["top"]:
            if t["kind"] == "agent-runtime":
                self.assertIsNone(t["gate_rule"])
        plain = [t for t in d["agents"][0]["top"] if t["comm"] == "node" and t["kind"] != "agent-runtime"][0]
        self.assertEqual(plain["gate_rule"], "custom:r-1")
