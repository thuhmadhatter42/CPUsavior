#!/bin/bash
set -eE -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
DEFAULT_OUT="/Volumes/MBP 2026/10-dev/CPUsavior-build"
[ -d "/Volumes/MBP 2026" ] || DEFAULT_OUT="${TMPDIR:-/tmp}/CPUsavior-build"
OUT="${CPU_GUARD_BUILD:-$DEFAULT_OUT}"; OUT="${OUT%/}"
TEST=0; SMOKE=1
for a in "$@"; do case $a in --test) TEST=1 ;; --no-smoke) SMOKE=0 ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
mkdir -p "$OUT"
LOG="$OUT/build-app.log"
say() { printf '%s %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$LOG" >&2; }
die() { say "FAIL $*"; say "see $LOG"; exit 1; }
trap 'say "FAIL unexpected error at line $LINENO: $BASH_COMMAND"' ERR
. "$HERE/scripts/release.conf"
. "$HERE/scripts/signing.sh"

VERSION="$("$HERE/scripts/version.sh" --file "$REPO/VERSION" show)" || die "bad VERSION"
SCRATCH="$OUT/swiftpm"
ARCHS=(--arch arm64 --arch x86_64)

GUARD="$HOME/.claude/scripts/cpu-guard"
gated() {
  if [ -x "$GUARD" ] && [ "${CPU_GUARD_HELD:-}" != 1 ]; then
    "$GUARD" run --lane cpu-guard -- /bin/sh -c "$1"
  else
    CPU_GUARD_JOBS=2 /bin/sh -c "$1"
  fi
}

"$HERE/scripts/version.sh" --file "$REPO/VERSION" cli "$REPO/bin/cpu-guard" >>"$LOG" 2>&1 || die "could not stamp VERSION into bin/cpu-guard"
say "CPU Savior $VERSION: building into $OUT"
COMMIT="$(git -C "$REPO" rev-parse HEAD 2>>"$LOG")" || die "git rev-parse HEAD failed: the commit is stamped into the app"
CHANGES="$(git -C "$REPO" status --porcelain 2>>"$LOG")" || die "git status failed: the app records whether the tree was clean"
DIRTY=false; [ -z "$CHANGES" ] || DIRTY=true
TESTED=true; [ "$SMOKE" = 1 ] || TESTED=false
if [ "$TEST" = 1 ]; then
  ( cd "$HERE" && gated "swift test -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$OUT/swiftpm-test'" ) >>"$LOG" 2>&1 || die "swift test failed"
  say "swift test passed ($(grep -Eo 'Executed [0-9]+ tests?, with ([0-9]+ tests? skipped and )?0 failures' "$LOG" | tail -1))"
fi
( cd "$HERE" && gated "swift build -c release ${ARCHS[*]} -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$SCRATCH'" ) >>"$LOG" 2>&1 || die "swift build failed"
BINDIR="$(cd "$HERE" && swift build -c release "${ARCHS[@]}" --scratch-path "$SCRATCH" --show-bin-path 2>>"$LOG")"
BIN="$BINDIR/CPUGuard"
[ -x "$BIN" ] || die "no binary at $BIN"

APP="$OUT/app/CPU Savior.app"
rm -rf "$OUT/app"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/Frameworks"
cp "$BIN" "$APP/Contents/MacOS/CPU Savior"
cp "$HERE"/Resources/* "$APP/Contents/Resources/"
[ -f "$APP/Contents/Resources/AppIcon.icns" ] || die "AppIcon.icns is missing from app/Resources"
cp "$REPO/VERSION" "$APP/Contents/Resources/VERSION"
KIT="$APP/Contents/Resources/claude-connect"
mkdir -p "$KIT/bin" "$KIT/lib" "$KIT/hooks"
cp "$REPO/install.sh" "$REPO/uninstall.sh" "$REPO/VERSION" "$KIT/"
cp "$REPO/bin/cpu-guard" "$KIT/bin/"
rsync -a --exclude __pycache__ "$REPO/lib/" "$KIT/lib/" || die "could not copy lib/ into the kit"
[ -f "$KIT/lib/cpuguard/__init__.py" ] || die "the cpuguard package is not in the kit"
cp "$REPO/hooks/cpu-guard-door" "$REPO/hooks/cpu-guard-door.py" "$KIT/hooks/"
chmod 755 "$KIT/install.sh" "$KIT/uninstall.sh" "$KIT/bin/cpu-guard" "$KIT/hooks/cpu-guard-door"
[ -d "$BINDIR/Sparkle.framework" ] || die "Sparkle.framework is not in $BINDIR"
ditto "$BINDIR/Sparkle.framework" "$APP/Contents/Frameworks/Sparkle.framework"
[ -n "$GITHUB_REPO" ] && [ -n "$SPARKLE_PUBLIC_KEY" ] || die "scripts/release.conf has no GITHUB_REPO / SPARKLE_PUBLIC_KEY"
SU_FEED_URL="https://github.com/$GITHUB_REPO/releases/latest/download/appcast.xml"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>CPU Savior</string>
  <key>CFBundleDisplayName</key><string>CPU Savior</string>
  <key>CFBundleIdentifier</key><string>com.jshriver.cpusavior</string>
  <key>CFBundleExecutable</key><string>CPU Savior</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIconName</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.0.0</string>
  <key>CFBundleVersion</key><string>0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSRequiresAquaSystemAppearance</key><false/>
  <key>SUFeedURL</key><string>$SU_FEED_URL</string>
  <key>SUPublicEDKey</key><string>$SPARKLE_PUBLIC_KEY</string>
  <key>SUEnableAutomaticChecks</key><true/>
  <key>SUScheduledCheckInterval</key><integer>86400</integer>
  <key>CPUCommit</key><string>$COMMIT</string>
  <key>CPUDirty</key><$DIRTY/>
  <key>CPUSmokeTested</key><$TESTED/>
</dict></plist>
PLIST
( cd "$REPO" && "$HERE/scripts/version.sh" --file "$REPO/VERSION" plist "$APP/Contents/Info.plist" ) >>"$LOG" 2>&1 || die "version stamp failed"
plutil -lint "$APP/Contents/Info.plist" >>"$LOG" || die "bad Info.plist"
DSYM="$OUT/dsym/$APP_NAME $VERSION ${COMMIT:0:7}.dSYM"
mkdir -p "$OUT/dsym"
dsymutil "$BIN" -o "$DSYM" >>"$LOG" 2>&1 || die "dsymutil failed"
grep -a -q -F "Sources/CPUGuard" "$DSYM/Contents/Resources/DWARF/"* || die "$DSYM holds no symbols of the app; not stripping"
strip -S "$APP/Contents/MacOS/$APP_NAME" >>"$LOG" 2>&1 || die "strip -S failed"
! grep -a -q -F -e "$REPO/" -e "$SCRATCH/" "$APP/Contents/MacOS/$APP_NAME" || die "the executable still names local paths after strip -S"
say "debug symbols kept in $DSYM, stripped from the app"
leave_line 2>>"$LOG" || die "could not give the line slot back: not signing while holding it"
why="$(sign_app "$APP" 2>>"$LOG")" || die "signing failed: $why (if a keychain prompt or errSecInternalComponent is in $LOG, J unlocks the keychain; never work around it)"
why="$(check_signed_app "$APP")" || die "$why"
say "signed with '$SIGN_IDENTITY', hardened runtime, secure timestamp, no entitlements of its own"
say "built $APP ($(du -sh "$APP" | cut -f1)); $(lipo -info "$APP/Contents/MacOS/CPU Savior" | sed 's/.*: //')"

if [ "$SMOKE" = 0 ]; then
  say "SMOKE SKIPPED (--no-smoke): this build was never launched and must not be published. App: $APP"
  exit 0
fi
refuse_app() { mv "$APP" "$APP.REFUSED" || say "FAIL could not rename $APP"; die "$1"; }
RESULT="$OUT/smoke-result.txt"; rm -f "$RESULT"
FAKE="$HERE/Tests/fake-cpu-guard/cpu-guard"
CPU_GUARD_CLI="$FAKE" FAKE_CPU_GUARD_DIR="$OUT/fake-state-smoke" CPU_GUARD_APP_LOG_DIR="$OUT/smoke-logs" \
  "$APP/Contents/MacOS/CPU Savior" --smoke-test "$RESULT" >>"$LOG" 2>&1 || { cat "$RESULT" 2>/dev/null >&2; refuse_app "smoke test failed"; }
head -1 "$RESULT" | grep -qx OK || refuse_app "smoke result is not OK: $(head -1 "$RESULT")"
cat "$RESULT" | tee -a "$LOG"
say "SMOKE OK ($(grep -c '^ok' "$RESULT") checks). App: $APP"
