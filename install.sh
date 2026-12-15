#!/bin/sh
# CPU Savior install. Copies the CLI, its cpuguard package and the door hook into ~/.claude and registers the hook in settings.json.
# The package goes to scripts/cpu-guard-lib/cpuguard-<VERSION>-<hash of its files>/ and the one-line file scripts/cpu-guard-lib/current
# is swapped to name it (write a temp file, rename it over: atomic). The entry scripts/cpu-guard is replaced last, so a waiter
# that sees the new entry always finds its package. The previous release stays; older ones go to the Trash.
# Idempotent. Backs settings.json up into <claude dir>/archive/ before changing it. Never touches ~/.cpu-guard data.
# After this, run ~/.claude/scripts/sync-claude-setup.sh to carry it to account #2 and Sofia.
# Env (tests): CPU_GUARD_CLAUDE_DIR (default ~/.claude), CPU_GUARD_SETTINGS (default <claude dir>/settings.json),
#              CPU_GUARD_HOME (default ~/.cpu-guard), CPU_GUARD_TRASH (trash command for old releases).
# Usage: sh install.sh [--help] [--version]
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
VERSION=$(cat "$REPO/VERSION")
case "${1:-}" in
  --version) printf '%s\n' "$VERSION"; exit 0 ;;
  -h|--help)
    printf 'CPU Savior install %s\n' "$VERSION"
    printf 'Copy the CLI and door hook into ~/.claude, register the hook.\n'
    printf 'Env: CPU_GUARD_CLAUDE_DIR, CPU_GUARD_SETTINGS, CPU_GUARD_HOME\n'
    exit 0 ;;
esac
CLAUDE_DIR=${CPU_GUARD_CLAUDE_DIR:-$HOME/.claude}
SETTINGS=${CPU_GUARD_SETTINGS:-$CLAUDE_DIR/settings.json}
GUARD_HOME=${CPU_GUARD_HOME:-$HOME/.cpu-guard}
STAMP=$(date +%Y%m%d-%H%M%S)
PY=$(command -v python3 || true)
[ -n "$PY" ] || { echo "install: python3 not found" >&2; exit 1; }
# A Claude Code folder with no settings.json yet (a fresh install): start an empty one. No folder at all = Claude Code is not here.
if [ ! -f "$SETTINGS" ]; then
  [ -d "$CLAUDE_DIR" ] || { echo "install: no Claude Code folder at $CLAUDE_DIR" >&2; exit 1; }
  printf '{}\n' > "$SETTINGS" || { echo "install: could not create $SETTINGS" >&2; exit 1; }
  printf 'created %s (there was none)\n' "$SETTINGS"
fi
"$PY" -c 'import json,sys; json.load(open(sys.argv[1]))' "$SETTINGS" 2>/dev/null || { echo "install: $SETTINGS is not valid JSON; nothing changed" >&2; exit 1; }

mkdir -p "$CLAUDE_DIR/scripts/cpu-guard-lib" "$CLAUDE_DIR/hooks" "$CLAUDE_DIR/archive" "$GUARD_HOME/logs"

TRASH=${CPU_GUARD_TRASH:-}
if [ -z "$TRASH" ]; then
  for t in /usr/bin/trash /usr/local/bin/trash; do
    if [ -x "$t" ]; then TRASH=$t; break; fi
  done
fi

