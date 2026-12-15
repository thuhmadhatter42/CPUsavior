#!/bin/bash
# build-pkg.sh: build "CPU Savior-<version>.pkg", the installer that goes on goatdapps.com.
#   app/build-pkg.sh            build the app (build-app.sh, smoke test included), then the package
#   app/build-pkg.sh --test     same, with `swift test` first
# UNSIGNED and NOT notarized, on purpose (J 2026-12-08): the store page carries the "Open Anyway" steps.
# The package puts `CPU Savior.app` into /Applications (identifier com.jshriver.cpusavior.pkg, version = VERSION,
# BundleIsRelocatable false: it always lands in /Applications, never next to a copy found elsewhere). It does not
# run any script, install any command or touch ~/.claude: that is the app's own "Connect to Claude Code" button.
# Publishing it (the GitHub release + Sparkle feed) is app/scripts/publish.sh. This script NEVER installs the package (that needs a password). It packages nothing from an app that fails the
# house-kit gate (scripts/release.sh --check-only).
# NOTHING is written to the internal disk: output = $CPU_GUARD_BUILD (default "/Volumes/MBP 2026/10-dev/CPUsavior-build",
# else $TMPDIR/CPUsavior-build). The package: "$CPU_GUARD_BUILD/CPU Savior-<version>.pkg". Log: $CPU_GUARD_BUILD/logs/build-pkg.log.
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

BUILD_ARGS=()
for a in "$@"; do case $a in --test) BUILD_ARGS+=(--test) ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done

VERSION="$("$HERE/scripts/version.sh" --file "$REPO/VERSION" show)" || die "bad VERSION"
ID=com.jshriver.cpusavior.pkg
NAME="CPU Savior"
PKG="$OUT/$NAME-$VERSION.pkg"
[ ! -e "$PKG" ] || say "replacing the existing $PKG (same version, rebuilt)"

say "CPU Savior $VERSION: building the app, then the package, into $OUT"
CPU_GUARD_BUILD="$OUT" "$HERE/build-app.sh" ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} >>"$LOG" 2>&1 || die "build-app.sh failed"
APP="$OUT/app/$NAME.app"
[ -d "$APP" ] || die "no app at $APP"
[ "$(defaults read "$APP/Contents/Info" CFBundleShortVersionString)" = "$VERSION" ] || die "the app's version is not $VERSION"

# The house-kit gate (scripts/release.sh --check-only, the kit's Release module): no package from an app that fails it.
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
# (macOS adds com.apple.provenance to everything this build writes; see the unpack check below)
ditto --norsrc --noqtn "$APP" "$ROOT/Applications/$NAME.app"

# component plist: never relocatable, always replaces what is at /Applications/CPU Savior.app
pkgbuild --analyze --root "$ROOT" "$WORK/components.plist" >>"$LOG" 2>&1 || die "pkgbuild --analyze failed"
# the analysis lists the app and (nested, under ChildBundles) Sparkle's bundles. Every one is set BundleIsRelocatable=false.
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
pkgbuild --root "$ROOT" --component-plist "$WORK/components.plist" --identifier "$ID" --version "$VERSION" \
  --install-location / --ownership recommended "$PKG" >>"$LOG" 2>&1 || die "pkgbuild failed"
[ -f "$PKG" ] || die "no package at $PKG"

# proof, in the log and on screen (files first: a pipe into `head` / `grep -q` would SIGPIPE under pipefail)
pkgutil --check-signature "$PKG" >"$WORK/sig.txt" 2>&1 || true
pkgutil --payload-files "$PKG" >"$WORK/files.txt" 2>>"$LOG" || die "pkgutil --payload-files failed"
pkgutil --expand "$PKG" "$WORK/expanded" >>"$LOG" 2>&1 || die "pkgutil --expand failed"
{
  echo "--- pkgutil --check-signature"; cat "$WORK/sig.txt"
  echo "--- pkgutil --payload-files ($(wc -l <"$WORK/files.txt" | tr -d ' ') entries; the app's top level)"
  grep -E '^\./Applications/[^/]+(/Contents/(MacOS/.*|Info.plist|Resources/(VERSION|claude-connect/[^/]+)))?$' "$WORK/files.txt" || true
  echo "--- PackageInfo"; grep -E 'identifier=|install-location|relocat' "$WORK/expanded/PackageInfo" || true
} >>"$LOG" 2>&1
grep -qi "no signature" "$WORK/sig.txt" || die "the package should be UNSIGNED but pkgutil says otherwise"
grep -qx "./Applications/$NAME.app/Contents/MacOS/$NAME" "$WORK/files.txt" || die "the app's executable is not in the payload"
grep -qx "./Applications/$NAME.app/Contents/Resources/claude-connect/install.sh" "$WORK/files.txt" || die "the Claude Code kit is not in the payload"
grep -q 'relocatable="false"' "$WORK/expanded/PackageInfo" || die "PackageInfo is not relocatable=\"false\""
! grep -q '<relocate>' "$WORK/expanded/PackageInfo" || die "PackageInfo lists bundles to relocate: the package would follow a copy found elsewhere"   # an empty <relocate/> is the good case
grep -q "identifier=\"$ID\"" "$WORK/expanded/PackageInfo" || die "PackageInfo does not carry identifier $ID"
# The ._ entries in the payload list are the files' com.apple.provenance attribute (macOS puts it on everything this build
# writes and it cannot be stripped). The installer restores them as attributes, not files. Prove it: unpack to scratch,
# no ._ FILE may remain, and the app must still pass codesign (its ad hoc seal).
pkgutil --expand-full "$PKG" "$WORK/full" >>"$LOG" 2>&1 || die "pkgutil --expand-full failed"
dots=$(find "$WORK/full" -name '._*' | wc -l | tr -d ' ')
say "payload: $(grep -c '/\._' "$WORK/files.txt") ._ entries in the list (attributes); $dots ._ files after unpacking"
[ "$dots" = 0 ] || die "unpacking leaves $dots ._ files inside the app"
codesign --verify --deep --strict "$WORK/full/Payload/Applications/$NAME.app" >>"$LOG" 2>&1 || die "the app inside the package fails codesign --verify"
say "the app inside the package passes codesign --verify (ad hoc seal intact)"
rm -rf "$ROOT" "$WORK"
say "built $PKG ($(du -h "$PKG" | cut -f1)), unsigned, id $ID, version $VERSION. NOT installed."
