#!/bin/bash
# publish.sh: the ONE owner of "put a built CPU Savior version on GitHub". It is the Sparkle feed.
#   app/scripts/publish.sh [--dry-run] [--pkg <path to the .pkg>]
# What it does, in this order (J rules this app ships UNSIGNED and not notarized, 2026-12-08; Sparkle's own EdDSA signature is the trust):
#   1. CHECKS, read-only; any failure stops here and nothing public happens:
#      VERSION is N.N.N; the tree is clean; HEAD is at the tag <TAG_PREFIX>-<VERSION> and that tag is on origin;
#      the .pkg exists and the app INSIDE it is this version, built from this very commit (its build number = the commit count),
#      carries this release.conf's SUFeedURL and SUPublicEDKey, and Sparkle's Autoupdate helper in it is root-owned once installed
#      (Sparkle refuses a .pkg update for an unsigned host otherwise: Autoupdate/SUInstaller.m, "not owned by root");
#      the keychain key is the one the app embeds; no GitHub release of that tag exists (one that already holds the identical .pkg
#      is only re-verified; any other is refused: a shipped version is never overwritten).
#   2. BUILDS appcast.xml: ONE item, enclosure = the SAME .pkg the store gets, EdDSA-signed by sign_update from the login keychain
#      (account in release.conf). Sparkle's generate_appcast does not do .pkg ("does not support package-based (.pkg) updates"),
#      so sign_update + this script write the item (Beat Key's way). The file is uploaded as a space-free name
#      (GitHub renames "CPU Savior-1.pkg" to "CPU.Savior-1.pkg"; the enclosure URL must be the URL GitHub really serves).
#   3. PUBLISHES: a draft release <tag> on GITHUB_REPO with the .pkg + appcast.xml; checks GitHub kept the asset names, sizes and
#      digests; then publishes it as the latest release.
#   4. FINAL CHECK: the enclosure URL and the feed URL (what every installed copy reads) both end HTTP 200 and the feed names this version.
# --dry-run does 1 and 2 for real (the .pkg and the keychain are really signed/verified) and stops before any GitHub write
# (gh release create / edit) and before the final check. The git-state checks (clean tree, tag at HEAD, tag on origin) are then
# only NOTED, because a dry run is how you test before the tag exists; a real run refuses on each.
# Output: $CPU_GUARD_BUILD (default "/Volumes/MBP 2026/10-dev/CPUsavior-build", else $TMPDIR/CPUsavior-build); the log is
# $CPU_GUARD_BUILD/logs/publish-<version>.log, every step and every failure with why. Restarts, installs and signs nothing else.
# Test seams (tests/test_publish_sh.py): SPARKLE_BIN (dir with sign_update, generate_keys), PUBLISH_RETRY_SLEEP; gh, curl come from PATH.
set -eEuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

DRY=0; PKG_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --pkg) PKG_ARG="${2:?--pkg needs a path}"; shift 2 ;;
    -h|--help) sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

# release.conf owns APP_NAME, TAG_PREFIX, GITHUB_REPO, SPARKLE_ACCOUNT, SPARKLE_PUBLIC_KEY
# shellcheck disable=SC1091
. "$HERE/release.conf"
for v in APP_NAME TAG_PREFIX GITHUB_REPO SPARKLE_ACCOUNT SPARKLE_PUBLIC_KEY; do
  [ -n "${!v:-}" ] || { echo "release.conf has no $v" >&2; exit 2; }
done

