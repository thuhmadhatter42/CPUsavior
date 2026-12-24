import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import ROOT, TMPROOT, VERSION

APP_DIR = os.path.join(ROOT, "app")
SCRIPTS = os.path.join(APP_DIR, "scripts")
APP_ID = "Developer ID Application: J Shriver (9WTFGV63S2)"
PKG_ID = "Developer ID Installer: J Shriver (9WTFGV63S2)"

CODESIGN_STUB = r'''#!/bin/bash
echo "codesign $*" >> "$CALL_LOG"
last="${@: -1}"
case "$1" in
  --force) [ "$last" = "${STUB_SIGN_FAILS:-}" ] && { echo "errSecInternalComponent" >&2; exit 1; }; exit 0 ;;
  --verify) exit "${STUB_VERIFY_RC:-0}" ;;
  -dvv)
    echo "CodeDirectory v=20500 size=1 flags=${STUB_FLAGS:-0x10000(runtime)} hashes=1+1 location=embedded" >&2
    echo "Authority=${STUB_AUTHORITY:-Developer ID Application: J Shriver (9WTFGV63S2)}" >&2
    [ -n "${STUB_NO_TIMESTAMP:-}" ] || echo "Timestamp=22 Dec 2026 at 03:00:00" >&2
    echo "TeamIdentifier=${STUB_TEAM:-9WTFGV63S2}" >&2 ;;
esac
'''

PKGUTIL_STUB = r'''#!/bin/bash
if [ "$1" = --check-signature ] && [ -n "${STUB_SIGNER:-}" ]; then
  printf 'Package "x":\n   Certificate Chain:\n    1. %s\n' "$STUB_SIGNER"; exit 0
fi
exec /usr/sbin/pkgutil "$@"
'''

XCRUN_STUB = r'''#!/bin/bash
echo "xcrun $*" >> "$CALL_LOG"
case "$1 $2" in
  "notarytool submit")
    echo "{\"id\":\"abc-123\",\"status\":\"${STUB_STATUS:-Accepted}\"}"; exit "${STUB_SUBMIT_RC:-0}" ;;
  "notarytool log") echo "the reason Apple gave" ;;
  "stapler staple") exit "${STUB_STAPLE_RC:-0}" ;;
  "stapler validate") exit "${STUB_VALIDATE_RC:-0}" ;;
  *) echo "unexpected xcrun $*" >&2; exit 99 ;;
esac
'''

SPCTL_STUB = r'''#!/bin/bash
echo "spctl $*" >> "$CALL_LOG"
echo "${@: -1}: ${STUB_VERDICT:-accepted}" >&2
echo "source=${STUB_SOURCE:-Notarized Developer ID}" >&2
exit "${STUB_SPCTL_RC:-0}"
'''

PKGBUILD_DROPS_SIGNING = r'''#!/bin/bash
args=()
while [ $# -gt 0 ]; do
  case "$1" in --sign) shift 2 ;; --timestamp) shift ;; *) args+=("$1"); shift ;; esac
done
exec /usr/bin/pkgbuild "${args[@]}"
'''

FAKE_BUILD_APP = r'''#!/bin/bash
app="$CPU_GUARD_BUILD/app/CPU Savior.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources/claude-connect"
printf '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>com.test.fake</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleExecutable</key><string>CPU Savior</string><key>CFBundleShortVersionString</key><string>%s</string></dict></plist>\n' "$FAKE_VERSION" > "$app/Info.plist"
echo x > "$app/MacOS/CPU Savior"
echo x > "$app/Resources/claude-connect/install.sh"
'''

HARNESS_C = r'''#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
extern char **environ;
int main(int argc, char **argv) {
    pid_t pid; int status;
    if (argc < 2 || posix_spawn(&pid, argv[1], 0, 0, argv + 1, environ) != 0) { perror("spawn"); return 127; }
    if (waitpid(pid, &status, 0) != pid) { perror("wait"); return 127; }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128;
}
'''


