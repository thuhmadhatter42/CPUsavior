"""install.sh / uninstall.sh against a throwaway copy of settings.json. Never the live ~/.claude."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import GuardCase, ROOT, PY, VERSION

SETTINGS = {
    "permissions": {"allow": ["Bash(ls:*)"]},
    "env": {"X": "café"},
    "hooks": {
        "PreToolUse": [
            {"matcher": "Bash", "hooks": [
                {"type": "command", "command": "/h/block-secret-leaks.sh", "timeout": 10},
                {"type": "command", "command": "/h/other.sh", "timeout": 10}]},
            {"matcher": "Agent", "hooks": [{"type": "command", "command": "/h/agent.sh"}]},
        ],
        "Stop": [{"hooks": [{"type": "command", "command": "/h/stop.sh"}]}],
    },
}


class Install(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.claude = os.path.join(self.work, "claude")
        os.makedirs(self.claude)
        self.settings = os.path.join(self.claude, "settings.json")
        with open(self.settings, "w") as f:
            f.write(json.dumps(SETTINGS, indent=2, ensure_ascii=False) + "\n")
        self.trash = os.path.join(self.work, "trash")
        os.makedirs(self.trash)
        fake = os.path.join(self.work, "fake-trash")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\nfor p in "$@"; do mv "$p" "%s/$(basename "$p").$$"; done\n' % self.trash)
        os.chmod(fake, 0o755)
        self.e = dict(self.env)
        self.e.update({"CPU_GUARD_CLAUDE_DIR": self.claude, "CPU_GUARD_TRASH": fake, "HOME": self.work})

    def sh(self, script, *args):
        return subprocess.run(["sh", os.path.join(ROOT, script)] + list(args), capture_output=True, text=True, env=self.e, timeout=60)

    def settings_json(self):
        with open(self.settings) as f:
            return json.load(f)

    def hook_entries(self, d):
        return [h for g in d["hooks"]["PreToolUse"] for h in g["hooks"] if h["command"].endswith("/cpu-guard-door")]

    def test_install_registers_once_backs_up_and_keeps_everything_else(self):
        r = self.sh("install.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = self.settings_json()
        e = self.hook_entries(d)
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0]["command"], os.path.join(self.claude, "hooks", "cpu-guard-door"))
        bash_group = [g for g in d["hooks"]["PreToolUse"] if g["matcher"] == "Bash"]
        self.assertEqual(len(bash_group), 1)
        self.assertEqual(bash_group[0]["hooks"][-1]["command"], e[0]["command"], "the door goes last in the Bash group")
        for k in ("permissions", "env", "Stop"):
            self.assertIn(k, json.dumps(d))
        self.assertEqual(d["env"]["X"], "café")
        # files in place and runnable
        for rel, mode in (("scripts/cpu-guard", 0o755), ("hooks/cpu-guard-door", 0o755), ("hooks/cpu-guard-door.py", 0o644),
                          ("scripts/cpu-guard-lib/houselog.py", 0o644)):
            p = os.path.join(self.claude, rel)
            self.assertTrue(os.path.isfile(p), rel)
            self.assertEqual(os.stat(p).st_mode & 0o777, mode, rel)
        backups = [n for n in os.listdir(os.path.join(self.claude, "archive")) if n.startswith("settings.json.")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(self.claude, "archive", backups[0])) as f:
            self.assertEqual(json.load(f), SETTINGS)
        # run it twice: no second entry, no second backup
        r2 = self.sh("install.sh")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("already registered", r2.stdout)
        self.assertEqual(len(self.hook_entries(self.settings_json())), 1)
        self.assertEqual(len([n for n in os.listdir(os.path.join(self.claude, "archive")) if n.startswith("settings.json.")]), 1)

    def test_installed_copy_works_from_the_installed_layout(self):
        self.sh("install.sh")
        cli = os.path.join(self.claude, "scripts", "cpu-guard")
        r = subprocess.run([PY, cli, "--version"], capture_output=True, text=True, env=self.e, timeout=60)
        self.assertEqual(r.stdout.strip(), VERSION)
        r = subprocess.run([PY, cli, "pool", "set", "8"], capture_output=True, text=True, env=self.e, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "logs", "cpu-guard.log")), "the house log module is found beside the CLI")
        data = {"tool_name": "Bash", "session_id": "abcdef12", "cwd": self.work, "tool_input": {"command": "make -j8"}}
        r = subprocess.run(["/bin/sh", os.path.join(self.claude, "hooks", "cpu-guard-door")], input=json.dumps(data), capture_output=True, text=True, env=self.e, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn(os.path.join(self.claude, "scripts", "cpu-guard").replace(self.work, "~"), out["permissionDecisionReason"])
        self.assertNotIn(ROOT, out["permissionDecisionReason"], "the installed hook must use the installed CLI, not the repo's")
        self.assertFalse([n for n in os.listdir(os.path.join(self.claude, "scripts")) if n == "__pycache__"])
        self.assertFalse(os.path.exists(os.path.join(self.claude, "hooks", "__pycache__")))
        self.assertFalse(os.path.exists(os.path.join(self.claude, "scripts", "cpu-guard-lib", "__pycache__")))

    def test_reinstall_over_changed_files_archives_the_old_ones(self):
        self.sh("install.sh")
        cli = os.path.join(self.claude, "scripts", "cpu-guard")
        with open(cli, "a") as f:
            f.write("# local edit\n")
        r = self.sh("install.sh")
        self.assertIn("replaced", r.stdout)
        olds = [n for n in os.listdir(os.path.join(self.claude, "archive")) if n.startswith("cpu-guard.")]
        self.assertEqual(len(olds), 1)

    def test_uninstall_removes_the_entry_trashes_the_files_and_keeps_the_data(self):
        self.sh("install.sh")
        subprocess.run([PY, os.path.join(self.claude, "scripts", "cpu-guard"), "pool", "set", "5"], env=self.e, capture_output=True, timeout=60)
        r = self.sh("uninstall.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.settings_json(), SETTINGS, "settings.json is back to what it was")
        for rel in ("scripts/cpu-guard", "scripts/cpu-guard-lib", "hooks/cpu-guard-door", "hooks/cpu-guard-door.py"):
            self.assertFalse(os.path.exists(os.path.join(self.claude, rel)), rel)
        self.assertEqual(len(os.listdir(self.trash)), 4, os.listdir(self.trash))
        self.assertTrue(os.path.isdir(self.home), "data is kept without --all")
        self.assertIn("kept", r.stdout)
        r = self.sh("uninstall.sh")  # nothing left to do: still clean
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_uninstall_without_python_changes_nothing(self):
        # before: the settings edit was skipped in silence and the files were trashed anyway, leaving a hook entry
        # that points every Bash call at a file in the Trash
        self.sh("install.sh")
        before = self.settings_json()
        tools = os.path.join(self.work, "tools")
        os.makedirs(tools)
        for t in ("cat", "date", "dirname", "basename", "mkdir", "mv"):
            os.symlink(shutil.which(t), os.path.join(tools, t))
        self.e["PATH"] = tools
        r = subprocess.run(["/bin/sh", os.path.join(ROOT, "uninstall.sh")], capture_output=True, text=True, env=self.e, timeout=60)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("python3 not found", r.stderr)
        self.assertEqual(self.settings_json(), before)
        self.assertTrue(os.path.exists(os.path.join(self.claude, "hooks", "cpu-guard-door")))
        self.assertEqual(os.listdir(self.trash), [])

    def test_uninstall_all_trashes_the_data_too(self):
        self.sh("install.sh")
        r = self.sh("uninstall.sh", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.home))
        self.assertEqual(len(os.listdir(self.trash)), 5)

    def test_bad_settings_file_is_left_alone(self):
        with open(self.settings, "w") as f:
            f.write("{not json")
        r = self.sh("install.sh")
        self.assertNotEqual(r.returncode, 0)
        with open(self.settings) as f:
            self.assertEqual(f.read(), "{not json")
        self.assertFalse(os.path.exists(os.path.join(self.claude, "hooks", "cpu-guard-door")))

    def test_settings_without_a_bash_group_gets_one(self):
        with open(self.settings, "w") as f:
            json.dump({"hooks": {}}, f)
        self.assertEqual(self.sh("install.sh").returncode, 0)
        d = self.settings_json()
        self.assertEqual(d["hooks"]["PreToolUse"][0]["matcher"], "Bash")
        self.assertEqual(len(self.hook_entries(d)), 1)

    def test_a_claude_folder_with_no_settings_file_gets_an_empty_one(self):
        os.remove(self.settings)
        r = self.sh("install.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.hook_entries(self.settings_json())), 1)
        self.assertIn("created", r.stdout)

    def test_no_claude_folder_at_all_changes_nothing(self):
        shutil.rmtree(self.claude)
        self.e["CPU_GUARD_CLAUDE_DIR"] = self.claude
        r = self.sh("install.sh")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no Claude Code folder", r.stderr)
        self.assertFalse(os.path.exists(self.claude))

    def test_uninstall_without_a_trash_command_moves_into_the_users_trash(self):
        self.sh("install.sh")
        self.e["CPU_GUARD_TRASH"] = "move_to_trash"  # the script's own fallback, named explicitly (this Mac has /usr/bin/trash)
        r = self.sh("uninstall.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        mine = os.path.join(self.work, ".Trash")
        self.assertEqual(len(os.listdir(mine)), 4, os.listdir(mine))
        self.assertFalse(os.path.exists(os.path.join(self.claude, "scripts", "cpu-guard")))

    def test_help_and_version(self):
        for s in ("install.sh", "uninstall.sh"):
            self.assertEqual(self.sh(s, "--version").stdout.strip(), VERSION)
            r = self.sh(s, "--help")
            self.assertEqual(r.returncode, 0)
            self.assertIn("CPU Savior", r.stdout)

    def test_the_scripts_never_use_rm_or_touch_the_live_files(self):
        for s in ("install.sh", "uninstall.sh"):
            with open(os.path.join(ROOT, s)) as f:
                code = [l for l in f.read().splitlines() if not l.lstrip().startswith("#")]
            self.assertFalse([l for l in code if " rm " in " " + l + " " or "sync-claude-setup" in l and "printf" not in l], s)


if __name__ == "__main__":
    unittest.main()
