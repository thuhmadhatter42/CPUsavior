#!/bin/sh
# CPU Savior uninstall. Removes the hook entry from settings.json (backup into archive/ first) and
# moves the installed files to the Trash. Keeps ~/.cpu-guard (config, state, logs) unless --all.
# Env (tests): CPU_GUARD_CLAUDE_DIR, CPU_GUARD_SETTINGS, CPU_GUARD_HOME, CPU_GUARD_TRASH (trash command).
# Usage: sh uninstall.sh [--all] [--help] [--version]
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
VERSION=$(cat "$REPO/VERSION")
ALL=0
case "${1:-}" in
  --version) printf '%s\n' "$VERSION"; exit 0 ;;
  -h|--help)
    printf 'CPU Savior uninstall %s\n' "$VERSION"
    printf 'Remove the hook entry, Trash the installed files.\n'
    printf -- '--all also Trashes ~/.cpu-guard (config, state, logs).\n'
    exit 0 ;;
  --all) ALL=1 ;;
esac
CLAUDE_DIR=${CPU_GUARD_CLAUDE_DIR:-$HOME/.claude}
SETTINGS=${CPU_GUARD_SETTINGS:-$CLAUDE_DIR/settings.json}
GUARD_HOME=${CPU_GUARD_HOME:-$HOME/.cpu-guard}
STAMP=$(date +%Y%m%d-%H%M%S)
PY=$(command -v python3 || true)
# The hook entry comes out of settings.json with python3, as install.sh put it in. Without it, stop before any change:
# trashing the files but leaving the entry would point every Bash call at a hook that is gone.
[ -n "$PY" ] || { echo "uninstall: python3 not found; nothing changed" >&2; exit 1; }
TRASH=${CPU_GUARD_TRASH:-}
if [ -z "$TRASH" ]; then
  for t in /usr/bin/trash /usr/local/bin/trash; do
    if [ -x "$t" ]; then TRASH=$t; break; fi
  done
fi
# No trash command (macOS before 14 has none): move into ~/.Trash under a name that cannot collide. Never rm.
move_to_trash() {
  mkdir -p "$HOME/.Trash" || return 1
  for p in "$@"; do
    base=$(basename "$p"); dest="$HOME/.Trash/$base"; n=0
    while [ -e "$dest" ] || [ -L "$dest" ]; do n=$((n + 1)); dest="$HOME/.Trash/$base $n"; done
    mv "$p" "$dest" || return 1
  done
}
[ -n "$TRASH" ] || TRASH=move_to_trash

if [ -f "$SETTINGS" ]; then
  mkdir -p "$CLAUDE_DIR/archive"
  BACKUP="$CLAUDE_DIR/archive/$(basename "$SETTINGS").$STAMP-before-cpu-guard-uninstall"
  "$PY" - "$SETTINGS" "$BACKUP" <<'PYEOF'
import json, os, shutil, sys
path, backup = sys.argv[1:3]
with open(path) as f:
    d = json.loads(f.read())
changed = False
for g in d.get("hooks", {}).get("PreToolUse", []):
    keep = [h for h in g.get("hooks", []) if not str(h.get("command", "")).endswith("/cpu-guard-door")]
    if len(keep) != len(g.get("hooks", [])):
        g["hooks"] = keep
        changed = True
if not changed:
    print("no hook entry in %s" % path)
    sys.exit(0)
shutil.copy2(path, backup)
tmp = path + ".tmp.%d" % os.getpid()
with open(tmp, "w") as f:
    f.write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
os.replace(tmp, path)
print("removed the hook entry from %s (backup %s)" % (path, backup))
PYEOF
fi

for f in "$CLAUDE_DIR/hooks/cpu-guard-door" "$CLAUDE_DIR/hooks/cpu-guard-door.py" "$CLAUDE_DIR/scripts/cpu-guard" "$CLAUDE_DIR/scripts/cpu-guard-lib"; do
  if [ -e "$f" ]; then
    "$TRASH" "$f"
    printf 'trashed %s\n' "$f"
  fi
done
if [ "$ALL" = 1 ] && [ -d "$GUARD_HOME" ]; then
  "$TRASH" "$GUARD_HOME"
  printf 'trashed %s\n' "$GUARD_HOME"
elif [ -d "$GUARD_HOME" ]; then
  printf 'kept %s (config, state, logs); use --all to Trash it\n' "$GUARD_HOME"
fi
printf 'CPU Savior uninstalled.\n'
if [ -x "$CLAUDE_DIR/scripts/sync-claude-setup.sh" ]; then printf 'Next: ~/.claude/scripts/sync-claude-setup.sh (carries it to the other accounts and Macs)\n'; fi
