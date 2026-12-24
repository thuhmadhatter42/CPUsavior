# shellcheck shell=bash

SIGN_TIMEOUT="${CPU_GUARD_SIGN_TIMEOUT:-300}"

leave_line() {
  [ "${CPU_GUARD_HELD:-}" = 1 ] || return 0
  "$HOME/.claude/scripts/cpu-guard" leave --ticket "${CPU_GUARD_TICKET:?CPU_GUARD_HELD is set without a ticket}" || return 1
  unset CPU_GUARD_HELD CPU_GUARD_TICKET CPU_GUARD_JOBSERVER CPU_GUARD_JOBS MAKEFLAGS JOBS CMAKE_BUILD_PARALLEL_LEVEL CARGO_BUILD_JOBS
}

hung() {
  echo "${1##*/} did not finish in ${SIGN_TIMEOUT}s and was ended: J must answer the keychain window on this Mac, then run this again"
}

timed() {
  local rc=0
  python3 -I -c '
import subprocess, sys
try:
    rc = subprocess.run(sys.argv[2:], timeout=float(sys.argv[1])).returncode
except subprocess.TimeoutExpired:
    sys.exit(124)
sys.exit(rc if rc >= 0 else 128 - rc)' "$SIGN_TIMEOUT" "$@" || rc=$?
  [ "$rc" -ne 124 ] || hung "$1" >&2
  return "$rc"
}

sign_code() {
  local rc=0
  timed codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$@" || rc=$?
  [ "$rc" -ne 124 ] || hung codesign
  [ "$rc" = 0 ] || { echo "codesign failed: ${!#}"; return 1; }
}

is_macho() {
  case "$(file -b "$1")" in Mach-O*) return 0 ;; *) return 1 ;; esac
}

macho_files() {
  local f
  find "$1" -type f -print0 | while IFS= read -r -d '' f; do
    if is_macho "$f"; then printf '%s\n' "$f"; fi
  done
}

sign_app() {
  local app="$1" sparkle exe f part
  sparkle="$app/Contents/Frameworks/Sparkle.framework"
  local inner=("$sparkle/Versions/B/XPCServices/Installer.xpc" "$sparkle/Versions/B/XPCServices/Downloader.xpc"
    "$sparkle/Versions/B/Autoupdate" "$sparkle/Versions/B/Updater.app")
  for part in "${inner[@]}"; do
    [ -e "$part" ] || { echo "Sparkle has no $part: its layout changed, fix the signing order"; return 1; }
  done
  exe="$(plutil -extract CFBundleExecutable raw -o - "$app/Contents/Info.plist")" || { echo "no CFBundleExecutable in $app"; return 1; }
  sign_code "${inner[0]}" || return 1
  sign_code --preserve-metadata=entitlements "${inner[1]}" || return 1
  sign_code "${inner[2]}" || return 1
  sign_code "${inner[3]}" || return 1
  sign_code "$sparkle" || return 1
  while IFS= read -r f; do
    case "$f" in "$sparkle"/*|"$app/Contents/MacOS/$exe") continue ;; esac
    sign_code "$f" || return 1
  done < <(macho_files "$app/Contents" | awk -F/ '{print NF "\t" $0}' | sort -rn | cut -f2-)
  sign_code "$app" || return 1
}

check_signed_app() {
  local app="$1" f info out count=0
  out="$(codesign --verify --deep --strict "$app" 2>&1)" || { echo "$app fails codesign --verify: $out"; return 1; }
  while IFS= read -r f; do
    count=$((count + 1))
    info="$(codesign -dvv "$f" 2>&1)" || { echo "codesign cannot read $f: $info"; return 1; }
    grep -q "^Authority=Developer ID Application: " <<<"$info" || { echo "$f is not signed with a Developer ID Application certificate"; return 1; }
    grep -qx "TeamIdentifier=$TEAM_ID" <<<"$info" || { echo "$f is not signed by team $TEAM_ID"; return 1; }
    grep -qE '^CodeDirectory .*flags=0x[0-9a-f]+\([^)]*runtime' <<<"$info" || { echo "$f has no hardened runtime"; return 1; }
    grep -q "^Timestamp=" <<<"$info" || { echo "$f has no secure timestamp"; return 1; }
  done < <(macho_files "$app/Contents")
  [ "$count" -gt 0 ] || { echo "no Mach-O code found in $app"; return 1; }
}

check_signed_pkg() {
  local out
  out="$(pkgutil --check-signature "$1" 2>&1)" || { echo "$1 is not signed: $out"; return 1; }
  grep -qF "1. $PKG_IDENTITY" <<<"$out" || { echo "$1 is not signed by '$PKG_IDENTITY': $out"; return 1; }
}

check_notarized_pkg() {
  local out
  out="$(xcrun stapler validate "$1" 2>&1)" || { echo "$1 has no stapled notarization ticket (run app/scripts/notarize.sh): $out"; return 1; }
  out="$(spctl -a -vv -t install "$1" 2>&1)" || { echo "Gatekeeper does not accept $1: $out"; return 1; }
  grep -q ": accepted$" <<<"$out" && grep -qx "source=Notarized Developer ID" <<<"$out" \
    || { echo "Gatekeeper does not call $1 a notarized Developer ID package: $out"; return 1; }
}
