#!/bin/bash
# build-app.sh: build CPU Savior.app, universal (arm64 + x86_64), macOS 12+, ad-hoc signed for a local run.
#   app/build-app.sh            build + bundle + smoke test (against the fake CLI)
#   app/build-app.sh --test     also run `swift test` first
# NOTHING is built inside the repo. Output: $CPU_GUARD_BUILD (default "/Volumes/MBP 2026/10-dev/CPUsavior-build",
# else $TMPDIR/CPUsavior-build). The app: $CPU_GUARD_BUILD/app/CPU Savior.app. Log: $CPU_GUARD_BUILD/build-app.log.
# The app carries the Claude Code kit (Resources/claude-connect: bin/, lib/, hooks/, install.sh, uninstall.sh, VERSION),
# copied from the repo's own files; the CLI's __version__ is stamped from VERSION first (one VERSION drives everything).
# Parallelism: through the CPU door when the cpu-guard CLI is installed (dogfood: -j = the lane's cores),
# else -j 2. Never more.
# Release is NOT here: the gate is house-kit scripts/release.sh --check-only (build-pkg.sh runs it); publishing a version to GitHub
# (the Sparkle feed) is app/scripts/publish.sh. The Sparkle feed URL and public key come from scripts/release.conf, the one owner.
set -eE -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
DEFAULT_OUT="/Volumes/MBP 2026/10-dev/CPUsavior-build"
[ -d "/Volumes/MBP 2026" ] || DEFAULT_OUT="${TMPDIR:-/tmp}/CPUsavior-build"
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

"$HERE/scripts/version.sh" --file "$REPO/VERSION" cli "$REPO/bin/cpu-guard" >>"$LOG" 2>&1 || die "could not stamp VERSION into bin/cpu-guard"
say "CPU Savior $VERSION: building into $OUT"
if [ "$TEST" = 1 ]; then
  ( cd "$HERE" && gated "swift test -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$OUT/swiftpm-test'" ) >>"$LOG" 2>&1 || die "swift test failed"
  say "swift test passed ($(grep -Eo 'Executed [0-9]+ tests?, with [^(]*0 failures' "$LOG" | tail -1))"
fi
( cd "$HERE" && gated "swift build -c release ${ARCHS[*]} -j \"\${CPU_GUARD_JOBS:-2}\" --scratch-path '$SCRATCH'" ) >>"$LOG" 2>&1 || die "swift build failed"
BINDIR="$(cd "$HERE" && swift build -c release "${ARCHS[@]}" --scratch-path "$SCRATCH" --show-bin-path 2>>"$LOG")"
BIN="$BINDIR/CPUGuard"
[ -x "$BIN" ] || die "no binary at $BIN"

APP="$OUT/app/CPU Savior.app"
rm -rf "$OUT/app"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/Frameworks"
cp "$BIN" "$APP/Contents/MacOS/CPU Savior"   # the executable carries the shown name (Activity Monitor); the Swift target stays CPUGuard
cp "$HERE"/Resources/* "$APP/Contents/Resources/"   # includes AppIcon.icns (the Dock/About/Finder icon, from design/icon/)
[ -f "$APP/Contents/Resources/AppIcon.icns" ] || die "AppIcon.icns is missing from app/Resources"
cp "$REPO/VERSION" "$APP/Contents/Resources/VERSION"
# the Claude Code kit: the repo's own files, one source (install.sh finds bin/ lib/ hooks/ VERSION beside itself)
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
# Sparkle's feed and public key: scripts/release.conf owns them (publish.sh signs with the matching private key)
conf() { ( . "$HERE/scripts/release.conf" && eval "printf '%s' \"\${$1:-}\"" ); }
GITHUB_REPO="$(conf GITHUB_REPO)"; SPARKLE_PUBLIC_KEY="$(conf SPARKLE_PUBLIC_KEY)"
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
</dict></plist>
PLIST
( cd "$REPO" && "$HERE/scripts/version.sh" --file "$REPO/VERSION" plist "$APP/Contents/Info.plist" ) >>"$LOG" 2>&1 || die "version stamp failed"
plutil -lint "$APP/Contents/Info.plist" >>"$LOG" || die "bad Info.plist"
# ad-hoc, inside out: enough to run here. Developer ID signing belongs to the release step.
codesign --force --sign - "$APP/Contents/Frameworks/Sparkle.framework" >>"$LOG" 2>&1 || die "codesign Sparkle failed"
codesign --force --sign - "$APP" >>"$LOG" 2>&1 || die "ad-hoc codesign failed"
say "built $APP ($(du -sh "$APP" | cut -f1)); $(lipo -info "$APP/Contents/MacOS/CPU Savior" | sed 's/.*: //')"

# Smoke: the built app checks itself (no window), reading the guard through the fake CLI.
RESULT="$OUT/smoke-result.txt"; rm -f "$RESULT"
FAKE="$HERE/Tests/fake-cpu-guard/cpu-guard"
CPU_GUARD_CLI="$FAKE" FAKE_CPU_GUARD_DIR="$OUT/fake-state-smoke" CPU_GUARD_APP_LOG_DIR="$OUT/smoke-logs" \
  "$APP/Contents/MacOS/CPU Savior" --smoke-test "$RESULT" >>"$LOG" 2>&1 || { cat "$RESULT" 2>/dev/null >&2; die "smoke test failed"; }
head -1 "$RESULT" | grep -qx OK || die "smoke result is not OK: $(head -1 "$RESULT")"
cat "$RESULT" | tee -a "$LOG"
say "SMOKE OK ($(grep -c '^ok' "$RESULT") checks). App: $APP"