DEFAULT_OUT="/Volumes/MBP 2026/10-dev/CPUsavior-build"
[ -d "/Volumes/MBP 2026" ] || DEFAULT_OUT="${TMPDIR:-/tmp}/CPUsavior-build"
OUT="${CPU_GUARD_BUILD:-$DEFAULT_OUT}"; OUT="${OUT%/}"
V="$(tr -d '[:space:]' < "$REPO/VERSION")"
LOG="$OUT/logs/publish-$V.log"
mkdir -p "$OUT/logs"
exec 3>&1
exec > >(while IFS= read -r l; do printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$l" >>"$LOG"; printf '%s\n' "$l" >&3; done) 2>&1

DONE=""; CUR=""; NOTES=()
trap 'rc=$?; if [ "$rc" -ne 0 ]; then echo "FAILED (exit $rc). Public steps completed:${DONE:- none}. Stopped during: ${CUR:-the checks, the appcast, or the final check (no public step in progress)}. Log: $LOG"; fi' EXIT
fail() { echo "FAIL: $1"; exit 1; }
ok() { echo "ok: $1"; }
# a git-state refusal: real run stops, dry run notes it and goes on
gitfail() { if [ "$DRY" = 1 ]; then NOTES+=("$1"); echo "DRY-RUN NOTE (a real run refuses): $1"; else fail "$1"; fi; }
pub() { CUR=$1; shift; "$@"; DONE="$DONE [$CUR]"; echo "step done: $CUR"; CUR=""; }

SPARKLE_BIN="${SPARKLE_BIN:-$OUT/swiftpm/artifacts/sparkle/Sparkle/bin}"
TAG="$TAG_PREFIX-$V"
NAME_NOSPACE="${APP_NAME// /-}"
ASSET="$NAME_NOSPACE-$V.pkg"
FEED_URL="https://github.com/$GITHUB_REPO/releases/latest/download/appcast.xml"
ENCL_URL="https://github.com/$GITHUB_REPO/releases/download/$TAG/$ASSET"
PKG="${PKG_ARG:-$OUT/$APP_NAME-$V.pkg}"
WORK="$OUT/publish-$V"

echo "== publishing $APP_NAME $V ($TAG) to $GITHUB_REPO$( [ "$DRY" = 1 ] && echo ', DRY RUN: no GitHub write')"
echo "== phase 1: checks (read-only)"
[[ $V =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "VERSION '$V' is not N.N.N"
[ -f "$PKG" ] || fail "no package at $PKG: run app/build-pkg.sh"
ok "package: $PKG"

# --- the git state
[ -z "$(git -C "$REPO" status --porcelain)" ] || gitfail "the tree has uncommitted or untracked files; commit them, then rebuild the package"
HEAD_SHA="$(git -C "$REPO" rev-parse HEAD)" || fail "git rev-parse HEAD failed"
if TAG_SHA="$(git -C "$REPO" rev-parse -q --verify "refs/tags/$TAG^{commit}" 2>/dev/null)"; then
  [ "$TAG_SHA" = "$HEAD_SHA" ] || gitfail "HEAD ($HEAD_SHA) is not at tag $TAG ($TAG_SHA); check out the tag, rebuild the package"
else
  gitfail "tag $TAG does not exist; the version is tagged before it is published"
fi
LS="$(git -C "$REPO" ls-remote --tags origin "refs/tags/$TAG" "refs/tags/$TAG^{}")" || fail "could not ask origin about tag $TAG"
REMOTE_SHA="$(awk '$2 ~ /\^\{\}$/ {print $1; exit}' <<<"$LS")"; [ -n "$REMOTE_SHA" ] || REMOTE_SHA="$(awk 'NR==1 {print $1}' <<<"$LS")"
if [ -z "$REMOTE_SHA" ]; then gitfail "tag $TAG is not on origin; push the tag first (the release is made on it)"
elif [ "$REMOTE_SHA" != "$HEAD_SHA" ]; then gitfail "origin's tag $TAG is at $REMOTE_SHA, not HEAD $HEAD_SHA"; fi
[ "${#NOTES[@]}" -gt 0 ] || ok "tree clean, HEAD = tag $TAG = origin's tag ($HEAD_SHA)"
BUILD_NO="$(git -C "$REPO" rev-list --count HEAD)" || fail "git rev-list --count failed"

# --- the app inside the package
rm -rf "$WORK"; mkdir -p "$WORK"
pkgutil --expand-full "$PKG" "$WORK/expanded" >"$WORK/expand.log" 2>&1 || fail "pkgutil --expand-full failed on $PKG (see $WORK/expand.log)"
APP="$(find "$WORK/expanded" -type d -name "$APP_NAME.app" -path '*Payload/Applications/*' -prune | head -1)"
[ -n "$APP" ] || fail "$PKG holds no Applications/$APP_NAME.app"
PLIST="$APP/Contents/Info.plist"
pl() { plutil -extract "$1" raw -o - "$PLIST" 2>/dev/null || true; }
[ "$(pl CFBundleShortVersionString)" = "$V" ] || fail "the app in the package is version '$(pl CFBundleShortVersionString)', not $V (stale package; rebuild)"
APP_BUILD="$(pl CFBundleVersion)"
[ "$APP_BUILD" = "$BUILD_NO" ] || fail "the app in the package has build number '$APP_BUILD', this commit's is $BUILD_NO: it was built from another commit; rebuild the package from this commit"
[ "$(pl SUFeedURL)" = "$FEED_URL" ] || fail "the app's SUFeedURL is '$(pl SUFeedURL)', expected $FEED_URL"
[ "$(pl SUPublicEDKey)" = "$SPARKLE_PUBLIC_KEY" ] || fail "the app's SUPublicEDKey is not release.conf's SPARKLE_PUBLIC_KEY"
[ "$(pl SUEnableAutomaticChecks)" = "true" ] || fail "the app does not turn on SUEnableAutomaticChecks"
MIN_OS="$(pl LSMinimumSystemVersion)"; [ -n "$MIN_OS" ] || fail "the app has no LSMinimumSystemVersion"
ok "the app in the package: $V, build $APP_BUILD (this commit), feed and public key as release.conf says"
ASSET_BOM="$(find "$WORK/expanded" -name Bom | head -1)"
[ -n "$ASSET_BOM" ] || fail "no Bom in the expanded package"
AU="$(lsbom -p MUGf "$ASSET_BOM" | grep -E 'Sparkle\.framework/Versions/[^/]+/Autoupdate$' | head -1 || true)"   # mode, owner, group, path
[ -n "$AU" ] || fail "the package holds no Sparkle.framework/Versions/*/Autoupdate"
[ "$(printf '%s' "$AU" | cut -f2)" = root ] || fail "Sparkle's Autoupdate would not be owned by root after installing the package ($(printf '%s' "$AU" | cut -f2- | tr '\t' ' ')): Sparkle refuses a .pkg update for an unsigned app then"
ok "Autoupdate is root-owned in the package"
[ -f "$APP/Contents/Resources/WhatsNew.html" ] || fail "the app in the package has no WhatsNew.html"
NOTES_HTML="$(V="$V" python3 -I - "$APP/Contents/Resources/WhatsNew.html" <<'PYEOF'
import os, re, sys
v = os.environ["V"]
text = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"<h2>" + re.escape(v) + r"</h2>(.*?)(?=<h2>|</body>|\Z)", text, re.S)
if not m or not m.group(1).strip():
    sys.exit(1)
sys.stdout.write(m.group(1).strip())
PYEOF
)" || fail "WhatsNew.html has no '$V' section (the update window shows it)"
case "$NOTES_HTML" in *']]>'*) fail "the $V What's New text contains ']]>'" ;; esac
ok "What's New $V found"

