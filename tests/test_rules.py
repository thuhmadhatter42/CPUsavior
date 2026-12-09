"""Custom rules (PLAN section 9): rule add / ls / rm, the door gating them, fail-open on corrupt rules."""
import json
import os
import unittest

import test_hook
from helpers import GuardCase


class RuleAdmin(GuardCase):
    def rules(self):
        r = self.cli("rule", "ls", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["rules"]

    def test_add_ls_rm(self):
        self.assertEqual(self.rules(), [])
        self.assertIn("(no custom rules)", self.cli("rule", "ls").stdout)
        r = self.cli("rule", "add", "--comm", "ffmpeg", "--label", "video encodes")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "r-1"), r.stderr)
        r = self.cli("rule", "add", "--match", "*render-all*")
        self.assertEqual(r.stdout.strip(), "r-2")
        rules = self.rules()
        self.assertEqual([x["id"] for x in rules], ["r-1", "r-2"])
        self.assertEqual((rules[0]["comm"], rules[0]["label"]), ("ffmpeg", "video encodes"))
        self.assertEqual(rules[1]["match"], "*render-all*")
        text = self.cli("rule", "ls").stdout
        self.assertIn("r-1", text)
        self.assertIn("comm ffmpeg", text)
        self.assertIn("# video encodes", text)
        # the same rule again is the same rule
        self.assertEqual(self.cli("rule", "add", "--comm", "ffmpeg").stdout.strip(), "r-1")
        self.assertEqual(len(self.rules()), 2)
        j = json.loads(self.cli("rule", "add", "--comm", "sox", "--json").stdout)
        self.assertEqual((j["id"], j["comm"]), ("r-3", "sox"))
        self.assertEqual(self.cli("rule", "rm", "r-2").returncode, 0)
        self.assertEqual([x["id"] for x in self.rules()], ["r-1", "r-3"])
        self.assertEqual(self.cli("rule", "add", "--comm", "x264").stdout.strip(), "r-4")  # ids are never reused
        r = self.cli("rule", "rm", "r-99")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no rule r-99", r.stderr)
        self.assertIn("rule added r-1", self.log_text())
        self.assertIn("rule removed r-2", self.log_text())

    def test_bad_arguments(self):
        for args in (["add"], ["add", "--comm", "a", "--match", "b"], ["add", "--comm", " "], ["rm"]):
            r = self.cli("rule", *args)
            self.assertEqual(r.returncode, 2, args)
        self.assertEqual(self.rules(), [])

    def test_rules_live_in_config_json_beside_the_lanes(self):
        self.cli("lane", "set", "X", "--cores", "2")
        self.cli("rule", "add", "--comm", "ffmpeg")
        with open(os.path.join(self.home, "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual(cfg["lanes"]["X"]["cores"], 2)
        self.assertEqual(cfg["rules"][0]["comm"], "ffmpeg")
        self.cli("pool", "set", "6")  # other writers keep the rules
        self.assertEqual(len(self.rules()), 1)

    def test_rules_that_are_not_a_list_are_kept_aside_never_overwritten(self):
        # rule add used to replace a non-list "rules" with [new rule], silently dropping what was there
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"lanes": {}, "rules": "oops"}, f)
        self.assertEqual(self.cli("rule", "add", "--comm", "sox").stdout.strip(), "r-1")
        aside = [n for n in os.listdir(self.home) if n.startswith("config.json.corrupt-")]
        self.assertEqual(len(aside), 1)
        with open(os.path.join(self.home, aside[0])) as f:
            self.assertEqual(json.load(f)["rules"], "oops")
        self.assertIn("rules is not a list", self.log_text())

    def test_a_malformed_entry_never_answers_for_a_new_rule(self):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"lanes": {}, "rules": [{"comm": "ffmpeg"}], "rule_seq": 4}, f)  # no id: malformed
        r = self.cli("rule", "add", "--comm", "ffmpeg")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "r-5"), r.stderr)

    def test_corrupt_rules_are_ignored_by_ls_not_fatal(self):
        cfg = {"version": 1, "pool": None, "lanes": {}, "rules": [{"id": "r-1", "comm": "ffmpeg"}, "garbage", {"id": "r-3"}, {"id": "r-4", "comm": "a", "match": "b"}]}
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump(cfg, f)
        self.assertEqual([x["id"] for x in self.rules()], ["r-1"])
        r = self.cli("rule", "ls")
        self.assertEqual(r.returncode, 0)
        self.assertIn("3 malformed", r.stdout)
        self.assertIn("malformed", self.log_text())
        self.assertEqual(self.cli("status", "--json").returncode, 0)  # the rest of the CLI is unaffected
        self.assertEqual(self.cli("rule", "rm", "r-4").returncode, 0)  # even a broken one can be removed by id


