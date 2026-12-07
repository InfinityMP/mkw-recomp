#!/usr/bin/env bash
# Opens a runtime build (a pull request's, main's) on the desktop for a person to use with their own eyes and hands:
# the start screen with the game files ready, the new interface, and a window that takes the keyboard.
#
# Why: the 07/12/2026 look at #1115 took three wrong windows. A `--runtime-only` build carries another RT_GAME_ID than
# build/dist/linux's mkwgame.so, so the start screen asked to set the game up; without MKW_SHELL=native it was the
# classic start screen, which has no Get Mods page; and an agent's environment carries MKW_BACKGROUND_WINDOW and
# MKW_ASSUME_FOCUS, with which the window never takes the keyboard. This script puts it together once: a folder
# (default scratchpad/demo) with build/dist/linux's game code and caches linked, game/'s exefs and romfs, the build's
# own mkw and mkwgame.id, the setup's Python with the build's tools/ copied (the pages run tools/mod/*.py from there),
# and the libraries the binary lacks from build/sysroot. It first opens the start screen on its own Xvfb display
# and needs "game files ready" in the log (and a screenshot in scratchpad/tmp/demo-check.png) before the desktop
# gets it. Mods installed there stay in the folder; "Play" needs a game code of the binary's id (a full build).
#
# Usage: tools/test/demo.sh [--mkw PATH] [--tools DIR] [--dir DIR] [--root DIR] [--check-only]
#   --mkw    the runtime (default build/dist/linux/mkw); its mkwgame.id is taken from beside it when there is one
#   --tools  the tools/ to copy (default: the one of the binary's checkout, ../../../tools from the binary)
#   --root   the checkout whose build/ (prepared game, sysroot) and game/ are used (default: this one; a worktree's
#            build has only the runtime, so from a worktree it is the main checkout)
#   --check-only  build the folder and check it on Xvfb, without opening it on the desktop
set -euo pipefail
root=$(realpath "$(dirname "$0")/../..")
mkw="" tools="" dir="" check_only=0
while [ $# -gt 0 ]; do   # paths as the caller gave them, from where it stands
  case $1 in
    --mkw) mkw=$(realpath "$2"); shift 2 ;;
    --tools) tools=$(realpath "$2"); shift 2 ;;
    --dir) dir=$(realpath -m "$2"); shift 2 ;;
    --root) root=$(realpath "$2"); shift 2 ;;
    --check-only) check_only=1; shift ;;
    *) echo "usage: ${0##*/} [--mkw PATH] [--tools DIR] [--dir DIR] [--root DIR] [--check-only]" >&2; exit 2 ;;
  esac
done
for t in Xvfb xdotool import; do command -v $t >/dev/null || { echo "${0##*/}: needs $t" >&2; exit 2; }; done
cd "$root"
[ -n "$mkw" ] || mkw=$root/build/dist/linux/mkw
[ -n "$dir" ] || dir=$root/scratchpad/demo
[ -x "$mkw" ] || { echo "${0##*/}: no executable $mkw" >&2; exit 2; }
dist=$root/build/dist/linux
[ -f "$dist/mkwgame.so" ] || { echo "${0##*/}: no prepared game in $dist (a full build)" >&2; exit 2; }
[ -d "$root/game/exefs" ] || { echo "${0##*/}: no game/ copy (dev/tools/link.sh)" >&2; exit 2; }
[ -n "$tools" ] || tools=$(realpath "$(dirname "$mkw")/../../../tools")
[ -f "$tools/mod/gamebanana.py" ] || { echo "${0##*/}: no tools/ at $tools (--tools)" >&2; exit 2; }
if pgrep -x mkw >/dev/null; then echo "${0##*/}: an mkw already runs (pgrep -x mkw): one at a time" >&2; exit 1; fi

# the folder, made again each time (only the installed mods under mods/ are kept)
mkdir -p "$dir"
dir=$(realpath "$dir")
find "$dir" -mindepth 1 -maxdepth 1 ! -name mods -exec rm -rf {} +
for e in "$dist"/*; do
  case ${e##*/} in mkw|mkwgame.id|setup|mods|exefs|romfs|lib|*.ini|*.log) ;; *) ln -s "$(realpath "$e")" "$dir/" ;; esac
done
ln -s "$(realpath "$root/game/exefs")" "$dir/exefs"
ln -s "$(realpath "$root/game/romfs")" "$dir/romfs"
cp "$mkw" "$dir/mkw"
if [ -f "$(dirname "$mkw")/mkwgame.id" ]; then cp "$(dirname "$mkw")/mkwgame.id" "$dir/"; else cp "$dist/mkwgame.id" "$dir/"; fi
mkdir -p "$dir/setup/src" "$dir/lib"
for e in "$dist"/setup/*; do [ "${e##*/}" = src ] || ln -s "$(realpath "$e")" "$dir/setup/"; done
for e in "$dist"/setup/src/*; do [ "${e##*/}" = tools ] || ln -s "$(realpath "$e")" "$dir/setup/src/"; done
cp -r "$tools" "$dir/setup/src/tools"
# the libraries a --dist build links from the sysroot (libvpx.so.6...), when this system has another version
for lib in $(ldd "$dir/mkw" | awk '/not found/ {print $1}'); do
  found=$(find "$root/build/sysroot" -name "$lib*" -type f -print -quit)
  [ -n "$found" ] || { echo "${0##*/}: $lib missing and not in build/sysroot" >&2; exit 1; }
  ln -s "$found" "$dir/lib/$lib"
done

# the check: the start screen on its own display, with the game files ready
mkdir -p scratchpad/tmp
n=90
while [ -e "/tmp/.X$n-lock" ] && [ $n -lt 199 ]; do n=$((n + 1)); done
Xvfb ":$n" -screen 0 1600x900x24 >/dev/null 2>&1 &
xp=$!
trap 'kill "$xp" 2>/dev/null || true' EXIT
log=$dir/check.log
(cd "$dir" && env -u WAYLAND_DISPLAY -u MKW_BACKGROUND_WINDOW -u MKW_ASSUME_FOCUS DISPLAY=":$n" SDL_VIDEO_DRIVER=x11 \
  MKW_SHELL=native timeout 20 ./mkw --launcher >"$log" 2>&1) &
p=$!
for _ in $(seq 100); do grep -q 'start screen' "$log" 2>/dev/null && break; sleep 0.1; done
sleep 3
DISPLAY=":$n" import -window root "$root/scratchpad/tmp/demo-check.png" || true
kill "$p" 2>/dev/null || true
wait "$p" 2>/dev/null || true
if ! grep -q 'start screen (native), game files ready' "$log"; then
  echo "${0##*/}: the start screen is not ready on Xvfb; its log: $log" >&2
  grep -m3 'start screen\|FATAL\|error' "$log" >&2 || true
  exit 1
fi
echo "checked on Xvfb: $(grep -m1 'start screen' "$log" | sed 's/^\[host\] //'); screenshot scratchpad/tmp/demo-check.png"
[ "$check_only" = 1 ] && exit 0

# the desktop: a window that takes the keyboard, outliving this script
cd "$dir"
env -u MKW_BACKGROUND_WINDOW -u MKW_ASSUME_FOCUS MKW_SHELL=native nohup ./mkw --launcher >"$dir/demo.log" 2>&1 </dev/null &
echo "opened on the desktop: pid $!, log $dir/demo.log"