# --- the signing key
[ -x "$SPARKLE_BIN/sign_update" ] && [ -x "$SPARKLE_BIN/generate_keys" ] || fail "no sign_update / generate_keys in $SPARKLE_BIN (build the app once so SwiftPM fetches Sparkle, or set SPARKLE_BIN)"
KEYCHAIN_PUB="$("$SPARKLE_BIN/generate_keys" --account "$SPARKLE_ACCOUNT" -p 2>&1)" || fail "could not read the public key of keychain account '$SPARKLE_ACCOUNT': $KEYCHAIN_PUB"
[ "$KEYCHAIN_PUB" = "$SPARKLE_PUBLIC_KEY" ] || fail "the keychain account '$SPARKLE_ACCOUNT' holds public key '$KEYCHAIN_PUB', the app embeds '$SPARKLE_PUBLIC_KEY': updates signed now would never validate"
ok "keychain account '$SPARKLE_ACCOUNT' is the key the app embeds"

# --- GitHub's view of the release (a read)
GH_JSON=""
if GH_JSON="$(gh release view "$TAG" -R "$GITHUB_REPO" --json assets,isDraft 2>&1)"; then
  GH_EXISTS=1
else
  case "$GH_JSON" in *"release not found"*) GH_EXISTS=0 ;; *) fail "could not ask GitHub about release $TAG: $GH_JSON" ;; esac
fi

