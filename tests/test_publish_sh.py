import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest

from helpers import ROOT, TMPROOT

SCRIPTS = os.path.join(ROOT, "app", "scripts")
V = "9.8.7"
CONF = open(os.path.join(SCRIPTS, "release.conf")).read()
REPO_SLUG = re.search(r'^GITHUB_REPO="([^"]+)"', CONF, re.M).group(1)
PUBKEY = re.search(r'^SPARKLE_PUBLIC_KEY="([^"]+)"', CONF, re.M).group(1)
TAG = "cpu-guard-%s" % V
ASSET = "CPU-Savior-%s.pkg" % V
ENCL = "https://github.com/%s/releases/download/%s/%s" % (REPO_SLUG, TAG, ASSET)
FEED = "https://github.com/%s/releases/latest/download/appcast.xml" % REPO_SLUG

GH_STUB = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
a = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as f:
    f.write("gh " + " ".join(a) + "\n")
state_path = os.path.join(os.environ["STUB_DIR"], "gh.state")
state = json.load(open(state_path)) if os.path.exists(state_path) else {"files": [], "published": False}
def save():
    json.dump(state, open(state_path, "w"))
def asset_json(path, name=None):
    data = open(path, "rb").read()
    n = name or os.path.basename(path)
    return {"name": n, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            "url": os.environ.get("STUB_ASSET_URL_BASE", "https://github.com/%s/releases/download/%s/" % (os.environ["REPO_SLUG"], os.environ["TAG"])) + n}
sub = " ".join(a[:2])
if sub == "release view":
    st = os.environ.get("STUB_RELEASE_STATE", "none")
    if state["files"]:
        assets = []
        for p in state["files"]:
            n = os.path.basename(p)
            if os.environ.get("STUB_RENAME") and n.endswith(".pkg"):
                n = "CPU.Savior-" + n.split("-", 2)[2]
            assets.append(asset_json(p, n))
        print(json.dumps({"assets": assets, "isDraft": not state["published"]}))
        sys.exit(0)
    if st == "down":
        sys.stderr.write("dial tcp: network is unreachable\n"); sys.exit(1)
    if st == "none":
        sys.stderr.write("release not found\n"); sys.exit(1)
    p = os.environ["STUB_PKG"]
    asset = asset_json(p, os.environ["ASSET"])
    if st == "different":
        asset["digest"] = "sha256:" + "0" * 64
    print(json.dumps({"assets": [asset], "isDraft": st == "draft"}))
    sys.exit(0)
if sub == "release create":
    if os.environ.get("STUB_CREATE_FAILS"):
        sys.stderr.write("HTTP 502\n"); sys.exit(1)
    state["files"] = [x for x in a if os.path.isfile(x)]
    save(); sys.exit(0)
if sub == "release edit":
    state["published"] = True; save(); sys.exit(0)
sys.stderr.write("unexpected gh call: %s\n" % a); sys.exit(99)
'''

CURL_STUB = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as f:
    f.write("curl " + " ".join(a) + "\n")
url = a[-1]
state_path = os.path.join(os.environ["STUB_DIR"], "gh.state")
state = json.load(open(state_path)) if os.path.exists(state_path) else {"files": []}
if "-w" in a:
    kind = "FEED" if url.endswith("appcast.xml") else "ENCL"
    sys.stdout.write(os.environ.get("STUB_%s_HTTP" % kind, "200")); sys.exit(0)
if url.endswith("appcast.xml"):
    if os.environ.get("STUB_FEED_DOWN"):
        sys.exit(22)
    xml = next((open(p).read() for p in state["files"] if p.endswith("appcast.xml")), "<rss/>")
    if os.environ.get("STUB_FEED_OLD"):
        xml = xml.replace("<sparkle:shortVersionString>%s<" % os.environ["V"], "<sparkle:shortVersionString>0.0.1<")
    sys.stdout.write(xml); sys.exit(0)
sys.stderr.write("unexpected curl call: %s\n" % a); sys.exit(99)
'''

SIGN_STUB = r'''#!/bin/bash
echo "sign_update $*" >> "$CALL_LOG"
case "$*" in
  *--verify*) exit "${STUB_VERIFY_RC:-0}" ;;
esac
f="${@: -1}"
echo "sparkle:edSignature=\"STUBSIGNATURE==\" length=\"$(stat -f%z "$f")\""
'''

