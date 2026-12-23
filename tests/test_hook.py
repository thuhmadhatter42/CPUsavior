import json
import os
import re
import resource
import shlex
import shutil
import subprocess
import time
import unittest
from unittest import mock

import helpers
from helpers import GuardCase, HOOK, CLI, PY, ROOT, TMPROOT, SPACELESS_ROOT

SESSION = "54a32719-1111-2222-3333-444455556666"
WALL_BUDGET_SECONDS = 10.0
CUTOFF_LINE = "door took more than 3 s"
FASTEST_CALL_SECONDS = 2.0


def child_cpu():
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    return u.ru_utime + u.ru_stime


def cutoffs(log):
    try:
        with open(log) as f:
            return f.read().count(CUTOFF_LINE)
    except OSError:
        return 0


def capped(n):
    granted = "${CPU_GUARD_JOBS:-%d}" % min(n, 4)
    return '"$((%s<%d?%s:%d))"' % (granted, n, granted, n)


def dq(text):
    return text.replace('"', '\\"').replace("$", "\\$")


CPU_LIMIT = helpers.soon(0.5)


class DoorCase(GuardCase):
    def setUp(self):
        GuardCase.setUp(self)
        self.env["CPU_GUARD_FAKE_SYSCTL"] = "hw.logicalcpu=10,hw.memsize=34359738368"

    def door(self, command, cwd=None, desc=None, env=None, stdin=None, path=None):
        data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": SESSION, "cwd": cwd or self.work,
                "tool_input": {"command": command}}
        if desc:
            data["tool_input"]["description"] = desc
        e = dict(self.env)
        e.update(env or {})
        if path is not None:
            e["PATH"] = path
        log = os.path.join(e["CPU_GUARD_HOME"], "logs", "door-errors.log")
        before = cutoffs(log)
        c0 = child_cpu()
        t0 = time.time()
        r = subprocess.run(["/bin/sh", HOOK], input=stdin if stdin is not None else json.dumps(data), capture_output=True, text=True, env=e, timeout=60)
        r.elapsed = time.time() - t0
        r.cpu = child_cpu() - c0
        r.wall_budget = WALL_BUDGET_SECONDS
        r.cut_off = cutoffs(log) - before
        r.out = json.loads(r.stdout) if r.stdout.strip() else None
        return r

    def assertFast(self, r):
        self.assertEqual(r.cut_off, 0, "the door hit its own cutoff and failed open")
        limit = CPU_LIMIT if r.cpu < CPU_LIMIT else max(CPU_LIMIT, 0.5 * helpers.slowness())
        self.assertLess(r.cpu, limit, "the door's own work must stay under half a CPU second of a MacBook core")
        self.assertLess(r.elapsed, r.wall_budget, "the door waited, not worked")

    def old_ninja_path(self):
        d = os.path.join(self.work, "old-ninja")
        os.makedirs(d, exist_ok=True)
        self.write(os.path.join("old-ninja", "ninja"), '#!/bin/sh\necho 1.10.0\n', 0o755)
        return d + os.pathsep + self.env["PATH"]

    def gated(self, command, **kw):
        r = self.door(command, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(r.out, "expected a deny for %r" % command)
        h = r.out["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PreToolUse")
        self.assertEqual(h["permissionDecision"], "deny")
        self.assertFast(r)
        reason = h["permissionDecisionReason"]
        line = reason.split("\n", 1)[1]
        self.assertTrue(line.startswith('__cg=$('), line)
        self.assertIn(" enter --holder $$ --lane ", line)
        return line, h

    def passes(self, command, **kw):
        r = self.door(command, **kw)
        self.assertEqual((r.returncode, r.stdout), (0, ""), "%r should pass: %s" % (command, r.stdout))
        self.assertFast(r)


class Speed(DoorCase):
    def test_the_fastest_of_several_calls_is_quick_gated_and_passing(self):
        for command in ("make", "echo hi"):
            runs = [self.door(command) for _ in range(3)]
            for r in runs:
                self.assertFast(r)
            self.assertLess(min(r.elapsed for r in runs), FASTEST_CALL_SECONDS, "every %r call was slow, so the door is" % command)


class Fixtures(DoorCase):
    def test_no_app_passes_heavy_commands_silently(self):
        for cmd in ("make", "swift build", "xcodebuild -scheme X build"):
            self.passes(cmd, env={"CPU_GUARD_APP": "absent"})

    def test_pass_throughs(self):
        for cmd in ('xcodebuild -list', 'xcodebuild -version', 'xcodebuild -showBuildSettings -scheme X',
                    'echo "make sure"', "echo 'xcodebuild build'", 'git commit -m "run make"',
                    "cat <<'EOF'\nmake all\nxcodebuild build\nEOF", "cat <<EOF > notes.txt\nswift build\nEOF\nls",
                    "ssh-rc js-mac-pro 'make'", "ssh js-mac-pro make -j8", "~/.claude/scripts/ssh-rc tb-mbp 'cd x && ./waf build'",
                    "ls -la", "git status", "npm install", "make -n", "make --version", "swift --version", "cargo fmt",
                    "cmake -S . -B build", "grep -rn make src", "# make all", "man make", 'python3 -c "print(1)"',
                    "cd build && ls", "go version", "yarn install", "npm run lint", "./scripts/deploy.sh", "xcrun --find clang"):
            self.passes(cmd)

    def test_browser_jobs_are_gated_without_j_edits(self):
        rs = "~/.claude/skills/real-search/scripts"
        incident = "timeout 100 python3 %s/render.py https://example.com/page" % rs
        for cmd in (incident, incident + " --max 1200", "python3 %s/render.py https://x.org --links" % rs,
                    "timeout -k 5 100 .venv/bin/python %s/render.py https://x.org" % rs,
                    "gtimeout 60 /usr/bin/python3.11 %s/render.py https://x.org" % rs,
                    "python3 %s/search.py google 'some query' --max 5" % rs,
                    "cd %s && python3 render.py https://x.org" % rs,
                    "npx playwright test", "npx -y playwright screenshot https://x.org out.png",
                    "playwright pdf https://x.org out.pdf", "playwright open https://x.org",
                    "pnpm exec playwright test", "node scripts/puppeteer-shot.js", "node /x/playwright/run.mjs"):
            line, _ = self.gated(cmd)
            self.assertTrue(line.split("; esac && ", 1)[1].startswith(cmd.split(" && ")[0]) or " && " in cmd, line)
        line, _ = self.gated(incident + " --max 1200")
        self.assertTrue(line.endswith(incident + " --max 1200"), line)
        line, _ = self.gated("npx playwright test -j 4")
        self.assertTrue(line.endswith("npx playwright test -j 4"), line)
        self.assertNotIn("CPU_GUARD_JOBS", line.split("; esac && ", 1)[1])

    def test_browser_look_alikes_pass(self):
        rs = "~/.claude/skills/real-search/scripts"
        for cmd in ("python3 render.py https://x.org", "python3 /tmp/other/render.py https://x.org", "echo render.py",
                    "grep playwright file", "npx playwright --version", "npx playwright install chromium",
                    "playwright --help", "python3 %s/search.py ddg 'q'" % rs, "python3 %s/search.py all 'q'" % rs,
                    "cat %s/render.py" % rs, "timeout 100 echo render.py", "node server.js",
                    "node -e \"require('playwright')\"", "npm install playwright", "echo 'npx playwright test'"):
            self.passes(cmd)

    def test_typescript_compiler_is_gated_through_every_runner(self):
        for cmd in ("tsc", "tsc -p .", "tsc --build", "tsc --noEmit -p tsconfig.json", "npx tsc", "npx -y tsc --noEmit",
                    "pnpm exec tsc", "yarn tsc", "bunx tsc", "npx vue-tsc --noEmit", "vue-tsc --noEmit", "pnpm dlx tsc",
                    "npx -p typescript tsc", "./node_modules/.bin/tsc -p .", "timeout 600 npx tsc",
                    "pnpm --filter app exec tsc", "pnpm -F app exec tsc", "pnpm --filter=app exec tsc", "yarn --cwd app tsc",
                    "yarn workspace app tsc", "npm --prefix app exec tsc", "npm --workspace app exec tsc", "npm -w app exec tsc",
                    "pnpm --dir app exec tsc", "pnpm -C app exec tsc", "pnpm --filter app exec vue-tsc --noEmit",
                    "node node_modules/typescript/bin/tsc", "node ./node_modules/vue-tsc/bin/vue-tsc.js --noEmit",
                    "corepack pnpm exec tsc", "corepack yarn tsc", "bun --cwd app x tsc",
                    "node --require x node_modules/typescript/bin/tsc", "node -r ts-node/register node_modules/typescript/bin/tsc -p .",
                    "node --import ./reg.mjs node_modules/typescript/bin/tsc", "node --loader ts-node/esm node_modules/typescript/bin/tsc",
                    "node --experimental-loader x node_modules/vue-tsc/bin/vue-tsc.js", "node --require=x node_modules/typescript/bin/tsc",
                    "yarn workspaces foreach exec tsc", "yarn workspaces foreach -A exec tsc", "yarn workspaces foreach --include app exec tsc"):
            line, _ = self.gated(cmd)
            self.assertNotIn("CPU_GUARD_JOBS", line.split("; esac && ", 1)[1])

    def test_typescript_help_and_version_calls_pass(self):
        for cmd in ("tsc --help", "tsc --version", "tsc -v", "tsc -h", "npx tsc --help", "npx tsc -v", "pnpm exec tsc --version",
                    "yarn tsc -v", "npx vue-tsc --help", "npm install typescript", "npx prettier --check .", "npx -p typescript tsc --version",
                    "pnpm --filter app exec tsc --help", "yarn workspace app tsc -v", "node node_modules/typescript/bin/tsc --version",
                    "corepack pnpm exec tsc -v", "node -e \"console.log(1)\""):
            self.passes(cmd)

    def test_typescript_help_flag_after_the_pass_through_marker_stays_gated(self):
        for cmd in ("tsc -- --help", "npm exec tsc -- --help", "npm run tsc -- --help", "pnpm exec tsc -- -v"):
            self.gated(cmd)

    def test_builds_are_found_after_runner_value_flags(self):
        for cmd in ("npm run build", "pnpm --filter app build", "pnpm --filter app run build", "yarn build", "yarn --cwd app build",
                    "yarn workspace app build", "npm --prefix app run build", "npm run --workspace app build",
                    "yarn workspaces foreach run build", "yarn workspaces foreach -A --include app run build:prod", "bun run build"):
            self.gated(cmd)

    def test_value_flag_values_are_not_read_as_builds_or_tools(self):
        for cmd in ("pnpm --filter app list", "pnpm --filter build list", "yarn --cwd build install", "yarn --cwd app install",
                    "npm --prefix build install", "npm run test", "pnpm --filter app test", "node -e \"1\"", "node -p \"1\"",
                    "node --eval \"tsc\"", "node --require x server.js", "node -r ts-node/register server.js",
                    "yarn workspaces list", "yarn workspaces foreach run test"):
            self.passes(cmd)

    def test_playwright_value_flags_do_not_hide_the_subcommand(self):
        for cmd in ("playwright --config x test", "npx playwright -c pw.config.ts test", "pnpm exec playwright --project chromium test",
                    "npx playwright --reporter list test", "playwright --workers 2 --grep foo test", "npx playwright --shard 1/3 test"):
            self.gated(cmd)
        for cmd in ("playwright --config test install", "playwright --config x install chromium", "npx playwright --grep test show-report"):
            self.passes(cmd)

    def test_prefix_wrappers_go_through_the_one_reader(self):
        for cmd in ("nice -n 5 make", "nice -5 make", "env -u X FOO=1 make", "env -i FOO=1 BAR=2 make", "caffeinate -t 60 -i make",
                    "caffeinate -i -w 5 make", "arch -arm64 make", "timeout -k 5 -s KILL 100 make", "gtimeout --signal=KILL 60 make",
                    "timeout 1.5m make", "time -p make", "command make", "nohup make", "xcrun -sdk macosx xcodebuild -scheme X",
                    "xcrun --toolchain x xcodebuild", "nice -n 5 env FOO=1 timeout 10 caffeinate -i make", "FOO=1 BAR=2 make"):
            self.gated(cmd)
        for cmd in ("nice -n 5 echo make", "env -u make echo hi", "timeout 100 echo make", "caffeinate -t make echo hi"):
            self.passes(cmd)

    def test_yarn_bare_since_takes_no_value_and_equals_form_does(self):
        for cmd in ("yarn workspaces foreach --since build", "yarn workspaces foreach --since run build",
                    "yarn workspaces foreach --since=main run build", "yarn workspaces foreach --since=main exec tsc",
                    "yarn workspaces foreach --since exec tsc", "yarn workspaces foreach --since tsc"):
            self.gated(cmd)
        for cmd in ("yarn workspaces foreach --since main run build", "yarn workspaces foreach --since main exec tsc",
                    "yarn workspaces foreach --since=main run test"):
            self.passes(cmd)

    def test_python_flags_go_through_the_one_reader(self):
        rs = "~/.claude/skills/real-search/scripts"
        for cmd in ("python3 -W ignore %s/render.py https://x.org" % rs, "python3 -X dev %s/render.py https://x.org" % rs,
                    "python3 -u -B %s/search.py google q" % rs, "python3 -W error -X utf8 %s/render.py https://x.org" % rs):
            self.gated(cmd)
        for cmd in ("python3 -m pytest", "python3 -m pytest tests/render.py", "python3 -c \"import sys\"", "python3 -cprint(1)",
                    "python3 -mpytest", "python3 -mrender %s/render.py" % rs, "python3 -cx %s/render.py" % rs, "python3 -m render %s/render.py" % rs, "python3 -W ignore -m pytest", "python3 script.py"):
            self.passes(cmd)

    def test_value_flags_of_runners_do_not_hide_the_tool(self):
        self.gated("pnpm --filter app exec playwright test")
        self.gated("yarn --cwd app playwright test")
        self.passes("pnpm --filter app exec playwright --version")

    def test_help_and_version_calls_pass(self):
        rs = "~/.claude/skills/real-search/scripts"
        for cmd in ("python3 %s/render.py --help" % rs, "python3 %s/render.py -h" % rs, "cd %s && python3 render.py --help" % rs,
                    "python3 %s/render.py https://x.org --help" % rs, "python3 %s/search.py google --help" % rs,
                    "npx playwright test --help", "node scripts/puppeteer-shot.js --version", "./build-app.sh --help",
                    "swift build --version", "cargo build -h", "go test -h", "cmake --build build --help",
                    "ninja --version", "ninja -n", "ninja --dry-run", "sh /x/build.sh -h", "npm run build --help"):
            self.passes(cmd)
        self.gated("python3 %s/render.py https://x.org" % rs)
        self.gated("python3 %s/render.py https://x.org --dry-run" % rs)
        self.gated("ctest -V")
        self.gated("swift build -v")

    def test_help_flag_after_the_pass_through_marker_is_still_gated(self):
        for cmd in ("swift build -- --help", "cargo run -- --help", "npm run build -- --help", "go test ./... -args -h",
                    "go test ./... -args --version", "make -- --help"):
            self.gated(cmd)

    def test_a_help_flag_beside_other_arguments_does_not_pass_a_build_script(self):
        for cmd in ("sh build-app.sh --release --help", "./build.sh --help -j8 release", "./build-app.sh --release --version",
                    "bash build.sh release -h", "timeout 600 ./build-app.sh --help --release", "pnpm run build --release --help",
                    "yarn build --watch --version", "xcodebuild -scheme X build --help", "./build.sh release --help > out.log"):
            self.gated(cmd)

    def test_help_alone_passes_a_build_script_with_redirects_and_shell_flags(self):
        for cmd in ("./build.sh --help 2>&1 | head -5", "./build.sh -h > out.log", "bash build.sh --help </dev/null",
                    "sh build-app.sh --help --version", "pnpm run build --help", "yarn build -h &>log"):
            self.passes(cmd)

    def test_shell_flags_before_a_build_script_still_gate_it(self):
        for cmd in ("bash -x build.sh release", "bash -eu -o pipefail build.sh", "bash -euo pipefail build.sh", "zsh -f build.sh",
                    "bash --norc build.sh", "env X=1 bash -x build.sh", "bash -O extglob build.sh", "bash +o posix build.sh",
                    "bash --rcfile my.rc build.sh", "bash --init-file my.rc ./build-app.sh", "dash -e build.sh", "ksh -x build.sh",
                    "bash -- build.sh", "bash -x /x/build.sh release -h"):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith(cmd), line)

    def test_shell_calls_that_run_no_build_script_pass(self):
        for cmd in ("bash -n build.sh", "bash -xn build.sh", "bash -o noexec build.sh", "bash -s build.sh", "bash -x deploy.sh",
                    "bash --rcfile build.sh other.sh", "bash -o pipefail test.sh", "bash -c 'echo build.sh'", "bash -x",
                    "bash -eu -o pipefail build.sh --help"):
            self.passes(cmd)

    def test_a_wrapper_is_known_by_its_basename_with_its_own_value_flags(self):
        for cmd in ("/usr/bin/env bash build.sh", "/usr/bin/nice make", "/usr/bin/nice -n 5 make", "xargs make",
                    "xargs -n 1 make", "xargs -0n 1 make", "xargs -I {} make -C {}", "/usr/bin/xargs -P 2 make",
                    "sudo make", "/usr/bin/sudo -u root make", "sudo -nu root make", "sudo -E FOO=1 make", "sudo --user root make"):
            self.gated(cmd)
        for cmd in ("sudo ls", "sudo -u make ls", "xargs -I make ls", "xargs rm", "/usr/bin/env ls", "sudo -h"):
            self.passes(cmd)

    def test_clustered_dry_run_flags_and_print_only_shell_calls_pass(self):
        for cmd in ("make -nj8", "make -knj 8", "gmake -sq", "ninja -nv", "ninja -vn", "bash --version build.sh",
                    "bash --help build.sh", "zsh -o no_exec build.sh", "zsh -o NO_EXEC build.sh", "zsh --no-exec build.sh",
                    "bash -eo noexec build.sh"):
            self.passes(cmd)
        for cmd in ("make -j8n", "make -Cnative", "make -f n.mk", "ninja -v", "ninja -Cnative", "ninja -dstats",
                    "bash +o noexec build.sh"):
            self.gated(cmd)

    def test_command_v_and_sudo_list_only_look_a_tool_up(self):
        for cmd in ("command -v make", "command -V make", "command -pv make", "which make", "type make", "hash make",
                    "command -v make >/dev/null 2>&1 || echo no", "sudo -l make", "sudo --list make"):
            self.passes(cmd)
        for cmd in ("command make -j8", "command -p make", "sudo -u lance make", "sudo -ulance make"):
            self.gated(cmd)

    def test_a_quoted_argument_that_starts_like_a_redirect_is_an_argument(self):
        for cmd in ("./build.sh '>release' --help", './build.sh "2>log" -h', "./build.sh \\>x --help"):
            self.gated(cmd)
        for cmd in ("./build.sh --help >'out file'", "./build.sh --help > 'out file'"):
            self.passes(cmd)

    def test_capital_v_is_not_a_help_flag(self):
        for cmd in ("./build.sh -V", "make -V", "make -V CC"):
            self.gated(cmd)

    def test_a_help_call_that_skips_a_custom_rule_is_logged(self):
        self.cli("rule", "add", "--comm", "ffmpeg")
        self.passes("ffmpeg --help")
        self.assertIn("skipping custom rule: ffmpeg --help", self.log_text("door-errors.log"))
        self.gated("ffmpeg -i a.wav b.mp3")

    def test_already_gated_is_left_alone(self):
        self.passes('eval "$(~/.claude/scripts/cpu-guard enter --holder $$ --lane x --who a --label b)" && make -j"$CPU_GUARD_JOBS"')
        self.passes("~/.claude/scripts/cpu-guard run --lane Jtools -- ./waf build")
        for folder in ("/a/od d", "/a/od d 'x'"):
            cli = shlex.quote(folder + "/bin/cpu-guard")
            self.passes("__cg=$(%s enter --holder $$ --lane x); eval \"$__cg\" && make" % cli)
            self.passes("%s run --lane x -- make" % cli)

    def test_heavy_commands_are_gated_and_capped(self):
        def J(n):
            return capped(n)

        j = '"${CPU_GUARD_JOBS:-4}"'
        cases = [
            ("make -j8 2>&1 | tail", ["make -j" + J(8) + " 2>&1 | tail"], ["-j8"]),
            ("cd x && ./waf build -j6", ["cd x && ./waf build -j" + J(6)], ["-j6"]),
            ("xcodebuild -scheme X build", ["xcodebuild -jobs " + j + " -scheme X build"], []),
            ("xcodebuild -scheme X -jobs 12 build", ["-jobs " + J(12) + " build"], ["12"]),
            ("swift build", ["swift build -j " + j], []),
            ("swift test --filter Foo", ["swift test -j " + j + " --filter Foo"], []),
            ("swift build -j 12", ["swift build -j " + J(12)], ["12"]),
            ("npm run build", ["npm run build"], []),
            ("pnpm build", ["pnpm build"], []),
            ("yarn build", ["yarn build"], []),
            ("./build-app.sh", ["./build-app.sh"], []),
            ("sh /x/scripts/build-slot.sh ./waf -j4 build", ["build-slot.sh ./waf -j" + J(4) + " build"], ["-j4"]),
            ("make -j", ["make -j " + j], []),
            ("make -j 8 all", ["make -j " + J(8) + " all"], [" 8 "]),
            ("make -j$(sysctl -n hw.ncpu)", ["make -j" + j], ["sysctl"]),
            ("make --jobs=16", ["make --jobs=" + J(16)], ["16"]),
            ("make --jobs 16", ["make --jobs " + J(16)], ["16"]),
            ("cmake --build build -j 12", ["cmake --build build -j " + J(12)], ["12"]),
            ("cmake --build build --parallel 12", ["--parallel " + J(12)], ["12"]),
            ("ninja", ["ninja -j " + j], []),
            ("ninja -j20 all", ["ninja -j" + J(20) + " all"], ["-j20"]),
            ("cargo build --release", ["cargo build --release"], []),
            ("cargo +nightly test", ["cargo +nightly test"], []),
            ("ctest -j8", ["ctest -j" + J(8)], ["-j8"]),
            ("go test ./...", ["go test -p " + j + " ./..."], []),
            ("time make", ["time make"], []),
            ("nice -n 5 make -j4", ["nice -n 5 make -j" + J(4)], ["-j4"]),
            ("FOO=1 make all", ["FOO=1 make all"], []),
            ("env CC=clang make", ["env CC=clang make"], []),
            ("caffeinate -i make", ["caffeinate -i make"], []),
            ("xcrun xcodebuild -scheme X", ["xcrun xcodebuild -jobs " + j + " -scheme X"], []),
            ("python3 waf build -j3", ["python3 waf build -j" + J(3)], ["-j3"]),
            ("python3 ./waf build", ["python3 ./waf build"], []),
            ("gmake -j4", ["gmake -j" + J(4)], ["-j4"]),
            ("npm run build:prod", ["npm run build:prod"], []),
            ("npm --prefix web run build", ["npm --prefix web run build"], []),
            ("(cd x && make)", ["(cd x && make)"], []),
            ("true && make; echo done", ["true && make; echo done"], []),
            ("if make; then echo ok; fi", ["if make; then"], []),
            ("make -j8 && make -j2 test", ["make -j" + J(8) + " && make -j" + J(2) + " test"], ["-j8", "-j2"]),
            ("echo go && xcodebuild build\nls", ["xcodebuild -jobs " + j + " build\nls"], []),
        ]
        for cmd, must, must_not in cases:
            line, _ = self.gated(cmd, path=self.old_ninja_path())
            for m in must:
                self.assertIn(m, line, "%r -> %s" % (cmd, line))
            for m in must_not:
                self.assertNotIn(m, re.sub(r"\$\(\([^)]*\)\)|\$\{CPU_GUARD_JOBS:-\d+\}", "J", line.split("&& ", 1)[1]), "%r -> %s" % (cmd, line))
            self.assertTrue(line.split("; esac && ", 1)[1].strip(), line)

    def test_a_command_inside_sh_c_is_gated_by_its_own_kind_and_capped_inside_its_quotes(self):
        j = '"${CPU_GUARD_JOBS:-4}"'
        for cmd, want in (('bash -c "make -j8 all"', 'bash -c "make -j%s all"' % dq(capped(8))),
                          ("sh -c 'cd x && make'", "sh -c 'cd x && make'"),
                          ('bash -lc "xcodebuild -scheme X build"', 'bash -lc "xcodebuild -jobs %s -scheme X build"' % dq(j)),
                          ('zsh -o pipefail -c "swift build"', 'zsh -o pipefail -c "swift build -j %s"' % dq(j)),
                          ('nohup bash -c "ninja" > log 2>&1', 'nohup bash -c "ninja -j %s" > log 2>&1' % dq(j)),
                          ('/bin/bash -c "./build-app.sh"', '/bin/bash -c "./build-app.sh"'),
                          ("bash -c \"sh -c 'cargo build'\"", "bash -c \"sh -c 'cargo build'\"")):
            line, _ = self.gated(cmd, path=self.old_ninja_path())
            self.assertTrue(line.endswith("; esac && " + want), line)
        for cmd in ('bash -c "echo make"', "bash -c 'ls -la'", "sh -c \"git commit -m 'run make'\"", "bash -x deploy.sh", "zsh -c"):
            self.passes(cmd)
        self.cli("rule", "add", "--comm", "ffmpeg")
        line, _ = self.gated("bash -c 'ffmpeg -i a.mov b.mp4'")
        self.assertIn("ffmpeg -i a.mov", line)

    def test_every_spelling_of_a_job_count_is_capped(self):
        j = '"${CPU_GUARD_JOBS:-4}"'
        for cmd, want in (("make --jobs", "make --jobs " + j), ("make --jobs all", "make --jobs %s all" % j),
                          ("make -kj", "make -kj " + j), ("make -kj64", "make -kj" + capped(64)),
                          ("make -kj 64 all", "make -kj %s all" % capped(64)), ("gmake -Bj64", "gmake -Bj" + capped(64)),
                          ("make -kj$(nproc) all", "make -kj%s all" % j), ("make -kj $(nproc)", "make -kj " + j),
                          ("make -j1", "make -j1"), ("make -kj 1", "make -kj 1"), ("make -fjobs.mk", "make -fjobs.mk"),
                          ("make -Ij8", "make -Ij8"), ("make -- -j64", "make -- -j64"), ("ninja -vj64", "ninja -vj" + capped(64)),
                          ("ninja -j0", "ninja -j" + j), ("waf build -vj 64", "waf build -vj " + capped(64)),
                          ("cargo build -vj64", "cargo build -vj" + capped(64)), ("cargo build -j=64", "cargo build -j=" + capped(64)),
                          ("cargo build -j -1", "cargo build -j " + j), ("cargo run -- -j 64", "cargo run -- -j 64"),
                          ("swift test --parallel", "swift test -j %s --parallel" % j),
                          ("cmake --build b --parallel", "cmake --build b --parallel " + j),
                          ("cmake --build b --parallel $(nproc)", "cmake --build b --parallel " + j),
                          ("cmake --build b --parallel --target x", "cmake --build b --parallel %s --target x" % j),
                          ("cmake --build b -- -kj64", "cmake --build b -- -kj" + capped(64)),
                          ("go build -p 64 ./...", "go build -p %s ./..." % capped(64)),
                          ("go test -p=64 ./...", "go test -p=%s ./..." % capped(64)),
                          ("ctest --parallel", "ctest --parallel " + j), ("ctest -j", "ctest -j " + j), ("ctest -j0", "ctest -j" + j),
                          ("bash -c 'ninja -j 100'", "bash -c 'ninja -j %s'" % capped(100)),
                          ("cmake --build . --parallel", "cmake --build . --parallel " + j),
                          ("go build", "go build -p " + j), ("go build -p 2 ./...", "go build -p %s ./..." % capped(2)),
                          ("go test ./x -args -p 9", "go test -p %s ./x -args -p 9" % j),
                          ("make && mkdir -p $(dirname a/b)", "make && mkdir -p $(dirname a/b)")):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + want), (cmd, line))

    def test_with_nothing_from_enter_a_count_is_the_smaller_of_typed_and_the_lane(self):
        self.write("show", '#!/bin/sh\necho "$*"\n', 0o755)
        for tool in ("make", "ninja", "ctest", "go"):
            os.symlink("show", os.path.join(self.work, tool))
        env = dict(self.env)
        env.pop("CPU_GUARD_JOBS", None)
        env["PATH"] = self.work + os.pathsep + env["PATH"]
        for cmd, want in (("make -j64", "-j4"), ("make -j2", "-j2"), ("ninja -j0", "-j4"), ("ctest -j0", "-j4"),
                          ("make --jobs", "--jobs 4"), ("echo a | xargs -P 64 -n 1 make", "a"),
                          ("go build -p 64", "build -p 4")):
            line, _ = self.gated(cmd)
            tail = line.split("; esac && ", 1)[1]
            self.assertNotIn(":-64", tail, cmd)
            for shell in ("sh", "bash", "zsh"):
                if not shutil.which(shell):
                    continue
                r = subprocess.run([shell, "-c", tail], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, want), (cmd, shell, r.stderr))

    def test_a_joining_ninja_gets_a_flag_only_without_the_jobserver(self):
        d = os.path.join(self.work, "bin")
        os.makedirs(d)
        self.write(os.path.join("bin", "ninja"), '#!/bin/sh\n[ "$1" = --version ] && { echo 1.13.0; exit; }\necho "args=[$*]"\n', 0o755)
        path = d + os.pathsep + self.env["PATH"]
        for cmd, joined, alone in (("ninja all", "args=[all]", "args=[-j4 all]"), ("sh -c 'ninja all'", "args=[all]", "args=[-j4 all]")):
            line, _ = self.gated(cmd, path=path)
            tail = line.split("; esac && ", 1)[1]
            for shell in ("sh", "bash", "zsh"):
                if not shutil.which(shell):
                    continue
                for extra, want in (({"CPU_GUARD_JOBSERVER": "fifo:/x", "CPU_GUARD_JOBS": "4"}, joined), ({}, alone)):
                    env = dict(self.env, PATH=path)
                    env.pop("CPU_GUARD_JOBS", None)
                    env.pop("CPU_GUARD_JOBSERVER", None)
                    env.update(extra)
                    r = subprocess.run([shell, "-c", ("export CPU_GUARD_JOBSERVER CPU_GUARD_JOBS; " if extra else "") + tail],
                                       capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
                    self.assertEqual((r.returncode, r.stdout.strip()), (0, want), (cmd, shell, tail, r.stderr))

    def test_env_i_is_handed_the_caps_like_sudo(self):
        line, _ = self.gated("env -i sh -c 'make -j64'")
        self.assertIn("env -i ${CPU_GUARD_JOBS:+CPU_GUARD_JOBS=", line)

    def test_an_inner_text_that_cannot_be_requoted_stays_as_typed_and_is_logged(self):
        for cmd in ("bash -c 'make -j '$N", "bash -c 'make -j6'\"4 $X\""):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + cmd), line)
        with open(os.path.join(self.home, "logs", "cpu-guard.log")) as f:
            self.assertEqual(f.read().count("cannot be rewritten safely"), 2)

    def test_the_odd_quoting_forms_are_capped(self):
        for cmd, want in (("sh -c make\\ -j64", "sh -c 'make -j%s'" % capped(64)), ("bash -c 'make -j '\"64\"", "bash -c 'make -j %s'" % capped(64)),
                          ("bash -c $'cd x\\nmake -j64\\n'", "bash -c $'cd x\\nmake -j%s\\n'" % capped(64)),
                          ('echo "$(make -j64)"', 'echo "$(make -j%s)"' % capped(64)), ('echo "`make -j64`"', 'echo "`make -j%s`"' % capped(64)),
                          ('X="$(cd "$(dirname "$0")" && make -j64 | tail -1)"', 'X="$(cd "$(dirname "$0")" && make -j%s | tail -1)"' % capped(64)),
                          ("make $(flags) -j64 all", "make $(flags) -j%s all" % capped(64)),
                          ('echo `printf "a\\n"; make -j64`', 'echo `printf "a\\n"; make -j%s`' % capped(64)), ("log=`cd a\\ b; make -j64`", "log=`cd a\\ b; make -j%s`" % capped(64)),
                          ("echo ${X:-$(make -j64)}", "echo ${X:-$(make -j%s)}" % capped(64)), ('echo "${X:-"$(make -j64)"}"', 'echo "${X:-"$(make -j%s)"}"' % capped(64)),
                          ("echo $(( $(make -j64) + 1 ))", "echo $(( $(make -j%s) + 1 ))" % capped(64)),
                          ("echo $(case a in a) make -j64;; esac)", "echo $(case a in a) make -j%s;; esac)" % capped(64)),
                          ('echo "$(case a in (a) make -j64;; esac)"', 'echo "$(case a in (a) make -j%s;; esac)"' % capped(64)),
                          ("uv run --with pytest-xdist pytest -n 64", "uv run --with pytest-xdist pytest -n " + capped(64)), ("poetry run make -j64", "poetry run make -j" + capped(64)),
                          ('bash -c "echo $(make -j64)"', 'bash -c "echo $(make -j%s)"' % capped(64))):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + want), (cmd, line))

    def test_a_text_that_only_mentions_a_build_passes(self):
        for cmd in ("git commit -m \"$(cat <<'EOF'\ndon't (panic\nmake -j8 \"all\"\nEOF\n)\"", 'echo "$(git log) make -j8"', "echo '$(make -j8)'",
                    'echo "\\$(make -j8)"', 'echo "$((3 + 4)) make"', "echo $'it\\'s; make -j8'", 'echo "$(ls # don\'t; make\n)"', 'X="$(echo make)"',
                    "pytest", "pytest -n 0", "pytest -n1", "pytest tests -k n8", "python3 -m pytest -q", "pytest -n 8 --collect-only", "MAKEFLAGS=-j8 ls", "uv run script.py", "uv pip install make", "uv run pytest",
                    'echo "$(echo case) make"', "echo \"${X:-it's} make\""):
            self.passes(cmd)

    def test_deep_and_broken_nesting_never_reaches_the_time_limit(self):
        for cmd in ('echo "$(' * 200 + "make", 'echo "$(' * 60 + "make" + ')"' * 60, "make " + "x$(a) " * 5000, "echo `" * 201 + "make", '"$(' * 5000, "$(" * 1000 + "make" + ")" * 1000):
            r = self.door(cmd)
            self.assertEqual((r.returncode, r.cut_off), (0, 0), cmd[:40])

    def test_settings_typed_on_the_command_are_capped(self):
        j = '"${CPU_GUARD_JOBS:-4}"'
        c = capped(64)
        for cmd, want in (("MAKEFLAGS=-j64 make", "MAKEFLAGS=-j%s make" % c), ('MAKEFLAGS="-k -j 64" make', 'MAKEFLAGS="-k -j %s" make' % c[1:-1]),
                          ("env MAKEFLAGS='-j64 -k' make", "env MAKEFLAGS='-j'%s' -k' make" % c), ("make MAKEFLAGS=-j all", "make MAKEFLAGS=-j%s all" % j),
                          ('export MAKEFLAGS="$MAKEFLAGS -j$(nproc)"; make', 'export MAKEFLAGS="$MAKEFLAGS -j%s"; make' % j[1:-1]),
                          ("CARGO_BUILD_JOBS=64 cargo build", "CARGO_BUILD_JOBS=%s cargo build" % c), ("JOBS=$(nproc) ./build.sh", "JOBS=%s ./build.sh" % j),
                          ("bash -c 'MAKEFLAGS=-j64 make'", "bash -c 'MAKEFLAGS=-j%s make'" % c), ('MAKEFLAGS=-j"64" make', "MAKEFLAGS=-j%s make" % c),
                          ('echo "MAKEFLAGS=-j64"; make', 'echo "MAKEFLAGS=-j64"; make'), ("MAKEFLAGS=-k make", "MAKEFLAGS=-k make"),
                          ("MAKEFLAGS=j64 make", "MAKEFLAGS=j%s make" % c), ("MAKEFLAGS+=' -j64' make", "MAKEFLAGS+=' -j'%s'' make" % c)):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + want), (cmd, line))

    def test_test_workers_are_capped(self):
        j = '"${CPU_GUARD_JOBS:-4}"'
        for cmd, want in (("pytest -n 64 tests", "pytest -n %s tests" % capped(64)), ("python3 -W ignore -m pytest -vn64", "python3 -W ignore -m pytest -vn" + capped(64)),
                          ("py.test -n auto", "py.test -n " + j), ("pytest --numprocesses=logical", "pytest --numprocesses=" + j),
                          ("swift test --parallel --num-workers 64", "swift test -j %s --parallel --num-workers %s" % (j, capped(64))),
                          ("xcodebuild test -parallel-testing-worker-count 64", "xcodebuild -jobs %s test -parallel-testing-worker-count %s" % (j, capped(64))),
                          ("xcodebuild test -maximum-parallel-testing-workers 64", "xcodebuild -jobs %s test -maximum-parallel-testing-workers %s" % (j, capped(64)))):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + want), (cmd, line))

    def test_a_count_in_a_variable_is_held_to_the_grant_and_never_raised(self):
        self.write("make", '#!/bin/sh\necho "$*"\n', 0o755)
        env = dict(self.env, PATH=self.work + os.pathsep + self.env["PATH"])
        env.pop("CPU_GUARD_JOBS", None)
        for form in ("make -j$N", 'make -j "$N"', "make --jobs=${N}", 'bash -c "make -j$N"', "export N; bash -c 'make -j$N'"):
            line, _ = self.gated(form)
            tail = line.split("; esac && ", 1)[1]
            for shell in ("sh", "bash", "zsh"):
                for typed, want in (("3", "3"), ("64", "4"), ("", "4"), ("0", "4"), ("auto", "4"), ("3x", "4")):
                    r = subprocess.run([shell, "-uc", "N=%s; " % typed + tail], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
                    self.assertEqual((r.returncode, re.sub(r"\D", "", r.stdout)), (0, want), (form, shell, typed, r.stdout, r.stderr))

    def test_real_make_stays_at_the_grant_in_every_shell(self):
        os.makedirs(os.path.join(self.work, "peak", "run"))
        names = " ".join("t%d" % i for i in range(8))
        self.write("Makefile", 'all: %s\n%s:\n\t@d=peak/run/$@.$$$$; mkdir $$d; ls peak/run | wc -l >> peak/n; sleep 0.3; rmdir $$d\n' % (names, names))
        for cmd, most in (("make --jobs", 4), ("make -kj64", 4), ("make -j2", 2), ("sh -c 'make -j'", 4), ('echo "$(make -j64)"', 4), ("MAKEFLAGS=-j64 make", 4), ("N=3; make -j$N", 3),
                          ("bash -c \"sh -c 'make -kj'\"", 4), ('sh -c "bash -c \\"make -j64\\""', 4),
                          ('env A=1 zsh -c "make --jobs && make -j2"', 4)):
            line, _ = self.gated(cmd)
            for shell in ("sh", "bash", "zsh"):
                if not shutil.which(shell):
                    continue
                count = os.path.join(self.work, "peak", "n")
                if os.path.exists(count):
                    os.remove(count)
                r = subprocess.run([shell, "-c", "export CPU_GUARD_JOBS=4; " + line.split("; esac && ", 1)[1]],
                                   capture_output=True, text=True, env=self.env, cwd=self.work, timeout=60)
                self.assertEqual(r.returncode, 0, (cmd, shell, r.stderr))
                with open(count) as f:
                    self.assertEqual(max(int(x) for x in f.read().split()), most, (cmd, shell))

    def test_quoted_text_is_never_rewritten(self):
        line, _ = self.gated('make -j8 CFLAGS="-j9 make" && echo "xcodebuild build -j7"')
        self.assertIn('-j%s CFLAGS="-j9 make"' % capped(8), line)
        self.assertIn('echo "xcodebuild build -j7"', line)

    def test_the_deny_text(self):
        line, h = self.gated("make -j8", desc="build the thing")
        reason = h["permissionDecisionReason"]
        self.assertIn("lane ", reason)
        self.assertIn("--who 54a32719", line)
        self.assertIn("--label 'build the thing'", line)
        self.assertIn("CPU Savior: you'll be #1 in line for 4 cores (nobody ahead); 8.0 free now; 0 running.", h["additionalContext"])
        self.assertIn(" enter --holder $$ --lane %s --cores 4 --mem 8 --kind make --who " % os.path.basename(self.work), line)
        self.assertIn("change --cores N", reason)
        self.assertIn("not in line until you send", h["additionalContext"])
        self.assertIn("do not retry", h["additionalContext"].lower())
        self.assertNotIn("run_in_background", h["additionalContext"])
        r = self.door("make")
        self.assertEqual(set(r.out), {"hookSpecificOutput"})
        self.assertEqual(set(r.out["hookSpecificOutput"]), {"hookEventName", "permissionDecision", "permissionDecisionReason", "additionalContext"})

    def test_label_falls_back_to_the_command_and_is_short(self):
        line, _ = self.gated("cd x && ./waf build " + "--flag " * 40)
        label = line.split("--label ", 1)[1].split(")")[0]
        self.assertLessEqual(len(label), 62)

    def test_the_door_shapes_a_label_with_the_clis_one_label_shaper(self):
        cli = helpers.load_cli_module()
        src = open(os.path.join(ROOT, "hooks", "cpu-guard-door.py")).read()
        self.assertIn("cli.lanes.clean_label(", src)
        self.assertNotIn("[:60]", src)
        desc = "line one\n\n   line  two " + "x" * 100
        line, _ = self.gated("make", desc=desc)
        label = shlex.split(line.split("--label ", 1)[1].split("); __cgrc")[0])[0]
        self.assertEqual(label, cli.lanes.clean_label(desc))
        self.assertEqual((len(label), label[:17]), (cli.lanes.LABEL_MAX, "line one line two"))

    def test_the_classifier_is_the_only_heavy_list(self):
        import io
        import sys
        door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_one_list")
        builtin = door._classify_builtin
        door._classify_builtin = lambda seg, i, cwd="": (door._builtin("zzqq", i, i) if seg[i].val == "zzqq" else builtin(seg, i, cwd))
        saved = sys.stdin, os.environ.get("CPU_GUARD_HOME")
        try:
            os.environ["CPU_GUARD_HOME"] = self.home
            sys.stdin = io.StringIO(json.dumps({"tool_name": "Bash", "session_id": SESSION, "cwd": self.work, "tool_input": {"command": "zzqq all"}}))
            out = door.run()
        finally:
            sys.stdin = saved[0]
            if saved[1] is None:
                os.environ.pop("CPU_GUARD_HOME", None)
            else:
                os.environ["CPU_GUARD_HOME"] = saved[1]
        self.assertIsNotNone(out)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertTrue(out["hookSpecificOutput"]["permissionDecisionReason"].endswith(" && zzqq all"))

    def test_not_a_bash_call_is_ignored(self):
        for data in ({"tool_name": "Read", "tool_input": {"command": "make"}}, {"tool_input": {"command": "make"}}):
            r = self.door("x", stdin=json.dumps(data))
            self.assertEqual((r.returncode, r.stdout), (0, ""), data)


class RareForms(DoorCase):
    def test_single_quotes_inside_braces_quote_only_where_the_shell_says_so(self):
        for cmd in ("echo ${X:-'$(make)'}", "x=${y#'$(make)'}", "echo ${X:-$'$(make)'}", "echo \"${y#'$(make)'}\"", "echo \"${y%%'`make`'}\"",
                    "echo \"${y/'$(make)'/z}\"", "echo \"${X:-${y#'$(make)'}}\""):
            self.passes(cmd)
        for cmd in ("echo \"${X:-'$(make)'}\"", "echo \"${X:='$(make)'}\"", "echo ${X:-\"'$(make)'\"}", "echo \"${#X}'$(make)'\"",
                    "echo \"${y#\\'$(make)\\'}\""):
            self.gated(cmd)

    def test_backquotes_and_a_subshell_after_dollar_paren_are_capped_and_run_as_typed(self):
        self.write("make", '#!/bin/sh\necho "args=[$*]"\n', 0o755)
        env = dict(self.env, PATH=self.work + os.pathsep + self.env["PATH"])
        for cmd, want in (("echo `make -j \\\\\n8`", "args=[-j 4]"), ("echo \"`make -j \\\\\n8`\"", "args=[-j 4]"),
                          ("echo `echo \\`make -j8\\` `", "args=[-j4]"), ("echo \"`echo \\`make -j8\\``\"", "args=[-j4]"),
                          ("echo $((make -j8) )", "args=[-j4]"), ("echo $((make -j8); (echo a))", "args=[-j4] a"),
                          ("echo `sh -c \"make -j8\"`", "args=[-j4]")):
            line, _ = self.gated(cmd)
            tail = line.split("; esac && ", 1)[1]
            for shell in ("sh", "bash", "zsh"):
                if not shutil.which(shell):
                    continue
                r = subprocess.run([shell, "-c", tail], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
                self.assertEqual(r.stdout.strip(), want, (shell, cmd, tail, r.stderr))
        for cmd in ("echo $(( 1 + (2) ))", "echo $(((1) + (2)))"):
            self.passes(cmd)

    def test_deep_and_long_nesting_is_read_without_recursion_or_the_cutoff(self):
        self.passes('"$(' * 3333)
        self.passes("$((" * 2000)
        self.passes('${a:-"' * 2000)
        for cmd in ('make; ' + '"$(' * 3333, '"$(' * 1000 + "make -j8" + ')"' * 1000, "make;" * 2500):
            self.gated(cmd)
        line, _ = self.gated('sh -c "$(' * 40 + "make" + ')"' * 40)
        self.assertNotIn("Error", self.log_text("door-errors.log"))


class LineLength(DoorCase):
    def test_busy_line_says_how_many_ahead_and_suggests_background(self):
        lane = os.path.basename(self.work)
        h = self.holder()
        self.cli("enter", "--lane", lane, "--holder", str(h.pid))
        _, ctx = self.gated("make")
        self.assertIn("you'll be #1 in line for 4 cores (nobody ahead); 4.0 free now; 1 running.", ctx["additionalContext"])
        self.assertIn("It starts at once.", ctx["additionalContext"])
        os.remove(os.path.join(self.home, "state.json"))
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        self.cli("enter", "--lane", lane, "--holder", str(h.pid))
        _, ctx = self.gated("make")
        self.assertIn("you'll be #1 in line for 4 cores (nobody ahead); 0.0 free now; 1 running.", ctx["additionalContext"])
        self.assertIn("run_in_background: true", ctx["additionalContext"])
        w = self.popen_cli("enter", "--lane", lane, "--holder", str(self.holder().pid))
        self.wait_until(lambda: self.status()["queue"])
        _, ctx = self.gated("make")
        self.assertIn("you'll be #2 in line for 4 cores (1 job ahead: t-2 %s); 0.0 free now" % lane, ctx["additionalContext"])
        w.terminate()

    def test_the_deny_text_names_cpu_busy_when_the_gate_holds_the_head(self):
        self.cli("pool", "set-load", "50")
        self.cli("enter", "--lane", "other", "--holder", str(self.holder().pid))
        _, ctx = self.gated("make", env={"CPU_GUARD_FAKE_CPU": "60,20,100"})
        self.assertIn("4.0 free now; waiting: CPU 80% busy, the load gate waits at 50%; 1 running.", ctx["additionalContext"])
        self.cli("pool", "set-load", "off")
        _, ctx = self.gated("make", env={"CPU_GUARD_FAKE_CPU": "60,20,100"})
        self.assertIn("(nobody ahead); 4.0 free now; 1 running.", ctx["additionalContext"])
        self.assertIn("It starts at once.", ctx["additionalContext"])

    def test_a_job_that_would_go_straight_in_has_nobody_ahead(self):
        self.cli("enter", "--lane", "other", "--holder", str(self.holder().pid))
        self.cli("pool", "set", "8")
        _, ctx = self.gated("make")
        self.assertIn("(nobody ahead)", ctx["additionalContext"])
        self.assertIn("It starts at once.", ctx["additionalContext"])

    def test_the_door_never_writes_state(self):
        self.gated("make")
        self.assertFalse(os.path.exists(os.path.join(self.home, "state.json")))


class Lanes(DoorCase):
    def lane_of(self, line):
        return line.split(" --lane ", 1)[1].split(" ", 1)[0].strip("'")

    def git(self, cwd, *args):
        subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"] + list(args),
                       check=True, capture_output=True, timeout=60)

    def test_plain_folder_uses_its_name(self):
        d = os.path.join(self.work, "plainfolder")
        os.makedirs(d)
        line, _ = self.gated("make", cwd=d)
        self.assertEqual(self.lane_of(line), "plainfolder")

    def test_git_repo_and_its_worktrees_share_the_main_repos_name(self):
        repo = os.path.join(self.work, "bigrepo")
        os.makedirs(repo)
        self.git(repo, "init")
        self.git(repo, "commit", "--allow-empty", "-m", "i")
        wt = os.path.join(self.work, "bigrepo-wt-fix")
        self.git(repo, "worktree", "add", wt, "-b", "fix")
        sub = os.path.join(wt, "deep", "er")
        os.makedirs(sub)
        for cwd in (repo, wt, sub):
            line, _ = self.gated("make", cwd=cwd)
            self.assertEqual(self.lane_of(line), "bigrepo", cwd)

    def test_the_lane_needs_no_git_process(self):
        repo = os.path.join(self.work, "bigrepo")
        os.makedirs(repo)
        self.git(repo, "init")
        self.git(repo, "commit", "--allow-empty", "-m", "i")
        wt = os.path.join(self.work, "bigrepo-wt-fix")
        self.git(repo, "worktree", "add", wt, "-b", "fix")
        sub = os.path.join(wt, "deep")
        os.makedirs(sub)
        for cwd in (repo, wt, sub):
            line, _ = self.gated("make", cwd=cwd, path=helpers.py_bin_dir())
            self.assertEqual(self.lane_of(line), "bigrepo", cwd)

    def test_derive_lane_reads_gits_files(self):
        cli = helpers.load_cli_module()
        plain = os.path.join(self.work, "plain")
        os.makedirs(plain)
        self.assertEqual(cli.lanes.derive_lane(plain), "plain")
        self.assertEqual(cli.lanes.derive_lane("/"), "default")
        os.makedirs(os.path.join(self.work, "super", ".git", "modules", "widget"))
        sm = os.path.join(self.work, "super", "widget")
        os.makedirs(sm)
        with open(os.path.join(sm, ".git"), "w") as f:
            f.write("gitdir: ../.git/modules/widget\n")
        self.assertEqual(cli.lanes.derive_lane(sm), "widget")
        wt_gitdir = os.path.join(self.work, "main.git", "worktrees", "x")
        os.makedirs(wt_gitdir)
        with open(os.path.join(wt_gitdir, "commondir"), "w") as f:
            f.write("../..\n")
        wt = os.path.join(self.work, "main-wt-x")
        os.makedirs(os.path.join(wt, "a"))
        with open(os.path.join(wt, ".git"), "w") as f:
            f.write("gitdir: %s\n" % wt_gitdir)
        self.assertEqual(cli.lanes.derive_lane(os.path.join(wt, "a")), "main")
        bare = os.path.join(self.work, "store.git")
        self.git(self.work, "init", "--bare", bare)
        self.assertEqual(cli.lanes.derive_lane(bare), "store")
        bad = os.path.join(self.work, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, ".git"), "w") as f:
            f.write("nonsense\n")
        with self.assertRaises(cli.errors.GuardError):
            cli.lanes.derive_lane(bad)
        self.assertEqual(cli.lanes.resolve_lane("forced", plain), "forced")
        self.assertEqual(cli.lanes.resolve_lane("  ", plain), "plain")

    def test_env_overrides_the_lane(self):
        line, _ = self.gated("make", env={"CPU_GUARD_LANE": "forced"})
        self.assertEqual(self.lane_of(line), "forced")
        line, _ = self.gated("CPU_GUARD_LANE=inline make")
        self.assertEqual(self.lane_of(line), "inline")

    def test_a_cd_before_the_heavy_command_picks_that_folders_lane(self):
        d = os.path.join(self.work, "target-proj")
        os.makedirs(d)
        line, _ = self.gated("cd %s && make" % shlex.quote(d))
        self.assertEqual(self.lane_of(line), "target-proj")
        line, _ = self.gated("cd target-proj && make")
        self.assertEqual(self.lane_of(line), "target-proj")

    def test_one_follower_of_cd_serves_the_classifier_and_the_lane(self):
        door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_cd")
        src = open(os.path.join(ROOT, "hooks", "cpu-guard-door.py")).read()
        self.assertEqual(src.count('("cd", "pushd")'), 1)
        self.assertNotIn("cdpath", src)
        seg = lambda c: door.tokenize(c)[0]
        for cmd, before, after in (("cd /a/b", "/x", "/a/b"), ("cd c", "/a/b", "/a/b/c"), ("cd ../d", "/a/b", "/a/d"), ("pushd /p", "/x", "/p"),
                                   ("cd ~/q", "/x", os.path.expanduser("~/q")), ("cd $HOME/q", "/x", os.path.expandvars("$HOME/q")),
                                   ("cd -", "/a", "/a"), ("cd $NOPE_UNSET/x", "/a", "/a"), ("cd /a*", "/a", "/a"), ("nice cd /z", "/a", "/z"),
                                   ("make", "/a", "/a"), ("cd", "/a", "/a"), ("cd rel", "", "rel")):
            self.assertEqual(door.follow_cd(seg(cmd), before), after, cmd)
        rs = "/nowhere/real-search/scripts"
        for cmd, hit in (("cd %s && python3 render.py https://x.org" % rs, True),
                         ("cd /nowhere/real-search && cd scripts && python3 render.py https://x.org", True),
                         ("cd $HOME/.claude/skills/real-search/scripts && python3 render.py https://x.org", True),
                         ("cd %s && cd /tmp/other && python3 render.py https://x.org" % rs, False),
                         ("cd %s && cd .. && cd .. && python3 render.py https://x.org" % rs, False),
                         ("cd %s; python3 render.py https://x.org" % rs, True),
                         ("python3 render.py https://x.org", False)):
            self.assertEqual(bool(door.analyze(cmd)[1]), hit, cmd)
        d = os.path.join(self.work, "a", "b")
        os.makedirs(d)
        segs = door.tokenize("cd a && cd b && make")
        self.assertEqual(door.effective_cwd(segs, 2, self.work), d)
        self.assertEqual(door.effective_cwd(door.tokenize("cd nope && make"), 1, self.work), self.work)
        line, _ = self.gated("cd a && cd b && make")
        self.assertEqual(self.lane_of(line), "b")

    def test_lane_name_with_a_quote_is_safe(self):
        d = os.path.join(self.work, "it's here")
        os.makedirs(d)
        line, _ = self.gated("make", cwd=d)
        self.assertIn("'it'\"'\"'s here'", line)


