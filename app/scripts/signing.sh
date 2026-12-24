# shellcheck shell=bash

SIGN_TIMEOUT="${CPU_GUARD_SIGN_TIMEOUT:-300}"
NOTARY_TIMEOUT="${CPU_GUARD_NOTARY_TIMEOUT:-2700}"
NET_TIMEOUT="${CPU_GUARD_NET_TIMEOUT:-600}"

refuse_held() {
  [ -n "${CPU_GUARD_HELD:-}${CPU_GUARD_TICKET:-}${CPU_GUARD_JOBSERVER:-}" ] || return 0
  mkdir -p "$(dirname "$1")"
  printf '%s %s: start me without `cpu-guard run`, I book my own slots\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "${0##*/}" | tee -a "$1" >&2
  exit 2
}

blame() {
  if [ "$1" = 124 ]; then
    echo "$2 did not finish in ${3}s and was ended: J must answer the keychain window on this Mac if one is open, then run this again"
  else
    echo "$4"
  fi
}

timed() {
  python3 -I -c '
import os, signal, subprocess, sys

class Stop(BaseException):
    pass

def stop(signum, frame):
    raise Stop(signum)

def below(root):
    table = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    pairs = list(zip(map(int, table[::2]), map(int, table[1::2])))
    found = [root]
    for parent in found:
        found.extend(pid for pid, ppid in pairs if ppid == parent and pid not in found)
    return found[1:]

def end():
    for kill, pids in ((os.kill, below(child.pid)), (os.killpg, [child.pid])):
        for pid in pids:
            try:
                kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    child.wait()

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
for s in SIGNALS:
    if signal.getsignal(s) != signal.SIG_IGN:
        signal.signal(s, stop)
signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
child = subprocess.Popen(sys.argv[2:], stdin=subprocess.DEVNULL, start_new_session=True,
                         preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS))
try:
    signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
    rc = child.wait(timeout=float(sys.argv[1]))
except subprocess.TimeoutExpired:
    end()
    sys.exit(124)
except Stop as e:
    end()
    signal.signal(e.args[0], signal.SIG_DFL)
    os.kill(os.getpid(), e.args[0])
sys.exit(rc if rc >= 0 else 128 - rc)' "$@"
}

sign_code() {
  timed "$SIGN_TIMEOUT" codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$@" \
    || { echo "$(blame $? codesign "$SIGN_TIMEOUT" "codesign failed"): ${!#}"; return 1; }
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
