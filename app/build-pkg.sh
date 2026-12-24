#!/bin/bash
set -eE -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
DEFAULT_OUT="/Volumes/MBP 2026/10-dev/CPUsavior-build"
[ -d "/Volumes/MBP 2026" ] || DEFAULT_OUT="${TMPDIR:-/tmp}/CPUsavior-build"
OUT="${CPU_GUARD_BUILD:-$DEFAULT_OUT}"; OUT="${OUT%/}"
mkdir -p "$OUT/logs"
LOG="$OUT/logs/build-pkg.log"
say() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*" | tee -a "$LOG" >&2; }
die() { say "FAIL $*"; say "see $LOG"; exit 1; }
trap 'say "FAIL unexpected error at line $LINENO: $BASH_COMMAND"' ERR
. "$HERE/scripts/release.conf"
. "$HERE/scripts/signing.sh"

BUILD_ARGS=(); SUFFIX=""
for a in "$@"; do case $a in --test) BUILD_ARGS+=(--test) ;; --no-smoke) BUILD_ARGS+=(--no-smoke); SUFFIX="-NOSMOKE" ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done

VERSION="$("$HERE/scripts/version.sh" --file "$REPO/VERSION" show)" || die "bad VERSION"
ID=com.jshriver.cpusavior.pkg
NAME="CPU Savior"
PKG="$OUT/$NAME-$VERSION$SUFFIX.pkg"
[ ! -e "$PKG" ] || say "replacing the existing $PKG (same version, rebuilt)"

say "CPU Savior $VERSION: building the app, then the package, into $OUT"
CPU_GUARD_BUILD="$OUT" "$HERE/build-app.sh" ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} >>"$LOG" 2>&1 || die "build-app.sh failed"
APP="$OUT/app/$NAME.app"
[ -d "$APP" ] || die "no app at $APP"
[ "$(defaults read "$APP/Contents/Info" CFBundleShortVersionString)" = "$VERSION" ] || die "the app's version is not $VERSION"

GATE_LOG="$OUT/logs/house-gate.log"
if ! "$HERE/scripts/release.sh" --check-only --app-path "$APP" >"$GATE_LOG" 2>&1; then
  cat "$GATE_LOG" >>"$LOG"
  while IFS= read -r l; do say "$l"; done < <(grep -F '[FAIL]' "$GATE_LOG" || true)
  die "the house-kit gate failed on $APP (lines above; all of it in $GATE_LOG)"
fi
cat "$GATE_LOG" >>"$LOG"
say "house-kit gate OK"

ROOT="$OUT/pkgroot"; WORK="$OUT/pkgwork"
rm -rf "$ROOT" "$WORK"; mkdir -p "$ROOT/Applications" "$WORK"
ditto --norsrc --noqtn "$APP" "$ROOT/Applications/$NAME.app"

pkgbuild --analyze --root "$ROOT" "$WORK/components.plist" >>"$LOG" 2>&1 || die "pkgbuild --analyze failed"
python3 - "$WORK/components.plist" "Applications/$NAME.app" <<'PYEOF' >>"$LOG" 2>&1 || die "could not edit the component plist"
import plistlib, sys
path, want = sys.argv[1:3]
with open(path, "rb") as f:
    top = plistlib.load(f)
count = 0
def walk(items):
    global count
    for d in items:
        d["BundleIsRelocatable"] = False
        count += 1
        walk(d.get("ChildBundles", []))
walk(top)
if [d.get("RootRelativeBundlePath") for d in top] != [want]:
    sys.exit("expected exactly one top bundle %s, got %s" % (want, [d.get("RootRelativeBundlePath") for d in top]))
top[0]["BundleOverwriteAction"] = "upgrade"
with open(path, "wb") as f:
    plistlib.dump(top, f)
print("payload bundles: %d, all BundleIsRelocatable=false" % count)
PYEOF
say "component plist: $(grep -c '<key>BundleIsRelocatable</key>' "$WORK/components.plist") bundles marked not relocatable"

rm -f "$PKG"
NEW="$WORK/$NAME-$VERSION$SUFFIX.pkg"
leave_line >>"$LOG" 2>&1 || die "could not give the line slot back: not signing while holding it"
signed=0
timed pkgbuild --root "$ROOT" --component-plist "$WORK/components.plist" --identifier "$ID" --version "$VERSION" \
  --install-location / --ownership recommended --sign "$PKG_IDENTITY" --timestamp "$NEW" >>"$LOG" 2>&1 || signed=$?
[ "$signed" -ne 124 ] || die "$(hung pkgbuild)"
[ "$signed" = 0 ] || die "pkgbuild failed (if a keychain prompt is the reason, J unlocks the keychain; never work around it)"
[ -f "$NEW" ] || die "no package at $NEW"

why="$(check_signed_pkg "$NEW")" || die "$why"
pkgutil --check-signature "$NEW" >"$WORK/sig.txt" 2>&1 || die "pkgutil --check-signature failed"
pkgutil --payload-files "$NEW" >"$WORK/files.txt" 2>>"$LOG" || die "pkgutil --payload-files failed"
pkgutil --expand "$NEW" "$WORK/expanded" >>"$LOG" 2>&1 || die "pkgutil --expand failed"
{
  echo "--- pkgutil --check-signature"; cat "$WORK/sig.txt"
  echo "--- pkgutil --payload-files ($(wc -l <"$WORK/files.txt" | tr -d ' ') entries; the app's top level)"
  grep -E '^\./Applications/[^/]+(/Contents/(MacOS/.*|Info.plist|Resources/(VERSION|claude-connect/[^/]+)))?$' "$WORK/files.txt" || true
  echo "--- PackageInfo"; grep -E 'identifier=|install-location|relocat' "$WORK/expanded/PackageInfo" || true
} >>"$LOG" 2>&1
grep -qx "./Applications/$NAME.app/Contents/MacOS/$NAME" "$WORK/files.txt" || die "the app's executable is not in the payload"
grep -qx "./Applications/$NAME.app/Contents/Resources/claude-connect/install.sh" "$WORK/files.txt" || die "the Claude Code kit is not in the payload"
grep -q 'relocatable="false"' "$WORK/expanded/PackageInfo" || die "PackageInfo is not relocatable=\"false\""
! grep -q '<relocate>' "$WORK/expanded/PackageInfo" || die "PackageInfo lists bundles to relocate: the package would follow a copy found elsewhere"
grep -q "identifier=\"$ID\"" "$WORK/expanded/PackageInfo" || die "PackageInfo does not carry identifier $ID"
pkgutil --expand-full "$NEW" "$WORK/full" >>"$LOG" 2>&1 || die "pkgutil --expand-full failed"
dots=$(find "$WORK/full" -name '._*' | wc -l | tr -d ' ')
say "payload: $(grep -c '/\._' "$WORK/files.txt") ._ entries in the list (attributes); $dots ._ files after unpacking"
[ "$dots" = 0 ] || die "unpacking leaves $dots ._ files inside the app"
why="$(check_signed_app "$WORK/full/Payload/Applications/$NAME.app")" || die "the app inside the package: $why"
say "the app inside the package: Developer ID, team $TEAM_ID, hardened runtime, timestamp on every Mach-O"
mv -f "$NEW" "$PKG" || die "could not move the checked package to $PKG"
rm -rf "$ROOT" "$WORK"
say "built $PKG ($(du -h "$PKG" | cut -f1)), signed '$PKG_IDENTITY', id $ID, version $VERSION. NOT notarized yet (app/scripts/notarize.sh), NOT installed."