KEYS_STUB = r'''#!/bin/bash
echo "generate_keys $*" >> "$CALL_LOG"
echo "${STUB_KEY:-$REAL_PUBKEY}"
'''

PKGUTIL_STUB = r'''#!/bin/bash
if [ "$1" = --check-signature ]; then
  echo "pkgutil $*" >> "$CALL_LOG"
  [ -n "${STUB_UNSIGNED:-}" ] && { echo "Status: no signature"; exit 1; }
  printf 'Package "x":\n   Certificate Chain:\n    1. %s\n' "${STUB_SIGNER:-Developer ID Installer: J Shriver (9WTFGV63S2)}"; exit 0
fi
exec /usr/sbin/pkgutil "$@"
'''

XCRUN_STUB = r'''#!/bin/bash
echo "xcrun $*" >> "$CALL_LOG"
[ "$1 $2" = "stapler validate" ] || { echo "unexpected xcrun $*" >&2; exit 99; }
[ -z "${STUB_SWAP_FROM:-}" ] || cp "$STUB_SWAP_FROM" "$STUB_PKG"
exit "${STUB_VALIDATE_RC:-0}"
'''

SPCTL_STUB = r'''#!/bin/bash
echo "spctl $*" >> "$CALL_LOG"
echo "${@: -1}: ${STUB_VERDICT:-accepted}" >&2
echo "source=${STUB_SOURCE:-Notarized Developer ID}" >&2
exit "${STUB_SPCTL_RC:-0}"
'''

WHATSNEW = """<!doctype html><body><h1>What's New</h1>
<h2>9.8.7</h2>
<ul><li>Check for Updates works.</li></ul>
<h2>9.8.6</h2>
<ul><li>Older.</li></ul>
</body>
"""


def sh(*cmd, cwd=None, env=None):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, "%s: %s%s" % (cmd, r.stdout, r.stderr)
    return r.stdout.strip()


class PublishShTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="publish-test-", dir=TMPROOT)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        t = self.tmp
        self.repo, self.out, self.stubs, self.origin = (os.path.join(t, n) for n in ("repo", "out", "stubs", "origin.git"))
        for d in (self.repo, self.out, self.stubs):
            os.makedirs(d)
        os.makedirs(os.path.join(self.repo, "app", "scripts"))
        shutil.copy(os.path.join(SCRIPTS, "publish.sh"), os.path.join(self.repo, "app", "scripts", "publish.sh"))
        for n in ("release.conf", "signing.sh"):
            shutil.copy(os.path.join(SCRIPTS, n), os.path.join(self.repo, "app", "scripts", n))
        with open(os.path.join(self.repo, "VERSION"), "w") as f:
            f.write(V + "\n")
        self.git_env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        sh("git", "init", "-q", "--bare", self.origin)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", self.origin)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "release")
        self.git("tag", TAG)
        self.git("push", "-q", "origin", "main", TAG)
        self.bin = os.path.join(self.stubs, "bin")
        self.sparkle = os.path.join(self.stubs, "sparkle")
        os.makedirs(self.bin); os.makedirs(self.sparkle)
        for d, name, body in ((self.bin, "gh", GH_STUB), (self.bin, "curl", CURL_STUB),
                              (self.bin, "pkgutil", PKGUTIL_STUB), (self.bin, "xcrun", XCRUN_STUB), (self.bin, "spctl", SPCTL_STUB),
                              (self.sparkle, "sign_update", SIGN_STUB), (self.sparkle, "generate_keys", KEYS_STUB)):
            p = os.path.join(d, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.log = os.path.join(t, "calls.log")
        open(self.log, "w").close()
        self.pkg = self.build_pkg()

    def git(self, *args):
        return sh("git", "-C", self.repo, *args, env=self.git_env)

    def build_pkg(self, version=V, build=None, feed=FEED, key=PUBKEY, whatsnew=WHATSNEW, ownership="recommended", name=None, commit=None, dirty=False, tested=True, note=""):
        commit = commit if commit is not None else self.git("rev-parse", "HEAD")
        build = build if build is not None else self.git("rev-list", "--count", "HEAD")
        root = os.path.join(self.tmp, "pkgroot-%s" % (name or version))
        shutil.rmtree(root, True)
        app = os.path.join(root, "Applications", "CPU Savior.app", "Contents")
        os.makedirs(os.path.join(app, "Resources"))
        au = os.path.join(app, "Frameworks", "Sparkle.framework", "Versions", "B")
        os.makedirs(au)
        with open(os.path.join(au, "Autoupdate"), "w") as f:
            f.write("x")
        with open(os.path.join(app, "Resources", "WhatsNew.html"), "w") as f:
            f.write(whatsnew)
        info = {"CFBundleShortVersionString": version, "CFBundleVersion": str(build), "LSMinimumSystemVersion": "12.0",
                "SUFeedURL": feed, "SUPublicEDKey": key, "SUEnableAutomaticChecks": True, "SUScheduledCheckInterval": 86400,
                "CPUCommit": commit, "CPUDirty": dirty, "CPUSmokeTested": tested, "CPUNote": note}
        with open(os.path.join(app, "Info.plist"), "wb") as f:
            plistlib.dump(info, f)
        pkg = os.path.join(self.out, "CPU Savior-%s.pkg" % V)
        if os.path.exists(pkg):
            os.remove(pkg)
        sh("pkgbuild", "--root", root, "--identifier", "com.test.pkg", "--version", version, "--install-location", "/",
           "--ownership", ownership, pkg)
        return pkg

    def run_publish(self, *args, **env_extra):
        env = {"PATH": "%s:/usr/bin:/bin:/usr/sbin" % self.bin, "HOME": self.tmp, "CALL_LOG": self.log,
               "STUB_DIR": self.stubs, "SPARKLE_BIN": self.sparkle, "CPU_GUARD_BUILD": self.out,
               "REAL_PUBKEY": PUBKEY, "REPO_SLUG": REPO_SLUG, "TAG": TAG, "ASSET": ASSET, "V": V,
               "STUB_PKG": self.pkg, "PUBLISH_RETRY_SLEEP": "0"}
        env.update(env_extra)
        r = subprocess.run(["/bin/bash", os.path.join(self.repo, "app", "scripts", "publish.sh")] + list(args),
                           capture_output=True, text=True, env=env, timeout=120)
        out = r.stdout + r.stderr
        calls = open(self.log).read().splitlines()
        self.assertNotIn("unexpected", out)
        return r, out, calls

    def writes(self, calls):
        return [c for c in calls if c.startswith(("gh release create", "gh release edit"))]

    def test_a_dry_run_good(self):
        r, out, calls = self.run_publish("--dry-run")
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("DRY RUN OK", out)
        self.assertEqual(self.writes(calls), [], "a dry run writes nothing to GitHub")
        self.assertFalse([c for c in calls if c.startswith("curl")], "no network in a dry run")
        xml = open(os.path.join(self.out, "publish-%s" % V, "appcast.xml")).read()
        build = self.git("rev-list", "--count", "HEAD")
        self.assertIn("<sparkle:version>%s</sparkle:version>" % build, xml)
        self.assertIn("<sparkle:shortVersionString>%s</sparkle:shortVersionString>" % V, xml)
        self.assertIn('url="%s"' % ENCL, xml)
        self.assertIn('sparkle:edSignature="STUBSIGNATURE=="', xml)
        self.assertIn('length="%d"' % os.path.getsize(self.pkg), xml)
        self.assertIn('sparkle:installationType="package"', xml)
        self.assertIn("Check for Updates works.", xml)
        self.assertNotIn("Older.", xml)
        self.assertEqual(xml.count("<item>"), 1)
        staged = os.path.join(self.out, "publish-%s" % V, ASSET)
        self.assertEqual(open(staged, "rb").read(), open(self.pkg, "rb").read(), "the feed carries the same pkg the store gets")
        self.assertTrue(os.path.exists(os.path.join(self.out, "logs", "publish-%s.log" % V)))

    def test_a_dry_run_notes_what_a_real_run_refuses(self):
        self.git("tag", "-d", TAG)
        r, out, calls = self.run_publish("--dry-run")
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("DRY-RUN NOTE", out)
        self.assertIn("does not exist", out)
        self.assertEqual(self.writes(calls), [])

    def test_a_hung_gh_is_ended_and_says_so(self):
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write('#!/bin/bash\necho $$ > "$HOME/hung.pid"\nexec /bin/sleep 20\n')
        r, out, calls = self.run_publish(CPU_GUARD_NET_TIMEOUT="1")
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn("gh did not finish in 1s and was ended", out)
        with open(os.path.join(self.tmp, "hung.pid")) as f:
            self.assertRaises(ProcessLookupError, os.kill, int(f.read()), 0)

    def test_a_everything_good(self):
        r, out, calls = self.run_publish()
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("PUBLISHED %s" % V, out)
        w = self.writes(calls)
        self.assertEqual(len(w), 2, w)
        self.assertTrue(w[0].startswith("gh release create %s -R %s --draft --verify-tag" % (TAG, REPO_SLUG)), w[0])
        self.assertIn("/%s " % ASSET, w[0] + " ")
        self.assertIn("appcast.xml", w[0])
        self.assertNotIn("CPU Savior-", w[0].replace("CPU Savior %s" % V, ""))
        self.assertTrue(w[1].startswith("gh release edit %s -R %s --draft=false --latest" % (TAG, REPO_SLUG)), w[1])
        first_write = calls.index(w[0])
        self.assertTrue(any(c.startswith("gh release view") for c in calls[:first_write]), "existing release asked first")
        self.assertTrue(any(c.startswith("generate_keys") for c in calls[:first_write]), "key checked first")
        last = max(i for i, c in enumerate(calls) if c.startswith("curl"))
        self.assertGreater(last, calls.index(w[1]), "final check after publishing")
        for u in (ENCL, FEED):
            self.assertTrue(any(c.startswith("curl") and c.endswith(u) and "-w" in c for c in calls), u)
        self.assertIn("sign_update --account cpusavior", " ".join(calls))

    def test_a_same_release_only_final_check(self):
        r, out, calls = self.run_publish(STUB_RELEASE_STATE="same")
        self.assertEqual(self.writes(calls), [], out)
        self.assertIn("only the final check runs", out)

    def refuses(self, expect, *args, **env):
        r, out, calls = self.run_publish(*args, **env)
        self.assertNotEqual(r.returncode, 0, out)
        self.assertNotIn("PUBLISHED", out)
        self.assertIn(expect, out)
        self.assertIn("Public steps completed: none", out)
        self.assertEqual(self.writes(calls), [], "a refusal publishes nothing")
        return out

    def test_b_unsigned_pkg(self):
        self.refuses("is not signed", STUB_UNSIGNED="1")

    def test_b_pkg_signed_by_somebody_else(self):
        self.refuses("is not signed by", STUB_SIGNER="Developer ID Installer: Somebody (AAAAAAAAAA)")

    def test_b_pkg_not_stapled(self):
        self.refuses("no stapled notarization ticket", STUB_VALIDATE_RC="65")

    def test_b_pkg_not_accepted(self):
        self.refuses("does not accept", STUB_SPCTL_RC="3", STUB_VERDICT="rejected")

    def test_b_pkg_accepted_but_not_notarized(self):
        self.refuses("does not call", STUB_SOURCE="Developer ID")

    def test_b_a_trial_under_the_release_name(self):
        self.build_pkg(tested=False)
        self.refuses("did not go through the smoke test")

    def test_b_pkg_built_from_a_dirty_tree(self):
        self.build_pkg(dirty=True)
        self.refuses("uncommitted changes")

    def test_b_pkg_same_count_other_commit(self):
        self.build_pkg(commit="0" * 40)
        self.refuses("is stamped with commit")

    def test_b_the_checked_bytes_are_the_published_bytes(self):
        good = open(self.pkg, "rb").read()
        swapped = os.path.join(self.tmp, "swapped.pkg")
        shutil.copy(self.build_pkg(note="swapped in after the checks"), swapped)
        with open(self.pkg, "wb") as f:
            f.write(good)
        r, out, calls = self.run_publish("--dry-run", STUB_SWAP_FROM=swapped)
        self.assertEqual(r.returncode, 0, out)
        self.assertEqual(open(self.pkg, "rb").read(), open(swapped, "rb").read(), "the original changed during the run")
        staged = os.path.join(self.out, "publish-%s" % V, ASSET)
        self.assertEqual(open(staged, "rb").read(), good)
        for c in calls:
            if c.startswith(("pkgutil", "xcrun stapler", "spctl", "sign_update")):
                self.assertIn(staged, c)

    def test_b_checks_come_before_sparkles_signature(self):
        r, out, calls = self.run_publish("--dry-run")
        self.assertEqual(r.returncode, 0, out)
        first = next(i for i, c in enumerate(calls) if c.startswith("sign_update"))
        for tool in ("pkgutil", "xcrun stapler validate", "spctl"):
            self.assertLess(next(i for i, c in enumerate(calls) if c.startswith(tool)), first, tool)

    def test_b_dirty_tree(self):
        with open(os.path.join(self.repo, "stray.txt"), "w") as f:
            f.write("x")
        self.refuses("uncommitted or untracked")

    def test_b_head_not_at_tag(self):
        self.git("commit", "-q", "--allow-empty", "-m", "later")
        self.refuses("is not at tag %s" % TAG)

    def test_b_tag_missing(self):
        self.git("tag", "-d", TAG)
        self.refuses("tag %s does not exist" % TAG)

    def test_b_tag_not_on_origin(self):
        sh("git", "-C", self.origin, "tag", "-d", TAG)
        self.refuses("not on origin")

    def test_b_pkg_missing(self):
        os.remove(self.pkg)
        self.refuses("no package at")

    def test_b_pkg_other_version(self):
        self.build_pkg(version="9.8.6")
        self.refuses("is version '9.8.6', not %s" % V)

    def test_b_pkg_built_from_another_commit(self):
        self.build_pkg(build=1234)
        self.refuses("built from another commit")

    def test_b_pkg_wrong_feed(self):
        self.build_pkg(feed="https://example.com/appcast.xml")
        self.refuses("SUFeedURL")

    def test_b_pkg_wrong_public_key(self):
        self.build_pkg(key="AAAA")
        self.refuses("SUPublicEDKey")

    def test_b_autoupdate_not_root(self):
        self.build_pkg(ownership="preserve")
        self.refuses("would not be owned by root")

    def test_b_no_whatsnew_section(self):
        self.build_pkg(whatsnew="<h2>9.8.6</h2><ul><li>x</li></ul>")
        self.refuses("no '%s' section" % V)

    def test_b_keychain_key_is_not_the_apps(self):
        self.refuses("updates signed now would never validate", STUB_KEY="SOMEOTHERPUBLICKEY=")

    def test_b_signature_does_not_verify(self):
        self.refuses("does not verify", STUB_VERIFY_RC="1")

    def test_b_release_exists_different(self):
        self.refuses("a shipped version is never overwritten", STUB_RELEASE_STATE="different")

    def test_b_release_exists_as_draft(self):
        self.refuses("a shipped version is never overwritten", STUB_RELEASE_STATE="draft")

    def test_b_github_unreachable(self):
        self.refuses("could not ask GitHub", STUB_RELEASE_STATE="down")

    def test_b_dry_run_still_refuses_a_bad_pkg(self):
        self.build_pkg(version="9.8.6")
        r, out, calls = self.run_publish("--dry-run")
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn("is version '9.8.6'", out)

    def final_fails(self, expect, steps, **env):
        r, out, calls = self.run_publish(**env)
        self.assertNotEqual(r.returncode, 0, out)
        self.assertNotIn("PUBLISHED", out)
        self.assertIn(expect, out)
        tail = out.split("FAILED")[-1]
        for s in steps:
            self.assertIn("[%s]" % s, tail)
        return out, calls

    def test_c_asset_renamed_stays_a_draft(self):
        out, calls = self.final_fails("does not hold exactly our assets", ["draft release %s" % TAG], STUB_RENAME="1")
        self.assertIn("stays a DRAFT", out)
        self.assertFalse([c for c in calls if c.startswith("gh release edit")], "never published")

    def test_c_create_fails(self):
        r, out, calls = self.run_publish(STUB_CREATE_FAILS="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Stopped during: draft release %s" % TAG, out)
        self.assertFalse([c for c in calls if c.startswith("gh release edit")])

    def test_c_enclosure_not_200(self):
        self.final_fails("answered 404, expected 200", ["draft release %s" % TAG, "publish %s as latest" % TAG], STUB_ENCL_HTTP="404")

    def test_c_feed_not_200(self):
        self.final_fails("answered 404, expected 200", ["publish %s as latest" % TAG], STUB_FEED_HTTP="404")

    def test_c_feed_names_old_version(self):
        self.final_fails("does not name %s" % V, ["publish %s as latest" % TAG], STUB_FEED_OLD="1")

    def test_c_feed_unreachable(self):
        self.final_fails("failed after 5 tries", ["publish %s as latest" % TAG], STUB_FEED_DOWN="1")

    def test_c_github_serves_another_url(self):
        self.final_fails("GitHub serves the installer at", ["publish %s as latest" % TAG],
                         STUB_ASSET_URL_BASE="https://github.com/%s/releases/download/other/" % REPO_SLUG)


if __name__ == "__main__":
    unittest.main()