class FailOpen(DoorCase):
    def test_python_missing_exit_0_silent(self):
        r = self.door("make", path="/nonexistent")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def corrupt_still_gates_and_enter_heals(self, name, text):
        os.makedirs(self.home, exist_ok=True)
        path = os.path.join(self.home, name)
        with open(path, "w") as f:
            f.write(text)
        line, h = self.gated("make -j8")
        self.assertIn("could not be read", h["additionalContext"])
        err = self.log_text("door-errors.log")
        self.assertIn("could not read the line", err)
        self.assertIn("%s is corrupt" % name, err)
        with open(path) as f:
            self.assertEqual(f.read(), text, "the door never writes or moves a file")
        self.assertEqual([n for n in os.listdir(self.home) if ".corrupt-" in n], [])
        r = self.cli("enter", "--lane", "L", "--holder", str(self.holder().pid))
        self.assertIn("CPU_GUARD_TICKET=t-1", r.stdout, r.stderr)
        self.assertEqual(len([n for n in os.listdir(self.home) if n.startswith(name + ".corrupt-")]), 1)
        _, h = self.gated("make")
        self.assertIn("--cores 4 ", h["permissionDecisionReason"])
        self.assertIn("(nobody ahead)", h["additionalContext"])

    def test_corrupt_state_still_gates_logs_and_the_door_never_heals(self):
        self.corrupt_still_gates_and_enter_heals("state.json", '{"running": [broken')

    def test_corrupt_config_still_gates_logs_and_the_door_never_heals(self):
        self.corrupt_still_gates_and_enter_heals("config.json", "]]]")

    def test_garbage_input_passes_and_is_logged(self):
        r = self.door("x", stdin="this is not json")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertIn("door:", self.log_text("door-errors.log"))
        r = self.door("x", stdin="")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_missing_cli_passes_and_is_logged(self):
        lone = os.path.join(self.work, "lone", "hooks")
        os.makedirs(lone)
        for f in ("cpu-guard-door", "cpu-guard-door.py"):
            shutil.copy(os.path.join(ROOT, "hooks", f), lone)
        data = {"tool_name": "Bash", "session_id": SESSION, "cwd": self.work, "tool_input": {"command": "make"}}
        r = subprocess.run(["/bin/sh", os.path.join(lone, "cpu-guard-door")], input=json.dumps(data), capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        err = self.log_text("door-errors.log")
        self.assertIn("cpu-guard CLI not found beside the hook", err)
        self.assertIn("house log unavailable", err)

    def test_launcher_fails_open_but_loud_when_the_door_script_is_missing(self):
        lone = os.path.join(self.work, "lone2", "hooks")
        os.makedirs(lone)
        shutil.copy(os.path.join(ROOT, "hooks", "cpu-guard-door"), lone)
        data = {"tool_name": "Bash", "session_id": SESSION, "cwd": self.work, "tool_input": {"command": "make"}}
        launcher = os.path.join(lone, "cpu-guard-door")
        r = subprocess.run(["/bin/sh", launcher], input=json.dumps(data), capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        line = self.log_text("door-errors.log").strip()
        self.assertRegex(line, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d ERROR door: cpu-guard-door\.py is missing beside the launcher \(")
        self.assertIn("command passes ungated", line)
        subprocess.run(["/bin/sh", launcher], input=json.dumps(data), capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(len(self.log_text("door-errors.log").strip().splitlines()), 1)

    def test_launcher_fails_open_but_loud_without_python(self):
        nopy = os.path.join(self.work, "nopy")
        os.makedirs(nopy)
        for tool in ("find", "date", "mkdir"):
            os.symlink(shutil.which(tool), os.path.join(nopy, tool))
        env = dict(self.env, PATH=nopy)
        r = subprocess.run(["/bin/sh", HOOK], input="{}", capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertIn("ERROR door: python3 not found; command passes ungated", self.log_text("door-errors.log"))

    def test_the_cli_is_the_one_beside_the_hook_never_an_env_override(self):
        other = self.write("other-cli", "#!/bin/sh\nexit 0\n", 0o755)
        line, _ = self.gated("make", env={"CPU_GUARD_CLI": other})
        self.assertNotIn(other, line)
        self.assertIn(shlex.quote(os.path.join(ROOT, "bin", "cpu-guard")) + " enter", line)

    def test_door_errors_go_through_the_house_log(self):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"rules": ["garbage"]}, f)
        self.passes("echo hi")
        line = [l for l in self.log_text("door-errors.log").splitlines() if "malformed" in l][0]
        self.assertRegex(line, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d ERROR door: rule #0 is malformed")

    def test_door_and_cli_agree_on_the_data_folder(self):
        door = helpers.load_module(os.path.join(ROOT, "hooks", "cpu-guard-door.py"), "door_home")
        cli = helpers.load_cli_module()
        saved = os.environ.get("CPU_GUARD_HOME")
        try:
            os.environ["CPU_GUARD_HOME"] = self.home
            self.assertEqual(door.guard_home(), cli.home.guard_home())
            os.environ.pop("CPU_GUARD_HOME")
            with mock.patch.dict(os.environ, {"HOME": self.work}):
                self.assertEqual(door.guard_home(), cli.home.guard_home())
                self.assertEqual(door.guard_home(), os.path.join(self.work, ".cpu-guard"))
        finally:
            if saved is not None:
                os.environ["CPU_GUARD_HOME"] = saved

    def test_unwritable_home_passes_the_command(self):
        blocker = self.write("blocker", "x")
        r = self.door("make", env={"CPU_GUARD_HOME": os.path.join(blocker, "sub")})
        self.assertEqual(r.returncode, 0)
        self.assertIn(r.stdout.strip()[:1], ("", "{"))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class EndToEnd(DoorCase):
    home_root = SPACELESS_ROOT


    def fake_tools(self):
        d = os.path.join(self.work, "bin")
        os.makedirs(d, exist_ok=True)
        for tool in ("make", "xcodebuild", "swift"):
            p = os.path.join(d, tool)
            with open(p, "w") as f:
                f.write('#!/bin/sh\necho "%s args=[$*] MAKEFLAGS=[$MAKEFLAGS] JOBS=[$CPU_GUARD_JOBS] HELD=[$CPU_GUARD_HELD]"\n' % tool)
            os.chmod(p, 0o755)
        return d

    def test_the_line_for_each_wrapper_still_runs_and_carries_the_cap(self):
        d = self.fake_tools()
        with open(os.path.join(d, "sudo"), "w") as f:
            f.write('#!/bin/sh\nexec /usr/bin/env -u MAKEFLAGS "$@"\n')
        os.chmod(os.path.join(d, "sudo"), 0o755)
        for cmd, want in (("/usr/bin/env make -j64", "make args=[-j4]"), ("/usr/bin/nice make -j64", "make args=[-j4]"),
                          ("echo all | xargs make -j64", "make args=[-j4 all]"), ("sudo make -j64", "make args=[-j4] MAKEFLAGS=[-j4] JOBS=[4] HELD=[1]")):
            r = self.run_gated(cmd)
            self.assertEqual(r.returncode, 0, (cmd, r.stderr))
            self.assertIn(want, r.stdout, cmd)

    def run_gated(self, cmd, shell="bash"):
        line, _ = self.gated(cmd)
        env = dict(self.env)
        env["PATH"] = self.fake_tools() + os.pathsep + env["PATH"]
        r = subprocess.run([shell, "-c", line + "; echo status-inside-shell-done"], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
        return r

    def stubs(self):
        d = self.fake_tools()
        show = '#!/bin/sh\necho "%s args=[$*] MAKEFLAGS=[$MAKEFLAGS] JOBS=[$JOBS] CARGO=[$CARGO_BUILD_JOBS] CMAKE=[$CMAKE_BUILD_PARALLEL_LEVEL]"\n'
        for tool in ("make", "cargo", "cmake", "ninja", "waf", "build.sh"):
            self.write(os.path.join("bin", tool), show % tool, 0o755)
        self.write(os.path.join("bin", "sudo"), '''#!/bin/sh
set_in=""
while [ $# -gt 0 ]; do case "$1" in -u) shift 2;; --) shift; break;; -*) shift;; *=*) set_in="$set_in '$1'"; shift;; *) break;; esac; done
printf 'sudo argv=[%s] env=[%s]\\n' "$*" "$set_in"
eval "exec /usr/bin/env -i PATH=\\"\\$PATH\\" $set_in \\"\\$@\\""
''', 0o755)
        return d

    def ran(self, cmd, shell="bash", cores=None):
        line, _ = self.gated(cmd)
        if cores:
            line = line.replace("--cores 4 ", "--cores %d " % cores)
        env = dict(self.env)
        env["PATH"] = self.stubs() + os.pathsep + env["PATH"]
        r = subprocess.run([shell, "-c", line], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
        self.assertEqual(r.returncode, 0, (cmd, shell, line, r.stderr))
        self.assertEqual(self.status()["running"], [], cmd)
        return r.stdout

    def test_xargs_parallel_times_make_jobs_stays_inside_the_grant(self):
        four = "1\\n2\\n3\\n4\\n5\\n6\\n7\\n8"
        long_flag = subprocess.run(["xargs", "--max-procs=2", "true"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode == 0
        flags = [("-P 2", 2, 2), ("-P2", 2, 2), ("-0P 3", 3, 1), ("-P 16", 4, 1), ("-P 0", 4, 1)] + ([("--max-procs=2", 2, 2)] if long_flag else [])
        for shell in [s for s in ("bash", "zsh", "sh") if shutil.which(s)]:
            for flag, procs, each in flags:
                cmd = "printf '%s\\n' | tr '\\n' '\\0' | xargs %s -n 1 make -j8" % (four, flag)
                if "0P" not in flag:
                    cmd = "printf '%s\\n' | xargs %s -n 1 make -j8" % (four, flag)
                out = self.ran(cmd, shell)
                self.assertEqual(out.count("make args=[-j%d " % each), 8, (shell, flag, out))
                self.assertIn("MAKEFLAGS=[-j%d] JOBS=[%d] CARGO=[%d]" % (each, each, each), out, (shell, flag))
                line, _ = self.gated(cmd)
                shown = subprocess.run([shell, "-c", "CPU_GUARD_JOBS=4; echo " + line.split("| xargs ", 1)[1].split(" -n 1", 1)[0]],
                                       capture_output=True, text=True, timeout=60).stdout.strip()
                self.assertTrue(shown.endswith(str(procs)), (shell, flag, shown))

    def test_xargs_children_without_a_jobs_flag_are_capped_too(self):
        out = self.ran("echo a b | xargs -P 2 -n 1 make")
        self.assertEqual(out.count("MAKEFLAGS=[-j2] JOBS=[2]"), 2, out)
        out = self.ran("echo a | xargs -P 2 ninja")
        self.assertIn("ninja args=[-j2 a]", out)
        out = self.ran("echo a | xargs -P 2 -n 1 -- sh -c 'make'")
        self.assertIn("MAKEFLAGS=[-j2] JOBS=[2]", out)

    def test_xargs_forms_that_cannot_be_rewritten_are_gated_as_typed_and_logged(self):
        for cmd in ("echo a | xargs -P $(sysctl -n hw.ncpu) make -j8", 'echo a | xargs -P "$N" make -j8',
                    "echo a | xargs -P `nproc` make -j8", "echo a | xargs -P 2 xargs -P 3 make -j8"):
            line, _ = self.gated(cmd)
            self.assertTrue(line.endswith("; esac && " + cmd), line)
        self.assertIn("gated without a rewrite", self.log_text())

    def test_xargs_rewrite_runs_as_typed_when_the_guard_granted_nothing(self):
        line, _ = self.gated("echo a | xargs -P 2 -n 1 make")
        env = dict(self.env)
        env["PATH"] = self.stubs() + os.pathsep + env["PATH"]
        for shell in [s for s in ("bash", "zsh", "sh") if shutil.which(s)]:
            r = subprocess.run([shell, "-c", line.split("; esac && ", 1)[1]], capture_output=True, text=True, env=env, cwd=self.work, timeout=60)
            self.assertIn("make args=[a] MAKEFLAGS=[] JOBS=[]", r.stdout, (shell, r.stderr))

    def test_sudo_keeps_the_cap(self):
        caps = "MAKEFLAGS=[-j4] JOBS=[4] CARGO=[4] CMAKE=[4]"
        cases = (("sudo cmake --build out", "cmake args=[--build out -j4]"),
                 ("sudo cmake --build out --target x > /dev/stdout", "cmake args=[--build out --target x -j4]"),
                 ("sudo cargo build --release", "cargo args=[build -j4 --release]"),
                 ("sudo -u root ninja all", "ninja args=[-j4 all]"),
                 ("sudo -- waf build", "waf args=[-j4 build]"),
                 ("sudo cargo build -j 16", "cargo args=[build -j 4]"),
                 ("sudo ./bin/build.sh", "build.sh args=[]"),
                 ("sudo sh -c 'make'", "make args=[]"))
        for shell in [s for s in ("bash", "zsh", "sh") if shutil.which(s)]:
            for cmd, want in cases:
                self.stubs()
                out = self.ran(cmd, shell)
                self.assertIn(want + " " + caps, out, (shell, cmd, out))
        out = self.ran("echo a | xargs -P 2 sudo make")
        self.assertIn("make args=[a] MAKEFLAGS=[-j2] JOBS=[2]", out)

    def test_make_runs_capped_and_the_slot_is_released_afterwards(self):
        for shell in [s for s in ("bash", "zsh", "sh") if shutil.which(s)]:
            r = self.run_gated("make -j64 all", shell)
            self.assertEqual(r.returncode, 0, (shell, r.stderr))
            self.assertRegex(r.stdout, r"make args=\[-j4 all\] MAKEFLAGS=\[-j4 --jobserver-auth=fifo:\S+t-\d+\.fifo\] JOBS=\[4\] HELD=\[1\]", shell)
            self.assertIn("CPU Savior: you're in — t-", r.stderr)
            self.assertEqual(self.status()["running"], [], "%s: slot not released at exit" % shell)
            self.assertIn("release t-", self.log_text())

    def test_wrapped_builds_are_gated_and_show_in_status(self):
        d = self.fake_tools()
        for tool in ("cargo",):
            with open(os.path.join(d, tool), "w") as f:
                f.write("#!/bin/sh\nsleep 5\n")
            os.chmod(os.path.join(d, tool), 0o755)
        for tool in ("make", "swift"):
            with open(os.path.join(d, tool), "w") as f:
                f.write("#!/bin/sh\nsleep 5\n")
        with open(os.path.join(self.work, "build.sh"), "w") as f:
            f.write("#!/bin/sh\nsleep 5\n")
        os.makedirs(os.path.join(self.work, "sub"), exist_ok=True)
        shapes = ['make -j8', 'bash -c "make -j8"', "sh build.sh", 'sh -c "swift build"', "cd sub && make", "env FOO=1 cargo build"]
        for cmd in shapes:
            self.assertEqual(self.status()["running"] + self.status()["queue"], [], cmd)
            line, _ = self.gated(cmd)
            env = dict(self.env)
            env["PATH"] = d + os.pathsep + env["PATH"]
            p = self.spawn(["bash", "-c", line], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=self.work)
            self.wait_until(lambda: self.status()["running"] or self.status()["queue"])
            s = self.status()
            self.assertEqual(len(s["running"]) + len(s["queue"]), 1, (cmd, s))
            helpers.reap(p)
            self.wait_until(lambda: not self.status()["running"] and not self.status()["queue"])

    def test_xcodebuild_gets_its_jobs_flag(self):
        r = self.run_gated("xcodebuild -scheme X build")
        self.assertIn("xcodebuild args=[-jobs 4 -scheme X build]", r.stdout)
        r = self.run_gated("swift build -c release")
        self.assertIn("swift args=[build -j 4 -c release]", r.stdout)

    def test_cores_follow_the_lane_setting(self):
        self.cli("lane", "set", os.path.basename(self.work), "--cores", "2")
        r = self.run_gated("make -j64")
        self.assertRegex(r.stdout, r"make args=\[-j2\] MAKEFLAGS=\[-j2 --jobserver-auth=fifo:")

    def test_a_pipeline_and_chain_survive_the_gate(self):
        r = self.run_gated("make -j8 2>&1 | tail -n 1 && echo after")
        self.assertIn("make args=[-j4]", r.stdout)
        self.assertIn("after", r.stdout)

    def test_the_regated_command_is_not_denied_again(self):
        line, _ = self.gated("make")
        self.passes(line)

    def test_a_second_agent_waits_in_line_then_goes(self):
        lane = os.path.basename(self.work)
        self.env["CPU_GUARD_FAKE_CPU"] = "90,5,5"
        first = self.holder()
        self.cli("enter", "--lane", lane, "--holder", str(first.pid))
        line, h = self.gated("make")
        self.assertIn("you'll be #1 in line for 4 cores (nobody ahead); 0.0 free now; 1 running.", h["additionalContext"])
        env = dict(self.env)
        env["PATH"] = self.fake_tools() + os.pathsep + env["PATH"]
        p = self.spawn(["bash", "-c", line], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=self.work)
        self.wait_until(lambda: self.status()["queue"])
        time.sleep(0.5)
        self.assertIsNone(p.poll(), "must still be waiting")
        self.cli("leave", "--ticket", "t-1")
        out, err = p.communicate(timeout=15)
        self.assertIn("make args=", out)
        self.assertIn("CPU Savior: you're #1 in line for 4 cores (nobody ahead); 0.0 free now. t-2", err)
        self.assertIn("CPU Savior: you're in — t-2", err)


HOOK_PY = os.path.join(ROOT, "hooks", "cpu-guard-door.py")
PROBE = ("import atexit, json, runpy, sys\n"
         "atexit.register(lambda: print(json.dumps(sorted(m for m in sys.modules if m.startswith('cpuguard')))))\n"
         "sys.argv = [%r]\n"
         "runpy.run_path(%r, run_name='__main__')\n")


class AppCheckFirst(DoorCase):
    def loaded(self, state, command="make -j8"):
        self.env["CPU_GUARD_APP"] = state
        data = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": SESSION, "cwd": self.work,
                           "tool_input": {"command": command}})
        r = subprocess.run([PY, "-c", PROBE % (HOOK_PY, HOOK_PY)], input=data, capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r, json.loads(r.stdout.strip().splitlines()[-1])

    def test_without_the_app_the_full_cli_is_never_imported(self):
        r, mods = self.loaded("absent")
        self.assertIn("cpuguard.savior", mods)
        self.assertNotIn("cpuguard.main", mods)
        self.assertNotIn("cpuguard.cmd.run", mods)
        self.assertEqual(r.stderr, "")

    def test_with_the_app_the_gate_is_loaded_and_answers(self):
        r, mods = self.loaded("running")
        self.assertIn("cpuguard.main", mods)
        self.assertIn('"permissionDecision": "deny"', r.stdout)

    def test_a_failed_early_check_fails_open_with_a_logged_line(self):
        tree = os.path.join(self.work, "tree")
        shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(tree, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(ROOT, "bin"), os.path.join(tree, "bin"))
        shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(tree, "hooks"))
        with open(os.path.join(tree, "lib", "cpuguard", "savior.py"), "a") as f:
            f.write("\nimport a044_missing_module_for_the_test\n")
        self.env["CPU_GUARD_APP"] = "running"
        data = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": SESSION, "cwd": self.work,
                           "tool_input": {"command": "make -j8"}})
        r = subprocess.run([PY, os.path.join(tree, "hooks", "cpu-guard-door.py")], input=data, capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        with open(os.path.join(self.home, "logs", "door-errors.log")) as f:
            text = f.read()
        self.assertIn("a044_missing_module_for_the_test", text)
        self.assertIn("command passes ungated", text)


STUB = """#!/bin/sh
[ "$1" = --version ] && { echo 1.12.1; exit 0; }
line=${0##*/}
for a; do line="$line|$a"; done
printf '%s\n' "$line"
"""


class RewrittenLineKeepsItsOwnLimit(DoorCase):
    CASES = (("make -j8", "make|-j3"), ("make -j", "make|-j|3"), ("make -j 5 all", "make|-j|3|all"), ("ninja", "ninja|-j|3"),
             ("swift build", "swift|build|-j|3"), ("xcodebuild -scheme X", "xcodebuild|-jobs|3|-scheme|X"),
             ("cargo build -j 7", "cargo|build|-j|3"), ("cargo build --jobs=6", "cargo|build|--jobs=3"),
             ("make -j$(sysctl -n hw.ncpu)", "make|-j3"), ("sudo make -j8", "make|-j3"), ("sudo ninja", "ninja|-j3"),
             ("echo a a a a | xargs -n 1 -P4 make -j4", "make|-j1|a\nmake|-j1|a\nmake|-j1|a\nmake|-j1|a"),
             ("echo a | xargs -P0 make", "make|a"), ("echo a | xargs -P0 make -j8", "make|-j1|a"))

    def setUp(self):
        DoorCase.setUp(self)
        self.bin = os.path.join(self.work, "bin")
        os.makedirs(self.bin)
        for tool in ("make", "ninja", "swift", "xcodebuild", "cargo"):
            self.write(os.path.join("bin", tool), STUB, 0o755)
        self.write(os.path.join("bin", "sudo"), '#!/bin/sh\nexec "$@"\n', 0o755)
        self.env["PATH"] = self.bin + os.pathsep + self.env["PATH"]
        self.flag = os.path.join(self.work, "app-flag")
        open(self.flag, "w").close()
        self.env["CPU_GUARD_APP"] = "file:" + self.flag
        self.assertEqual(self.cli("lane", "set", "L", "--cores", "3").returncode, 0)
        self.shells = [s for s in ("sh", "bash", "zsh") if shutil.which(s)]
        self.assertEqual(self.shells, ["sh", "bash", "zsh"])

    def lines(self):
        return [(cmd, want, self.gated(cmd, env={"CPU_GUARD_LANE": "L"})[0]) for cmd, want in self.CASES]

    def shell(self, shell, line):
        return self.spawn([shell, "-c", line], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env, cwd=self.work)

    def check(self, shell, line, want, cmd):
        p = self.shell(shell, line)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out.strip()), (0, want), (shell, cmd, line, err))

    def test_a_double_dash_after_env_i_stays_before_the_caps(self):
        make = "'%s'" % os.path.join(self.bin, "make")
        for cmd in ("env -i -- %s -j8" % make, "env - -- %s -j8" % make, "sudo -- %s -j8" % make):
            line = self.gated(cmd, env={"CPU_GUARD_LANE": "L"})[0]
            for shell in self.shells:
                if cmd.startswith("sudo"):
                    self.assertIn("} -- %s" % make, line)
                else:
                    self.check(shell, line, "make|-j3", cmd)

    def test_the_app_quits_before_enter(self):
        lines = self.lines()
        os.remove(self.flag)
        for cmd, want, line in lines:
            for shell in self.shells:
                self.check(shell, line, want, cmd)

    def test_a_silent_enter_leaves_no_empty_value_in_the_xargs_count(self):
        line = self.gated("echo a | xargs -P 0 make -j8", env={"CPU_GUARD_LANE": "L"})[0]
        self.assertIn('-P "${CPU_GUARD_JOBS:-3}"', line)
        self.assertNotIn(":-0}", line)

    def test_enter_crashes(self):
        lines = self.lines()
        crash = self.write("crash", '#!/bin/sh\necho "Traceback: boom" >&2\nexit 1\n', 0o755)
        for cmd, want, line in lines:
            broken = "__cg=$(" + shlex.quote(crash) + " enter " + line.split(" enter ", 1)[1]
            for shell in self.shells:
                self.check(shell, broken, want, cmd)

    def test_the_app_quits_while_the_shell_waits_in_line(self):
        self.env["CPU_GUARD_APP_GONE"] = "1"
        lines = [x for x in self.lines() if x[0] in ("make -j8", "ninja", "swift build", "xcodebuild -scheme X", "cargo build -j 7")]
        self.assertEqual(self.cli("pool", "set", "1").returncode, 0)
        self.assertEqual(self.cli("pool", "set-ceiling", "1.0").returncode, 0)
        for cmd, want, line in lines:
            for shell in self.shells:
                open(self.flag, "w").close()
                holder = self.popen_cli("run", "--lane", "H", "--cores", "1", "--", "sleep", "30")
                self.wait_until(lambda: self.status()["running"])
                p = self.shell(shell, line)
                self.wait_until(lambda: self.status()["queue"])
                os.remove(self.flag)
                out, err = p.communicate(timeout=60)
                self.assertEqual((p.returncode, out.strip()), (0, want), (shell, cmd, err))
                helpers.reap(holder)
                self.wait_until(lambda: not self.status()["running"])


if __name__ == "__main__":
    unittest.main()
