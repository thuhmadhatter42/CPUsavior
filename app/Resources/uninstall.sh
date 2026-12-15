#!/bin/sh
set -u

main() {
  DRY=0 KEEP=0 ASK=0 HOME_DIR=${HOME:-} OWNER= ROOT= MANIFEST=
  while [ $# -gt 0 ]; do
    case $1 in
      --dry-run) DRY=1 ;;
      --keep-data) KEEP=1 ;;
      --needs-admin) ASK=1 ;;
      --manifest) shift; MANIFEST=${1:-} ;;
      --home) shift; HOME_DIR=${1:-} ;;
      --user) shift; OWNER=${1:-} ;;
      --root) shift; ROOT=${1:-} ;;
      *) echo "unknown argument: $1" >&2; return 2 ;;
    esac
    shift
  done
  [ -n "$MANIFEST" ] || MANIFEST="$(dirname "$0")/uninstall.manifest"
  [ -f "$MANIFEST" ] || { echo "no manifest: '$MANIFEST'" >&2; return 2; }
  [ -n "$HOME_DIR" ] && [ -d "$HOME_DIR" ] || { echo "no home directory: '$HOME_DIR'" >&2; return 2; }
  [ -n "$OWNER" ] || OWNER=$(stat -f %Su "$HOME_DIR")
  TRASH="$HOME_DIR/.Trash"
  FAILED=0
  NEEDS=no

  NAME= ; NOTES= ; APPS= ; NITEMS=0
  LINENO_M=0
  while IFS= read -r line || [ -n "$line" ]; do
    LINENO_M=$((LINENO_M + 1))
    line=$(printf '%s' "$line" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    case $line in ''|'#'*) continue ;; esac
    kind=$(printf '%s' "$line" | sed -e 's/[[:space:]].*$//')
    rest=$(printf '%s' "$line" | sed -e 's/^[^[:space:]]*[[:space:]]*//')
    [ -n "$rest" ] || { echo "manifest line $LINENO_M: '$kind' has no value" >&2; return 2; }
    case $kind in
      name) NAME=$rest ;;
      note) ;;
      receipt) NITEMS=$((NITEMS + 1)) ;;
      system|app)
        case $rest in /*) ;; *) echo "manifest line $LINENO_M: $kind path must be absolute: $rest" >&2; return 2 ;; esac
        NITEMS=$((NITEMS + 1)) ;;
      user|data)
        case $rest in /*|'~'*) echo "manifest line $LINENO_M: $kind path is relative to the home folder (no leading / or ~): $rest" >&2; return 2 ;; esac
        NITEMS=$((NITEMS + 1)) ;;
      *) echo "manifest line $LINENO_M: unknown kind '$kind'" >&2; return 2 ;;
    esac
    case $kind in system|app|user|data)
      case "/$rest/" in */../*) echo "manifest line $LINENO_M: '..' is not allowed: $rest" >&2; return 2 ;; esac
      case $rest in /|/Applications|/Library|/System|/Users|Library|Documents|Desktop|Downloads|'Library/Application Support'|Library/Preferences|Library/Logs|Library/Caches)
        echo "manifest line $LINENO_M: refusing to remove a shared folder: $rest" >&2; return 2 ;; esac ;;
    esac
  done < "$MANIFEST"
  [ -n "$NAME" ] || { echo "manifest has no 'name' line" >&2; return 2; }
  [ "$NITEMS" -gt 0 ] || { echo "manifest lists nothing to remove" >&2; return 2; }
  case $NAME in *APP_NAME*) echo "manifest still has the APP_NAME placeholder: fill it in" >&2; return 2 ;; esac

  say() { if [ "$DRY" = 1 ]; then echo "would $*"; else echo "$*"; fi; }

  ensure_trash() {
    if [ -L "$TRASH" ]; then
      echo "REFUSED: $TRASH is a symbolic link, not a folder — nothing is moved into it" >&2
      exit 1
    fi
    [ -d "$TRASH" ] && return 0
    mkdir -m 700 "$TRASH" || return 1
    if [ "$(id -u)" = 0 ]; then
      if [ -L "$TRASH" ] || [ ! -d "$TRASH" ]; then
        echo "REFUSED: $TRASH changed under us (a link, or not a folder) — not giving it to $OWNER" >&2
        exit 1
      fi
      chown -h "$OWNER" "$TRASH" || { echo "FAILED to give $TRASH to $OWNER" >&2; return 1; }
    fi
    return 0
  }

  movable() {
    parent=$(dirname "$1")
    [ -w "$parent" ] || return 1
    [ "$(id -u)" = 0 ] && return 0
    if [ -d "$1" ] && [ ! -L "$1" ] && [ ! -w "$1" ]; then return 1; fi
    if [ -k "$parent" ] && [ "$(stat -f %Su "$1" 2>/dev/null)" != "$(id -un)" ]; then return 1; fi
    return 0
  }

  trash_item() {
    p=$1
    if [ ! -e "$p" ] && [ ! -L "$p" ]; then [ "$ASK" = 1 ] || echo "absent $p"; return 0; fi
    if [ "$ASK" = 1 ]; then movable "$p" || NEEDS=yes; return 0; fi
    base=$(basename "$p"); dest="$TRASH/$base"
    n=0; while [ -e "$dest" ] || [ -L "$dest" ]; do n=$((n + 1)); dest="$TRASH/$base $n"; done
    say "move $p -> $dest"
    [ "$DRY" = 1 ] && return 0
    ensure_trash && mv "$p" "$dest" || { echo "FAILED to move $p" >&2; FAILED=1; return 1; }
    if [ "$(id -u)" = 0 ]; then chown -R "$OWNER" "$dest" 2>/dev/null || true; fi
    return 0
  }

  forget_receipt() {
    id=$1
    if [ -n "$ROOT" ]; then [ "$ASK" = 1 ] || say "forget receipt $id (fixture: not run)"; return 0; fi
    if pkgutil --pkg-info "$id" >/dev/null 2>&1; then
      if [ "$ASK" = 1 ]; then NEEDS=yes; return 0; fi
      say "forget receipt $id"
      [ "$DRY" = 1 ] || pkgutil --forget "$id" >/dev/null 2>&1 || { echo "FAILED to forget $id" >&2; FAILED=1; }
    else
      [ "$ASK" = 1 ] || echo "absent receipt $id"
    fi
  }

  while IFS= read -r line || [ -n "$line" ]; do
    line=$(printf '%s' "$line" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    case $line in ''|'#'*) continue ;; esac
    kind=$(printf '%s' "$line" | sed -e 's/[[:space:]].*$//')
    rest=$(printf '%s' "$line" | sed -e 's/^[^[:space:]]*[[:space:]]*//')
    case $kind in
      system) trash_item "$ROOT$rest" ;;
      user) trash_item "$HOME_DIR/$rest" ;;
      data)
        if [ "$KEEP" = 1 ]; then [ "$ASK" = 1 ] || echo "keep $HOME_DIR/$rest"
        else trash_item "$HOME_DIR/$rest"; fi ;;
      receipt) forget_receipt "$rest" ;;
      app) APPS="$APPS$rest
" ;;
      note) NOTES="$NOTES$rest
" ;;
    esac
  done < "$MANIFEST"
  while IFS= read -r a; do
    [ -n "$a" ] && trash_item "$ROOT$a"
  done <<EOF
$APPS
EOF

  if [ "$ASK" = 1 ]; then echo "$NEEDS"; return 0; fi
  [ "$FAILED" = 0 ] || return 1
  [ -z "$NOTES" ] || printf '%s' "$NOTES"
  echo "DONE"
  return 0
}

main "$@"
exit $?
