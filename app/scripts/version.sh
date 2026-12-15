#!/bin/sh
set -eu
FILE=VERSION
[ "${1:-}" = "--file" ] && { FILE=${2:?--file needs a path}; shift 2; }
CMD=${1:-show}
[ $# -gt 0 ] && shift

read_version() {
  [ -f "$FILE" ] || { echo "no VERSION file at $FILE" >&2; exit 2; }
  V=$(tr -d '[:space:]' < "$FILE")
  echo "$V" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || { echo "bad version '$V' in $FILE (want N.N.N)" >&2; exit 2; }
}

case $CMD in
  show)
    read_version; echo "$V" ;;
  bump)
    read_version
    LAST=${V##*.}; HEAD=${V%.*}
    NEW="$HEAD.$((LAST + 1))"
    printf '%s\n' "$NEW" > "$FILE"
    echo "$V -> $NEW" ;;
  tag)
    PROJECT=${1:?usage: version.sh tag <PROJECT>}
    read_version
    DIR=$(cd "$(dirname "$FILE")" && pwd)
    TAG="$PROJECT-$V"
    if git -C "$DIR" rev-parse -q --verify "refs/tags/$TAG" >/dev/null 2>&1; then
      echo "tag $TAG already exists: a shipped version is never re-tagged. Run: version.sh bump" >&2; exit 1
    fi
    git -C "$DIR" tag "$TAG" || { echo "git tag $TAG failed" >&2; exit 1; }
    echo "tagged $TAG" ;;
  plist)
    PLIST=${1:?usage: version.sh plist <Info.plist>}
    read_version
    [ -f "$PLIST" ] || { echo "no Info.plist at $PLIST" >&2; exit 2; }
    DIR=$(cd "$(dirname "$FILE")" && pwd)
    BUILD=$(git -C "$DIR" rev-list --count HEAD 2>/dev/null || echo 0)
    plutil -replace CFBundleShortVersionString -string "$V" "$PLIST" || { echo "could not write the version into $PLIST" >&2; exit 1; }
    plutil -replace CFBundleVersion -string "$BUILD" "$PLIST" || { echo "could not write the build number into $PLIST" >&2; exit 1; }
    echo "$PLIST: $V ($BUILD)" ;;
  web)
    JS=${1:?usage: version.sh web <house-config.js>}
    read_version
    [ -f "$JS" ] || { echo "no file at $JS" >&2; exit 2; }
    grep -Eq "version: '[^']*'" "$JS" || { echo "$JS has no  version: '...'  line to stamp" >&2; exit 1; }
    sed -i '' "s/version: '[^']*'/version: '$V'/" "$JS" || { echo "could not write the version into $JS" >&2; exit 1; }
    echo "$JS: $V" ;;
  cli)
    CLIF=${1:?usage: version.sh cli <cpu-guard-file>}
    read_version
    [ -f "$CLIF" ] || { echo "no file at $CLIF" >&2; exit 2; }
    grep -Eq '^__version__ = "[^"]*"' "$CLIF" || { echo "$CLIF has no  __version__ = \"...\"  line to stamp" >&2; exit 1; }
    sed -i '' "s/^__version__ = \"[^\"]*\"/__version__ = \"$V\"/" "$CLIF" || { echo "could not write the version into $CLIF" >&2; exit 1; }
    echo "$CLIF: $V" ;;
  *)
    echo "unknown command: $CMD (show | bump | tag <PROJECT> | plist <file> | web <file> | cli <file>)" >&2; exit 2 ;;
esac
