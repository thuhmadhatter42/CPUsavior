#!/bin/sh
# render.sh <file.svg> [size]  -> <file>.png (transparent, size x size, default 1024) via headless Brave
set -e
svg="$1"; size="${2:-1024}"; out="${svg%.svg}.png"; [ "$size" != 1024 ] && out="${svg%.svg}-$size.png"
abs="$(cd "$(dirname "$svg")" && pwd)/$(basename "$svg")"
"/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" --headless=new --disable-gpu --hide-scrollbars \
  --default-background-color=00000000 --window-size=1024,1024 --screenshot="$out" "file://$abs" >/dev/null 2>&1
[ "$size" != 1024 ] && sips -Z "$size" "$out" >/dev/null
echo "$out"