def write(path, body, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, mode)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="signing-test-", dir=TMPROOT)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "calls.log")
        for name, body in (("codesign", CODESIGN_STUB), ("pkgutil", PKGUTIL_STUB), ("xcrun", XCRUN_STUB), ("spctl", SPCTL_STUB)):
            write(os.path.join(self.bin, name), body)
        write(self.log, "", 0o644)

    def env(self, **extra):
        env = {"PATH": "%s:/usr/bin:/bin:/usr/sbin" % self.bin, "HOME": self.tmp, "CALL_LOG": self.log,
               "TMPDIR": self.tmp, "CPU_GUARD_BUILD": os.path.join(self.tmp, "out")}
        env.update(extra)
        return env

    def calls(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def fn(self, call, *args, **env):
        script = '. "%s/release.conf"; . "%s/signing.sh"; %s "$@"' % (SCRIPTS, SCRIPTS, call)
        return subprocess.run(["/bin/bash", "-c", script, "bash"] + list(args), capture_output=True, text=True,
                              env=self.env(**env), timeout=60)

    def bundle(self):
        app = os.path.join(self.tmp, "Fake.bundle")
        b = os.path.join(app, "Contents", "Frameworks", "Sparkle.framework", "Versions", "B")
        for rel in ("XPCServices/Installer.xpc/Contents/MacOS/Installer", "XPCServices/Downloader.xpc/Contents/MacOS/Downloader",
                    "Autoupdate", "Updater.app/Contents/MacOS/Updater", "Sparkle"):
            p = os.path.join(b, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copy("/usr/bin/true", p)
        for rel in ("MacOS/Main", "Helpers/extra"):
            p = os.path.join(app, "Contents", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copy("/usr/bin/true", p)
        write(os.path.join(app, "Contents", "Info.plist"),
              '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleExecutable</key><string>Main</string></dict></plist>', 0o644)
        write(os.path.join(app, "Contents", "Resources", "install.sh"), "#!/bin/sh\n")
        return app


class SignAppTest(Base):
    def test_signs_inside_out_with_runtime_and_timestamp(self):
        app = self.bundle()
        r = self.fn("sign_app", app)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        for c in calls:
            self.assertIn("--force --options runtime --timestamp --sign %s " % APP_ID, c)
            self.assertNotIn("--deep", c)
            self.assertNotIn("--entitlements ", c)
        tails = [c[c.index(app) + len(app):] for c in calls]
        sp = "/Contents/Frameworks/Sparkle.framework"
        self.assertEqual(tails, [sp + "/Versions/B/XPCServices/Installer.xpc", sp + "/Versions/B/XPCServices/Downloader.xpc",
                                 sp + "/Versions/B/Autoupdate", sp + "/Versions/B/Updater.app", sp, "/Contents/Helpers/extra", ""])
        self.assertIn("--preserve-metadata=entitlements", calls[1])

    def test_a_missing_sparkle_part_stops_before_signing(self):
        app = self.bundle()
        os.remove(os.path.join(app, "Contents", "Frameworks", "Sparkle.framework", "Versions", "B", "Autoupdate"))
        r = self.fn("sign_app", app)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Sparkle has no", r.stdout)
        self.assertEqual(self.calls(), [])

    def test_a_failed_signature_stops_the_chain(self):
        app = self.bundle()
        bad = os.path.join(app, "Contents", "Frameworks", "Sparkle.framework", "Versions", "B", "Autoupdate")
        r = self.fn("sign_app", app, STUB_SIGN_FAILS=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("codesign failed: %s" % bad, r.stdout)
        self.assertIn("errSecInternalComponent", r.stderr)
        self.assertEqual(len(self.calls()), 3)


class SignedAppCheckTest(Base):
    def refuses(self, expect, **env):
        r = self.fn("check_signed_app", self.bundle(), **env)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn(expect, r.stdout)

    def test_good(self):
        r = self.fn("check_signed_app", self.bundle())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("codesign -dvv")]), 7, "every Mach-O is read")

    def test_broken_seal(self):
        self.refuses("fails codesign --verify", STUB_VERIFY_RC="1")

    def test_ad_hoc(self):
        self.refuses("not signed with a Developer ID", STUB_AUTHORITY="none")

    def test_other_team(self):
        self.refuses("not signed by team", STUB_TEAM="AAAAAAAAAA")

    def test_no_hardened_runtime(self):
        self.refuses("no hardened runtime", STUB_FLAGS="0x0(none)")

    def test_no_timestamp(self):
        self.refuses("no secure timestamp", STUB_NO_TIMESTAMP="1")


class PackageCheckTest(Base):
    def unsigned_pkg(self):
        root = os.path.join(self.tmp, "root")
        write(os.path.join(root, "Applications", "x.txt"), "x", 0o644)
        pkg = os.path.join(self.tmp, "CPU Savior-%s.pkg" % VERSION)
        subprocess.run(["/usr/bin/pkgbuild", "--root", root, "--identifier", "com.test.pkg", "--version", "1",
                        "--install-location", "/", pkg], check=True, capture_output=True, timeout=60)
        return pkg

    def notarize(self, **env):
        return subprocess.run(["/bin/bash", os.path.join(SCRIPTS, "notarize.sh"), "--pkg", self.unsigned_pkg()],
                              capture_output=True, text=True, env=self.env(**env), timeout=60)

    def log_text(self):
        with open(os.path.join(self.tmp, "out", "logs", "notarize.log")) as f:
            return f.read()

    def test_an_unsigned_pkg_is_refused(self):
        r = self.fn("check_signed_pkg", self.unsigned_pkg())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not signed", r.stdout)

    def test_another_signer_is_refused(self):
        r = self.fn("check_signed_pkg", self.unsigned_pkg(), STUB_SIGNER="Developer ID Installer: Somebody (AAAAAAAAAA)")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not signed by", r.stdout)

    def test_notarize_good(self):
        r = self.notarize(STUB_SIGNER=PKG_ID)
        self.assertEqual(r.returncode, 0, r.stderr)
        steps = [" ".join(c.split()[:3]) for c in self.calls()]
        self.assertEqual(steps[:3], ["xcrun notarytool submit", "xcrun stapler staple", "xcrun stapler validate"])
        self.assertIn("--keychain-profile artemis-notary --wait --timeout 2700s", self.calls()[0])
        self.assertIn("submission abc-123", self.log_text())

    def notarize_refuses(self, expect, **env):
        r = self.notarize(**env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(expect, r.stderr)
        self.assertIn("FAIL", self.log_text())
        return self.calls()

    def test_notarize_never_submits_an_unsigned_pkg(self):
        self.assertEqual(self.notarize_refuses("is not signed"), [])

    def test_notarize_invalid_reads_the_log_and_staples_nothing(self):
        calls = self.notarize_refuses("did not accept", STUB_SIGNER=PKG_ID, STUB_STATUS="Invalid")
        self.assertTrue(any(c.startswith("xcrun notarytool log abc-123") for c in calls))
        self.assertFalse(any("stapler" in c for c in calls))
        self.assertIn("the reason Apple gave", self.log_text())

    def test_notarize_submit_error(self):
        self.notarize_refuses("did not accept", STUB_SIGNER=PKG_ID, STUB_SUBMIT_RC="1")

    def test_notarize_staple_fails(self):
        self.notarize_refuses("stapling", STUB_SIGNER=PKG_ID, STUB_STAPLE_RC="65")

    def test_notarize_gatekeeper_rejects(self):
        self.notarize_refuses("does not accept", STUB_SIGNER=PKG_ID, STUB_SPCTL_RC="3", STUB_VERDICT="rejected")

    def test_notarize_accepted_but_not_notarized_source(self):
        self.notarize_refuses("does not call", STUB_SIGNER=PKG_ID, STUB_SOURCE="Developer ID")


class BuildPkgGateTest(Base):
    def test_a_pkg_without_the_signature_dies(self):
        repo = os.path.join(self.tmp, "repo")
        scripts = os.path.join(repo, "app", "scripts")
        os.makedirs(scripts)
        shutil.copy(os.path.join(APP_DIR, "make-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "make-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), PKGBUILD_DROPS_SIGNING)
        r = subprocess.run(["/bin/bash", os.path.join(repo, "app", "make-pkg.sh")], capture_output=True, text=True,
                           env=self.env(FAKE_VERSION=VERSION), timeout=120)
        out = os.path.join(self.tmp, "out")
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("is not signed", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(out, "CPU Savior-%s.pkg" % VERSION)), "nothing to publish is left")
        with open(os.path.join(out, "logs", "make-pkg.log")) as f:
            self.assertIn("FAIL", f.read())


class BuildPkgInnerAppTest(Base):
    def test_a_failed_inner_app_check_leaves_no_pkg_under_the_release_name(self):
        repo = os.path.join(self.tmp, "repo")
        scripts = os.path.join(repo, "app", "scripts")
        os.makedirs(scripts)
        shutil.copy(os.path.join(APP_DIR, "make-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "make-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), PKGBUILD_DROPS_SIGNING)
        r = subprocess.run(["/bin/bash", os.path.join(repo, "app", "make-pkg.sh")], capture_output=True, text=True,
                           env=self.env(FAKE_VERSION=VERSION, STUB_SIGNER=PKG_ID, STUB_VERIFY_RC="1"), timeout=120)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("the app inside the package", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out", "CPU Savior-%s.pkg" % VERSION)))


HUNG_STUB = '#!/bin/bash\necho $$ > "$HOME/hung.pid"\nexec /bin/sleep 60\n'

PARENT_STUB = '#!/bin/bash\n/bin/sleep 60 &\necho $! > "$HOME/child.pid"\necho $$ > "$HOME/hung.pid"\nwait\n'

PKGBUILD_HANGS_SIGNING = r'''#!/bin/bash
case " $* " in *" --sign "*) echo $$ > "$HOME/hung.pid"; exec /bin/sleep 60 ;; esac
exec /usr/bin/pkgbuild "$@"
'''

CALL_STUB = '#!/bin/bash\necho "%s $*" >> "$CALL_LOG"\n'

HELD_LINE = "start me without `cpu-guard run`, I book my own slots"
GUARD_VARS = (("CPU_GUARD_HELD", "1"), ("CPU_GUARD_TICKET", "t-9"), ("CPU_GUARD_JOBSERVER", "fifo:/x"))


class HangBase(Base):
    def pid(self, name):
        with open(os.path.join(self.tmp, name)) as f:
            return int(f.read())

    def assert_gone(self, name):
        pid = self.pid(name)
        end = time.time() + 5
        while time.time() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        os.kill(pid, signal.SIGKILL)
        self.fail("%s %d was left running" % (name, pid))

    def quick(self, run, limit=30):
        started = time.time()
        r = run()
        self.assertLess(time.time() - started, limit, "the limit did not end it")
        return r

    def shell(self, script, **env):
        return subprocess.run(["/bin/bash", "-c", '. "%s/release.conf"; . "%s/signing.sh"; %s' % (SCRIPTS, SCRIPTS, script)],
                              capture_output=True, text=True, env=self.env(**env), timeout=60)


class HungStepTest(HangBase):
    def test_a_hung_codesign_is_ended_at_the_limit_and_said_once(self):
        write(os.path.join(self.bin, "codesign"), HUNG_STUB)
        r = self.quick(lambda: self.fn("sign_app", self.bundle(), CPU_GUARD_SIGN_TIMEOUT="8"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((r.stdout + r.stderr).count("codesign did not finish in 8s and was ended: J must answer the keychain window"), 1)
        self.assert_gone("hung.pid")

    def test_the_whole_group_ends_so_a_captured_step_does_not_wait_on_a_grandchild(self):
        write(os.path.join(self.bin, "codesign"), PARENT_STUB)
        r = self.quick(lambda: self.shell('out="$(timed 8 codesign 2>&1)"; echo "rc=$?"'))
        self.assertEqual(r.stdout.strip(), "rc=124", r.stderr)
        self.assert_gone("hung.pid")
        self.assert_gone("child.pid")

    def test_a_grandchild_in_a_group_of_its_own_ends_too(self):
        write(os.path.join(self.bin, "codesign"), """#!/bin/bash
echo $$ > "$STUB_TMP/hung.pid"
python3 -c 'import os,time; os.setpgrp(); open(os.environ["STUB_TMP"] + "/child.pid", "w").write(str(os.getpid())); time.sleep(60)' &
wait
""".replace("$STUB_TMP", self.tmp).replace('os.environ["STUB_TMP"]', repr(self.tmp).replace("'", '"')))
        r = self.quick(lambda: self.shell('out="$(timed 8 codesign 2>&1)"; echo "rc=$?"'))
        self.assertEqual(r.stdout.strip(), "rc=124", r.stderr)
        self.assert_gone("child.pid")

    def test_a_step_that_asks_on_the_terminal_fails_at_once_instead_of_freezing(self):
        write(os.path.join(self.bin, "codesign"), "#!/bin/bash\nread -r x < /dev/tty || exit 7\n")
        code = ('import os, pty, sys\npid, fd = pty.fork()\nif pid == 0:\n    os.execv("/bin/bash", ["bash", "-c", sys.argv[1]])\n'
                'try:\n    while os.read(fd, 1024):\n        pass\nexcept OSError:\n    pass\n'
                'sys.exit(os.WEXITSTATUS(os.waitpid(pid, 0)[1]))')
        t0 = time.time()
        r = subprocess.run([sys.executable, "-c", code, '. "%s/signing.sh"; timed 30 codesign' % SCRIPTS], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=self.env(), timeout=60)
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertLess(time.time() - t0, 20)

    def test_nothing_outside_the_group_is_ended(self):
        write(os.path.join(self.bin, "codesign"), PARENT_STUB)
        r = self.shell('/bin/sleep 60 >/dev/null 2>&1 & b=$!; timed 8 codesign; kill -0 $b && echo alive; kill $b')
        self.assertEqual(r.stdout.strip(), "alive", r.stderr)

    def test_ctrl_c_still_ends_the_step_and_the_script(self):
        write(os.path.join(self.bin, "codesign"), PARENT_STUB)
        p = subprocess.Popen(["/bin/bash", "-c", '. "%s/signing.sh"; timed 60 codesign; echo went-on' % SCRIPTS],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env(), start_new_session=True)
        end = time.time() + 10
        while not os.path.exists(os.path.join(self.tmp, "hung.pid")) and time.time() < end:
            time.sleep(0.05)
        os.killpg(p.pid, signal.SIGINT)
        out, _ = p.communicate(timeout=10)
        self.assertNotIn("went-on", out)
        self.assert_gone("hung.pid")
        self.assert_gone("child.pid")

    def test_a_hung_pkgbuild_is_ended_and_logged_once(self):
        r = self.quick(lambda: self.build_pkg(PKGBUILD_HANGS_SIGNING, CPU_GUARD_SIGN_TIMEOUT="8"), 40)
        self.assertNotEqual(r.returncode, 0)
        out = os.path.join(self.tmp, "out")
        with open(os.path.join(out, "logs", "make-pkg.log")) as f:
            self.assertEqual(f.read().count("pkgbuild did not finish in 8s and was ended: J must answer the keychain window"), 1)
        self.assertFalse(os.path.exists(os.path.join(out, "CPU Savior-%s.pkg" % VERSION)))
        self.assert_gone("hung.pid")

    def test_a_hung_notarytool_submit_is_ended(self):
        pkg = os.path.join(self.tmp, "x.pkg")
        write(pkg, "x", 0o644)
        write(os.path.join(self.bin, "pkgutil"), "#!/bin/bash\necho '    1. %s'\n" % PKG_ID)
        write(os.path.join(self.bin, "xcrun"), HUNG_STUB)
        r = self.quick(lambda: subprocess.run(["/bin/bash", os.path.join(SCRIPTS, "notarize.sh"), "--pkg", pkg], capture_output=True, text=True,
                                              env=self.env(CPU_GUARD_NOTARY_TIMEOUT="7", CPU_GUARD_NET_TIMEOUT="1"), timeout=60))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("notarytool submit did not finish in 8s", r.stderr)
        self.assert_gone("hung.pid")

    def build_pkg(self, pkgbuild, **env):
        repo = os.path.join(self.tmp, "repo")
        scripts = os.path.join(repo, "app", "scripts")
        os.makedirs(scripts)
        shutil.copy(os.path.join(APP_DIR, "make-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "make-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), pkgbuild)
        return subprocess.run(["/bin/bash", os.path.join(repo, "app", "make-pkg.sh")], capture_output=True, text=True,
                              env=self.env(FAKE_VERSION=VERSION, **env), timeout=120)


class StartedInsideASlotTest(Base):
    SCRIPTS_THAT_SIGN = ("make-app.sh", "make-pkg.sh", "scripts/release.sh", "scripts/notarize.sh", "scripts/publish.sh")

    def test_every_script_that_signs_refuses_before_any_work(self):
        app = os.path.join(self.tmp, "repo", "app")
        shutil.copytree(SCRIPTS, os.path.join(app, "scripts"))
        for n in ("make-app.sh", "make-pkg.sh"):
            shutil.copy(os.path.join(APP_DIR, n), app)
        write(os.path.join(self.tmp, "repo", "VERSION"), VERSION + "\n", 0o644)
        for n in ("swift", "git", "security", "gh", "pkgbuild", "codesign", "xcrun", "pkgutil", "curl"):
            write(os.path.join(self.bin, n), CALL_STUB % n)
        write(os.path.join(self.tmp, ".claude", "scripts", "cpu-guard"), CALL_STUB % "cpu-guard")
        for name in self.SCRIPTS_THAT_SIGN:
            for var, value in GUARD_VARS:
                with self.subTest(script=name, var=var):
                    extra = ["--out-dir", os.path.join(self.tmp, "out")] if name.endswith("release.sh") else []
                    r = subprocess.run(["/bin/bash", os.path.join(app, name)] + extra, capture_output=True, text=True,
                                       env=self.env(**{var: value}), timeout=60)
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    lines = (r.stdout + r.stderr).strip().splitlines()
                    self.assertEqual(len(lines), 1, lines)
                    self.assertIn(HELD_LINE, lines[0])
                    self.assertEqual(self.calls(), [])
        logged = []
        for root, _, files in os.walk(os.path.join(self.tmp, "out")):
            for f in files:
                with open(os.path.join(root, f)) as h:
                    text = h.read()
                self.assertEqual([x for x in text.splitlines() if HELD_LINE not in x], [], f)
                logged.append(f)
        self.assertTrue(logged, "the refusal is logged")


class BuildAppStampTest(unittest.TestCase):
    def test_stamps_go_in_and_symbols_come_out_before_signing(self):
        with open(os.path.join(APP_DIR, "make-app.sh")) as f:
            s = f.read()
        signing = s.index('sign_app "$APP"')
        for step in ("<key>CPUCommit</key>", "<key>CPUDirty</key>", "<key>CPUSmokeTested</key>", "dsymutil ", "strip -S "):
            self.assertIn(step, s[:signing])
        self.assertLess(s.index("dsymutil "), s.index("strip -S "))


class HardenedRuntimeTest(unittest.TestCase):
    def test_a_hardened_parent_runs_the_kit_and_python(self):
        tmp = tempfile.mkdtemp(prefix="hardened-test-", dir=TMPROOT)
        self.addCleanup(shutil.rmtree, tmp, True)
        kit = os.path.join(tmp, "Contents", "Resources", "claude-connect")
        for d in ("bin", "lib", "hooks"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(kit, d), ignore=shutil.ignore_patterns("__pycache__"))
        for n in ("install.sh", "VERSION"):
            shutil.copy(os.path.join(ROOT, n), kit)
        write(os.path.join(tmp, "harness.c"), HARNESS_C, 0o644)
        harness = os.path.join(tmp, "harness")
        subprocess.run(["/usr/bin/cc", "-o", harness, os.path.join(tmp, "harness.c")], check=True, capture_output=True, timeout=120)
        subprocess.run(["/usr/bin/codesign", "--force", "--options", "runtime", "--sign", "-", harness], check=True,
                       capture_output=True, timeout=60)
        info = subprocess.run(["/usr/bin/codesign", "-dvv", harness], capture_output=True, text=True, timeout=60).stderr
        self.assertIn("runtime", info)
        claude = os.path.join(tmp, "claude")
        os.makedirs(claude)
        env = {"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": tmp,
               "CPU_GUARD_CLAUDE_DIR": claude, "CPU_GUARD_HOME": os.path.join(tmp, "home"), "PYTHONDONTWRITEBYTECODE": "1",
               "CPU_GUARD_TRASH": "/usr/bin/false", "TMPDIR": tmp}

        def run(*argv):
            return subprocess.run([harness] + list(argv), capture_output=True, text=True, env=env, timeout=120)

        r = run("/bin/sh", os.path.join(kit, "install.sh"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run(os.path.join(claude, "scripts", "cpu-guard"), "--version")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(VERSION, r.stdout)


if __name__ == "__main__":
    unittest.main()