# --- stage the one installer under a space-free name, and sign it
cp -p "$PKG" "$WORK/$ASSET" && cmp -s "$PKG" "$WORK/$ASSET" || fail "could not stage $ASSET"
PKG_SIZE="$(stat -f%z "$WORK/$ASSET")"
PKG_SHA="$(shasum -a 256 "$WORK/$ASSET" | awk '{print $1}')"
if [ "$GH_EXISTS" = 1 ]; then
  SAME="$(GH_J="$GH_JSON" ASSET="$ASSET" SIZE="$PKG_SIZE" SHA="$PKG_SHA" python3 -I -c '
import json, os
d = json.loads(os.environ["GH_J"])
a = [x for x in d["assets"] if x["name"] == os.environ["ASSET"]]
same = bool(a) and not d.get("isDraft") and a[0]["size"] == int(os.environ["SIZE"]) and a[0].get("digest") == "sha256:" + os.environ["SHA"]
print("same" if same else "different")')" || fail "could not read GitHub's answer about release $TAG"
  [ "$SAME" = same ] || fail "GitHub release $TAG already exists and does not hold this exact $ASSET as a published release: a shipped version is never overwritten (bump VERSION, or look at it: gh release view $TAG -R $GITHUB_REPO)"
  ok "release $TAG already holds this exact $ASSET: only the final check runs"
else
  ok "no GitHub release $TAG yet"
fi

