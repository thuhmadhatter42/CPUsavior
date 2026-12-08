#!/bin/bash
# build-app.sh: build CPU Guard.app, universal (arm64 + x86_64), macOS 12+, ad-hoc signed for a local run.
#   app/build-app.sh            build + bundle + smoke test (against the fake CLI)
#   app/build-app.sh --test     also run `swift test` first
# NOTHING is built inside the repo. Output: $CPU_GUARD_BUILD (default /Volumes/J2023/10-dev/cpu-guard-build,
# else $TMPDIR/cpu-guard-build). The app: $CPU_GUARD_BUILD/app/CPU Guard.app. Log: $CPU_GUARD_BUILD/build-app.log.
# Parallelism: through the CPU door when the cpu-guard CLI is installed (dogfood: -j = the lane's cores),
# else -j 2. Never more.
# Release (Developer ID, notarize, DMG, Sparkle feed) is NOT here: that is house-kit modules/release, run at ship time.
set -eE -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
DEFAULT_OUT=/Volumes/J2023/10-dev/cpu-guard-build
[ -d /Volumes/J2023 ] || DEFAULT_OUT="${TMPDIR:-/tmp}/cpu-guard-build"
OUT="${CPU_GUARD_BUILD:-$DEFAULT_OUT}"; OUT="${OUT%/}"
TEST=0
for a in "$@"; do case $a in --test) TEST=1 ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
mkdir -p "$OUT"
LOG="$OUT/build-app.log"
say() { printf '%s %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$LOG" >&2; }
die() { say "FAIL $*"; say "see $LOG"; exit 1; }
trap 'say "FAIL unexpected error at line $LINENO: $BASH_COMMAND"' ERR

VERSION="$("$HERE/scripts/version.sh" --file "$REPO/VERSION" show)" || die "bad VERSION"
SCRATCH="$OUT/swiftpm"
ARCHS=(--arch arm64 --arch x86_64)

# Through the door when there is one (the gated job gets CPU_GUARD_JOBS); a nested call is already held.
GUARD="$HOME/.claude/scripts/cpu-guard"
gated() {
  if [ -x "$GUARD" ] && [ "${CPU_GUARD_HELD:-}" != 1 ]; then
    "$GUARD" run --lane cpu-guard -- /bin/sh -c "$1"
  else
    CPU_GUARD_JOBS=2 /bin/sh -c "$1"
  fi
}

say "CPU Guard $VERSION: building into $OUT"
if [ "$TEST" = 1 ]; then
  ( cd "$HERE" && gated "swift test -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$OUT/swiftpm-test'" ) >>"$LOG" 2>&1 || die "swift test failed"
  say "swift test passed ($(grep -Eo 'Executed [0-9]+ tests?, with [^(]*0 failures' "$LOG" | tail -1))"
fi
( cd "$HERE" && gated "swift build -c release ${ARCHS[*]} -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$SCRATCH'" ) >>"$LOG" 2>&1 || die "swift build failed"
BINDIR="$(cd "$HERE" && swift build -c release "${ARCHS[@]}" --scratch-path "$SCRATCH" --show-bin-path 2>>"$LOG")"
BIN="$BINDIR/CPUGuard"
[ -x "$BIN" ] || die "no binary at $BIN"

APP="$OUT/app/CPU Guard.app"
rm -rf "$OUT/app"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/Frameworks"
cp "$BIN" "$APP/Contents/MacOS/CPUGuard"
cp "$HERE"/Resources/* "$APP/Contents/Resources/"
cp "$REPO/VERSION" "$APP/Contents/Resources/VERSION"
[ -d "$BINDIR/Sparkle.framework" ] || die "Sparkle.framework is not in $BINDIR"
ditto "$BINDIR/Sparkle.framework" "$APP/Contents/Frameworks/Sparkle.framework"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>CPU Guard</string>
  <key>CFBundleDisplayName</key><string>CPU Guard</string>
  <key>CFBundleIdentifier</key><string>com.jshriver.cpuguard</string>
  <key>CFBundleExecutable</key><string>CPUGuard</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.0.0</string>
  <key>CFBundleVersion</key><string>0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSRequiresAquaSystemAppearance</key><false/>
</dict></plist>
PLIST
( cd "$REPO" && "$HERE/scripts/version.sh" --file "$REPO/VERSION" plist "$APP/Contents/Info.plist" ) >>"$LOG" 2>&1 || die "version stamp failed"
plutil -lint "$APP/Contents/Info.plist" >>"$LOG" || die "bad Info.plist"
# ad-hoc, inside out: enough to run here. Developer ID signing belongs to the release step.
codesign --force --sign - "$APP/Contents/Frameworks/Sparkle.framework" >>"$LOG" 2>&1 || die "codesign Sparkle failed"
codesign --force --sign - "$APP" >>"$LOG" 2>&1 || die "ad-hoc codesign failed"
say "built $APP ($(du -sh "$APP" | cut -f1)); $(lipo -info "$APP/Contents/MacOS/CPUGuard" | sed 's/.*: //')"

# Smoke: the built app checks itself (no window), reading the guard through the fake CLI.
RESULT="$OUT/smoke-result.txt"; rm -f "$RESULT"
FAKE="$HERE/Tests/fake-cpu-guard/cpu-guard"
CPU_GUARD_CLI="$FAKE" FAKE_CPU_GUARD_DIR="$OUT/fake-state-smoke" CPU_GUARD_APP_LOG_DIR="$OUT/smoke-logs" \
  "$APP/Contents/MacOS/CPUGuard" --smoke-test "$RESULT" >>"$LOG" 2>&1 || { cat "$RESULT" 2>/dev/null >&2; die "smoke test failed"; }
head -1 "$RESULT" | grep -qx OK || die "smoke result is not OK: $(head -1 "$RESULT")"
cat "$RESULT" | tee -a "$LOG"
say "SMOKE OK ($(grep -c '^ok' "$RESULT") checks). App: $APP"
