#!/bin/bash
set -eEuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

usage() {
  cat <<'USAGE'
usage: notarize.sh [--pkg <path to the .pkg>]
Sends the signed package to Apple, waits, staples the ticket and checks Gatekeeper accepts it.
--pkg PATH  the .pkg to notarize (default: the built package of VERSION)
-h, --help  show this text
USAGE
}

PKG_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --pkg) PKG_ARG="${2:?--pkg needs a path}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

. "$HERE/release.conf"
. "$HERE/signing.sh"

DEFAULT_OUT="/Volumes/MBP 2026/10-dev/CPUsavior-build"
[ -d "/Volumes/MBP 2026" ] || DEFAULT_OUT="${TMPDIR:-/tmp}/CPUsavior-build"
OUT="${CPU_GUARD_BUILD:-$DEFAULT_OUT}"; OUT="${OUT%/}"
mkdir -p "$OUT/logs"
LOG="$OUT/logs/notarize.log"
say() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*" | tee -a "$LOG" >&2; }
die() { say "FAIL $*"; say "see $LOG"; exit 1; }
trap 'say "FAIL unexpected error at line $LINENO: $BASH_COMMAND"' ERR

refuse_held "$LOG"
V="$("$HERE/version.sh" --file "$REPO/VERSION" show)" || die "bad VERSION"
PKG="${PKG_ARG:-$OUT/$APP_NAME-$V.pkg}"
[ -f "$PKG" ] || die "no package at $PKG: run app/build-pkg.sh"
why="$(check_signed_pkg "$PKG")" || die "$why"

field() { printf '%s' "$answer" | plutil -extract "$1" raw -o - - 2>/dev/null || true; }
say "submitting $PKG to Apple (keychain profile $NOTARY_PROFILE) and waiting"
rc=0
answer="$(timed $((NOTARY_TIMEOUT + NET_TIMEOUT)) xcrun notarytool submit "$PKG" --keychain-profile "$NOTARY_PROFILE" --wait --timeout "${NOTARY_TIMEOUT}s" --output-format json 2>>"$LOG")" || rc=$?
printf '%s\n' "$answer" >>"$LOG"
ID="$(field id)"; STATUS="$(field status)"
say "submission id=${ID:-none} status=${STATUS:-none} (notarytool exit $rc)"
if [ "$rc" -ne 0 ] || [ "$STATUS" != Accepted ]; then
  if [ -n "$ID" ]; then
    timed "$NET_TIMEOUT" xcrun notarytool log "$ID" --keychain-profile "$NOTARY_PROFILE" 2>&1 | tee -a "$LOG" >&2 \
      || say "FAIL $(blame $? "notarytool log" "$NET_TIMEOUT" "could not fetch the notary log of $ID")"
  fi
  die "$(blame "$rc" "notarytool submit" $((NOTARY_TIMEOUT + NET_TIMEOUT)) "Apple did not accept $PKG (status ${STATUS:-unknown})")"
fi
xcrun stapler staple "$PKG" >>"$LOG" 2>&1 || die "stapling $PKG failed"
why="$(check_notarized_pkg "$PKG")" || die "$why"
spctl -a -vv -t install "$PKG" >>"$LOG" 2>&1 || die "Gatekeeper does not accept $PKG"
say "notarized, stapled and accepted: $PKG (submission $ID)"
