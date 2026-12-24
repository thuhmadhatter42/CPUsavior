import os
import shutil
import subprocess
import tempfile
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
        self.assertIn("--keychain-profile artemis-notary --wait", self.calls()[0])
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
        shutil.copy(os.path.join(APP_DIR, "build-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "build-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), PKGBUILD_DROPS_SIGNING)
        r = subprocess.run(["/bin/bash", os.path.join(repo, "app", "build-pkg.sh")], capture_output=True, text=True,
                           env=self.env(FAKE_VERSION=VERSION), timeout=120)
        out = os.path.join(self.tmp, "out")
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("is not signed", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(out, "CPU Savior-%s.pkg" % VERSION)), "nothing to publish is left")
        with open(os.path.join(out, "logs", "build-pkg.log")) as f:
            self.assertIn("FAIL", f.read())


class BuildPkgInnerAppTest(Base):
    def test_a_failed_inner_app_check_leaves_no_pkg_under_the_release_name(self):
        repo = os.path.join(self.tmp, "repo")
        scripts = os.path.join(repo, "app", "scripts")
        os.makedirs(scripts)
        shutil.copy(os.path.join(APP_DIR, "build-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "build-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), PKGBUILD_DROPS_SIGNING)
        r = subprocess.run(["/bin/bash", os.path.join(repo, "app", "build-pkg.sh")], capture_output=True, text=True,
                           env=self.env(FAKE_VERSION=VERSION, STUB_SIGNER=PKG_ID, STUB_VERIFY_RC="1"), timeout=120)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("the app inside the package", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out", "CPU Savior-%s.pkg" % VERSION)))


HANG = 'echo $$ > "$HOME/hung.pid"; exec /usr/bin/tail -f /dev/null'

HUNG_STUB = "#!/bin/bash\n" + HANG + "\n"

PKGBUILD_RECORDS_SIGNING = r'''#!/bin/bash
case " $* " in *" --sign "*)
  echo "pkgbuild-sign held=${CPU_GUARD_HELD:-no} jobs=${CPU_GUARD_JOBS:-no}" >> "$CALL_LOG"
  [ -z "${STUB_HANG:-}" ] || { @HANG@; } ;;
esac
args=()
while [ $# -gt 0 ]; do
  case "$1" in --sign) shift 2 ;; --timestamp) shift ;; *) args+=("$1"); shift ;; esac
done
exec /usr/bin/pkgbuild "${args[@]}"
'''.replace("@HANG@", HANG)

LINE_STUB = r'''#!/bin/bash
echo "cpu-guard $*" >> "$CALL_LOG"
exit "${STUB_LEAVE_RC:-0}"
'''


class SigningNeverWaitsInTheLineTest(Base):
    HELD = {"CPU_GUARD_HELD": "1", "CPU_GUARD_TICKET": "t-9", "CPU_GUARD_JOBS": "2"}

    def setUp(self):
        Base.setUp(self)
        write(os.path.join(self.tmp, ".claude", "scripts", "cpu-guard"), LINE_STUB)

    def build_pkg(self, **env):
        repo = os.path.join(self.tmp, "repo")
        scripts = os.path.join(repo, "app", "scripts")
        os.makedirs(scripts)
        shutil.copy(os.path.join(APP_DIR, "build-pkg.sh"), os.path.join(repo, "app"))
        for n in ("release.conf", "signing.sh", "version.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), scripts)
        write(os.path.join(repo, "VERSION"), VERSION + "\n", 0o644)
        write(os.path.join(repo, "app", "build-app.sh"), FAKE_BUILD_APP)
        write(os.path.join(scripts, "release.sh"), "#!/bin/bash\nexit 0\n")
        write(os.path.join(self.bin, "pkgbuild"), PKGBUILD_RECORDS_SIGNING)
        return subprocess.run(["/bin/bash", os.path.join(repo, "app", "build-pkg.sh")], capture_output=True, text=True,
                              env=self.env(FAKE_VERSION=VERSION, STUB_SIGNER=PKG_ID, **env), timeout=120)

    def assert_hung_process_is_gone(self):
        with open(os.path.join(self.tmp, "hung.pid")) as f:
            pid = int(f.read())
        self.assertRaises(ProcessLookupError, os.kill, pid, 0)

    def signing_calls(self):
        return [c for c in self.calls() if c.startswith(("cpu-guard", "pkgbuild-sign"))]

    def test_a_held_slot_is_given_back_before_the_package_is_signed(self):
        self.build_pkg(**self.HELD)
        self.assertEqual(self.signing_calls(), ["cpu-guard leave --ticket t-9", "pkgbuild-sign held=no jobs=no"])

    def test_without_a_slot_nothing_is_given_back(self):
        self.build_pkg()
        self.assertEqual(self.signing_calls(), ["pkgbuild-sign held=no jobs=no"])

    def test_a_slot_that_cannot_be_given_back_stops_before_signing(self):
        r = self.build_pkg(STUB_LEAVE_RC="1", **self.HELD)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not give the line slot back", r.stderr)
        self.assertEqual(self.signing_calls(), ["cpu-guard leave --ticket t-9"])

    def test_a_hung_pkgbuild_is_ended_and_says_what_J_must_do(self):
        r = self.build_pkg(STUB_HANG="1", CPU_GUARD_SIGN_TIMEOUT="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pkgbuild did not finish in 1s and was ended: J must answer the keychain window", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out", "CPU Savior-%s.pkg" % VERSION)))
        self.assert_hung_process_is_gone()

    def test_a_hung_codesign_is_ended_and_says_what_J_must_do(self):
        write(os.path.join(self.bin, "codesign"), HUNG_STUB)
        r = self.fn("sign_app", self.bundle(), CPU_GUARD_SIGN_TIMEOUT="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("codesign did not finish in 1s and was ended: J must answer the keychain window", r.stdout)
        self.assert_hung_process_is_gone()

    def test_notarize_gives_the_slot_back_before_asking_the_keychain(self):
        pkg = os.path.join(self.tmp, "x.pkg")
        write(pkg, "x", 0o644)
        write(os.path.join(self.bin, "pkgutil"), "#!/bin/bash\necho '    1. %s'\n" % PKG_ID)
        r = subprocess.run(["/bin/bash", os.path.join(SCRIPTS, "notarize.sh"), "--pkg", pkg], capture_output=True, text=True,
                           env=self.env(**self.HELD), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c.split()[:2] for c in self.calls()[:2]], [["cpu-guard", "leave"], ["xcrun", "notarytool"]])

    def test_every_script_gives_the_slot_back_before_its_first_signing_step(self):
        for name, first in (("build-app.sh", 'sign_app "$APP"'), ("scripts/release.sh", "security find-identity -v -p codesigning |"),
                            ("scripts/publish.sh", 'timed "$SPARKLE_BIN/')):
            with open(os.path.join(APP_DIR, name)) as f:
                s = f.read()
            self.assertIn("leave_line ", s, name)
            self.assertLess(s.index("leave_line "), s.index(first), name)


class BuildAppStampTest(unittest.TestCase):
    def test_stamps_go_in_and_symbols_come_out_before_signing(self):
        with open(os.path.join(APP_DIR, "build-app.sh")) as f:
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