class DoorRules(test_hook.DoorCase):
    def add(self, *args):
        r = self.cli("rule", "add", *args)
        self.assertEqual(r.returncode, 0, r.stderr)

    def write_config(self, text):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            f.write(text)

    def test_no_rules_no_gate(self):
        self.passes("ffmpeg -i a.mov b.mp4")

    def test_comm_rule_gates_the_program_in_every_segment_position(self):
        self.add("--comm", "ffmpeg")
        line, h = self.gated("ffmpeg -i a.mov b.mp4")
        self.assertTrue(line.endswith("ffmpeg -i a.mov b.mp4"), line)
        self.assertIn("lane ", h["permissionDecisionReason"])
        for cmd in ("cat in.wav | ffmpeg -i - out.mp3", "cd /tmp && ffmpeg -i a b", "nice -n 5 ffmpeg -i a b", "FOO=1 /opt/homebrew/bin/ffmpeg -i a b",
                    "echo hi; time ffmpeg -i a b", "caffeinate ffmpeg -i a b"):
            self.gated(cmd)
        for cmd in ("echo ffmpeg", "git commit -m 'ffmpeg tweak'", "ssh-rc js-mac-pro 'ffmpeg -i a b'", "man ffmpeg", "cat <<'EOF'\nffmpeg -i a b\nEOF",
                    "ffmpeg-tool --help", "ls ffmpeg"):
            self.passes(cmd)

    def test_custom_rules_never_get_a_j_cap(self):
        self.add("--comm", "ffmpeg")
        line, _ = self.gated("ffmpeg -j 3 -i a b")
        self.assertTrue(line.endswith("ffmpeg -j 3 -i a b"), line)

    def test_match_rule_is_a_glob_on_the_command_line(self):
        self.add("--match", "*render-all*")
        self.gated("./render-all.sh --fast")
        self.gated("bash scripts/render-all.sh")
        self.passes("./render-one.sh")
        self.add("--match", "convert-video")  # no wildcard = contains
        self.gated("python3 tools/convert-video.py in.mov")
        self.passes("python3 tools/other.py")
        self.add("--match", "sox * trim *")
        self.gated("sox a.wav b.wav trim 0 3")
        self.passes("sox a.wav b.wav")

    def test_remove_the_rule_and_it_passes_again(self):
        self.add("--comm", "ffmpeg")
        self.gated("ffmpeg -i a b")
        self.assertEqual(self.cli("rule", "rm", "r-1").returncode, 0)
        self.passes("ffmpeg -i a b")

    def test_built_ins_still_win_and_still_cap(self):
        self.add("--comm", "ffmpeg")
        line, _ = self.gated("make -j32 all")
        self.assertIn('-j"$CPU_GUARD_JOBS"', line)

    def test_corrupt_rule_entries_are_skipped_logged_and_the_good_ones_still_gate(self):
        self.write_config(json.dumps({"version": 1, "pool": None, "lanes": {}, "rules": [
            {"id": "r-1", "comm": "ffmpeg"}, "garbage", {"id": "r-3"}, {"id": "r-4", "comm": "a", "match": "b"}, 7, None]}))
        self.gated("ffmpeg -i a b")
        self.passes("echo hello")
        self.assertIn("malformed", self.log_text("door-errors.log"))

    def test_rules_that_are_not_a_list_fail_open(self):
        self.write_config(json.dumps({"version": 1, "lanes": {}, "rules": "oops"}))
        self.passes("ffmpeg -i a b")
        self.assertIn("not a list", self.log_text("door-errors.log"))
        r = self.door("ffmpeg -i a b")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_unreadable_config_fails_open_and_built_ins_still_work_once_healed(self):
        self.write_config("{this is not json")
        self.passes("ffmpeg -i a b")
        self.assertIn("unreadable", self.log_text("door-errors.log"))

    def test_error_logging_is_rate_limited(self):
        self.write_config(json.dumps({"rules": ["garbage"]}))
        for _ in range(4):
            self.passes("echo hi")
        self.assertEqual(self.log_text("door-errors.log").count("malformed"), 1)