put() { # src dest mode
  if [ -f "$2" ] && ! cmp -s "$1" "$2"; then
    cp "$2" "$CLAUDE_DIR/archive/$(basename "$2").$STAMP-before-cpu-guard-$VERSION"
    printf 'replaced %s (old copy in %s/archive/)\n' "$2" "$CLAUDE_DIR"
  elif [ ! -f "$2" ]; then
    printf 'installed %s\n' "$2"
  fi
  cp "$1" "$2.new.$$"
  chmod "$3" "$2.new.$$"
  mv -f "$2.new.$$" "$2"
}
LIBDIR="$CLAUDE_DIR/scripts/cpu-guard-lib"
[ -f "$REPO/lib/cpuguard/__init__.py" ] || { echo "install: no cpuguard package at $REPO/lib/cpuguard" >&2; exit 1; }
SUM=$(cd "$REPO/lib" && find cpuguard -type f -name '*.py' | LC_ALL=C sort | while IFS= read -r f; do printf '%s\n' "$f"; cat "$f"; done | shasum | cut -c1-7)
RELEASE="cpuguard-$VERSION-$SUM"
put "$REPO/lib/houselog.py" "$LIBDIR/houselog.py" 644
if [ -f "$LIBDIR/$RELEASE/__init__.py" ]; then
  printf 'release %s already installed\n' "$RELEASE"
else
  STAGE="$LIBDIR/.incoming.$$"
  mkdir -p "$STAGE"
  (cd "$REPO/lib/cpuguard" && find . -type f -name '*.py') | while IFS= read -r f; do
    mkdir -p "$STAGE/$(dirname "$f")"
    cp "$REPO/lib/cpuguard/$f" "$STAGE/$f"
  done
  mv "$STAGE" "$LIBDIR/$RELEASE"
  printf 'installed release %s\n' "$RELEASE"
fi
PREVIOUS=$(cat "$LIBDIR/current" 2>/dev/null || true)
printf '%s\n' "$RELEASE" > "$LIBDIR/current.new.$$"
mv -f "$LIBDIR/current.new.$$" "$LIBDIR/current"
for old in "$LIBDIR"/cpuguard-*; do
  [ -d "$old" ] || continue
  name=$(basename "$old")
  [ "$name" = "$RELEASE" ] || [ "$name" = "$PREVIOUS" ] && continue
  if [ -n "$TRASH" ]; then
    "$TRASH" "$old" && printf 'trashed old release %s\n' "$old" || printf 'could not trash old release %s\n' "$old" >&2
  else
    printf 'left old release %s (no trash command)\n' "$old"
  fi
done
put "$REPO/bin/cpu-guard" "$CLAUDE_DIR/scripts/cpu-guard" 755
put "$REPO/hooks/cpu-guard-door" "$CLAUDE_DIR/hooks/cpu-guard-door" 755
put "$REPO/hooks/cpu-guard-door.py" "$CLAUDE_DIR/hooks/cpu-guard-door.py" 644

HOOK="$CLAUDE_DIR/hooks/cpu-guard-door"
BACKUP="$CLAUDE_DIR/archive/$(basename "$SETTINGS").$STAMP-before-cpu-guard"
"$PY" - "$SETTINGS" "$HOOK" "$BACKUP" <<'PYEOF'
import json, os, shutil, sys
path, hook, backup = sys.argv[1:4]
with open(path) as f:
    raw = f.read()
d = json.loads(raw)
pre = d.setdefault("hooks", {}).setdefault("PreToolUse", [])
group = next((g for g in pre if g.get("matcher") == "Bash"), None)
if group is None:
    group = {"matcher": "Bash", "hooks": []}
    pre.append(group)
if any(str(h.get("command", "")).endswith("/cpu-guard-door") for g in pre for h in g.get("hooks", [])):
    print("hook already registered in %s" % path)
    sys.exit(0)
group.setdefault("hooks", []).append({"type": "command", "command": hook, "timeout": 5})
shutil.copy2(path, backup)
tmp = path + ".tmp.%d" % os.getpid()
with open(tmp, "w") as f:
    f.write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
os.replace(tmp, path)
print("registered %s in %s (backup %s)" % (hook, path, backup))
PYEOF
printf 'CPU Savior %s installed.\n' "$VERSION"
if [ -x "$CLAUDE_DIR/scripts/sync-claude-setup.sh" ]; then printf 'Next: ~/.claude/scripts/sync-claude-setup.sh (carries it to the other accounts and Macs)\n'; fi