echo "== phase 2: appcast.xml"
SIGN_OUT="$("$SPARKLE_BIN/sign_update" --account "$SPARKLE_ACCOUNT" "$WORK/$ASSET" 2>&1)" || fail "sign_update failed: $SIGN_OUT"
ED_SIG="$(sed -n 's/.*sparkle:edSignature="\([^"]*\)".*/\1/p' <<<"$SIGN_OUT")"
ED_LEN="$(sed -n 's/.*length="\([0-9]*\)".*/\1/p' <<<"$SIGN_OUT")"
[ -n "$ED_SIG" ] && [ -n "$ED_LEN" ] || fail "sign_update printed no signature/length: $SIGN_OUT"
[ "$ED_LEN" = "$PKG_SIZE" ] || fail "sign_update's length $ED_LEN is not the file's $PKG_SIZE"
"$SPARKLE_BIN/sign_update" --verify --account "$SPARKLE_ACCOUNT" "$WORK/$ASSET" "$ED_SIG" >"$WORK/verify.log" 2>&1 || fail "the signature does not verify against $ASSET ($(cat "$WORK/verify.log"))"
ok "signed and verified: length $ED_LEN"
PUB_DATE="$(LC_ALL=C date '+%a, %d %b %Y %H:%M:%S %z')"
cat > "$WORK/appcast.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>$APP_NAME</title>
    <item>
      <title>$APP_NAME $V</title>
      <pubDate>$PUB_DATE</pubDate>
      <sparkle:version>$APP_BUILD</sparkle:version>
      <sparkle:shortVersionString>$V</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>$MIN_OS</sparkle:minimumSystemVersion>
      <description><![CDATA[$NOTES_HTML]]></description>
      <enclosure url="$ENCL_URL" sparkle:installationType="package" sparkle:edSignature="$ED_SIG" length="$ED_LEN" type="application/octet-stream" />
    </item>
  </channel>
</rss>
XML
xmllint --noout "$WORK/appcast.xml" || fail "appcast.xml is not well-formed XML"
[ "$(grep -c '<item>' "$WORK/appcast.xml")" = 1 ] || fail "appcast.xml must carry exactly one item"
ok "appcast.xml: sparkle:version $APP_BUILD, shortVersionString $V, enclosure $ENCL_URL ($ED_LEN bytes)"

if [ "$DRY" = 1 ]; then
  echo "DRY RUN: would run: gh release create $TAG -R $GITHUB_REPO --draft --verify-tag --title \"$APP_NAME $V\" $WORK/$ASSET $WORK/appcast.xml"
  echo "DRY RUN: would run: gh release edit $TAG -R $GITHUB_REPO --draft=false --latest"
  echo "DRY RUN: would then require $ENCL_URL and $FEED_URL to answer 200"
  [ "${#NOTES[@]}" -eq 0 ] || echo "DRY RUN: ${#NOTES[@]} git-state refusal(s) a real run would make, listed above"
  echo "DRY RUN OK $V (appcast: $WORK/appcast.xml)"
  exit 0
fi

if [ "$GH_EXISTS" = 0 ]; then
  echo "== phase 3: publish (public)"
  pub "draft release $TAG" gh release create "$TAG" -R "$GITHUB_REPO" --draft --verify-tag --title "$APP_NAME $V" \
      --notes "$APP_NAME $V. Installed copies update through Check for Updates." "$WORK/$ASSET" "$WORK/appcast.xml"
  # GitHub keeps names with spaces only by renaming them: the names, sizes and digests must be exactly ours
  CHECK="$(gh release view "$TAG" -R "$GITHUB_REPO" --json assets)" || fail "could not read the draft release back"
  if ! GH_J="$CHECK" ASSET="$ASSET" SIZE="$PKG_SIZE" SHA="$PKG_SHA" AC_SIZE="$(stat -f%z "$WORK/appcast.xml")" python3 -I -c '
import json, os, sys
d = {a["name"]: a for a in json.loads(os.environ["GH_J"])["assets"]}
want = {os.environ["ASSET"]: (int(os.environ["SIZE"]), "sha256:" + os.environ["SHA"]), "appcast.xml": (int(os.environ["AC_SIZE"]), None)}
if set(d) != set(want):
    sys.exit("GitHub holds assets %s, expected %s (renamed?)" % (sorted(d), sorted(want)))
for n, (size, dig) in want.items():
    if d[n]["size"] != size or (dig and d[n].get("digest") != dig):
        sys.exit("asset %s: GitHub has size %s digest %s, expected %s %s" % (n, d[n]["size"], d[n].get("digest"), size, dig))
' 2>&1; then fail "the draft release does not hold exactly our assets (it stays a DRAFT: delete it: gh release delete $TAG -R $GITHUB_REPO)"; fi
  ok "the draft holds exactly $ASSET and appcast.xml (names, sizes, digests)"
  pub "publish $TAG as latest" gh release edit "$TAG" -R "$GITHUB_REPO" --draft=false --latest
fi

echo "== phase 4: final check (what an installed copy sees)"
try_get() { # <command...>: up to 5 tries (GitHub's "latest" can lag a few seconds); prints the output, or the last error with return 1
  local i out
  for i in 1 2 3 4 5; do
    if out="$("$@" 2>&1)"; then printf '%s' "$out"; return 0; fi
    sleep "${PUBLISH_RETRY_SLEEP:-3}"
  done
  printf '%s' "$out"; return 1
}
FEED_XML="$(try_get curl -sfL "$FEED_URL")" || fail "reading the feed $FEED_URL failed after 5 tries: $FEED_XML"
grep -qF "<sparkle:shortVersionString>$V</sparkle:shortVersionString>" <<<"$FEED_XML" || fail "the feed $FEED_URL does not name $V (the release is not 'latest', or a stale appcast): installed copies will not update"
grep -qF "url=\"$ENCL_URL\"" <<<"$FEED_XML" || fail "the feed $FEED_URL does not point at $ENCL_URL"
ok "the feed names $V and points at $ENCL_URL"
for u in "$ENCL_URL" "$FEED_URL"; do
  CODE=""
  for i in 1 2 3 4 5; do   # a just-published release can answer 404 for a few seconds
    CODE="$(curl -sIL -o /dev/null -w '%{http_code}' "$u")" || CODE="curl failed"
    [ "$CODE" = 200 ] && break
    sleep "${PUBLISH_RETRY_SLEEP:-3}"
  done
  [ "$CODE" = 200 ] || fail "$u answered $CODE, expected 200"
  ok "$u answers 200"
done
ASSET_URL="$(gh release view "$TAG" -R "$GITHUB_REPO" --json assets | GH_ASSET="$ASSET" python3 -I -c '
import json, os, sys
print(next((a["url"] for a in json.load(sys.stdin)["assets"] if a["name"] == os.environ["GH_ASSET"]), ""))')" || fail "could not read the release's asset URL"
[ "$ASSET_URL" = "$ENCL_URL" ] || fail "GitHub serves the installer at '$ASSET_URL', the appcast says '$ENCL_URL'"
ok "GitHub's own asset URL is the enclosure URL"
echo "PUBLISHED $V"
