#!/usr/bin/env bash
# The dock sim on this PC's desktop from an SSH shell: borrows the desktop session's display (KDE Wayland, its
# XWayland) and opens the sim there.
#   sim/desktop.sh view [flow] [pick|return] [--dx 0 --dz 0 --zc 8.45 --speed 0.5]
#                         MuJoCo's viewer running a flow (default: proposed return); pause, drag, zoom
#   sim/desktop.sh tour   the returns of the old macro, today's macro and the proposed one, one after another
#   sim/desktop.sh freecad [flow] [pick|return]
#                         the FreeCAD stage (build/limn-stage.FCStd) with the run replayed on it
#   sim/desktop.sh movie [flow] [pick|return] [--speed 1 --dx ..]
#                         a video rendered offscreen (no window needed), then played on the desktop
# Ctrl-C ends it; --bg leaves it on the desktop after the SSH session closes (log: build/desktop.log).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)

session() {
    # the display, X authority and buses of the user's desktop, read off its shell
    local pid
    pid=$(pgrep -u "$USER" -x plasmashell | head -1 || true)
    [ -n "$pid" ] || { echo "no desktop session (plasmashell) for $USER" >&2; exit 1; }
    while IFS= read -r -d '' kv; do
        case "$kv" in
            DISPLAY=*|WAYLAND_DISPLAY=*|XAUTHORITY=*|XDG_RUNTIME_DIR=*|DBUS_SESSION_BUS_ADDRESS=*) export "$kv" ;;
        esac
    done < "/proc/$pid/environ"
}

run() {
    if [ "${BG:-0}" = 1 ]; then
        setsid nohup "$@" > "$here/build/desktop.log" 2>&1 &
        echo "on the desktop (pid $!), log: $here/build/desktop.log"
    else
        "$@"
    fi
}

BG=0
args=()
for a in "$@"; do [ "$a" = "--bg" ] && BG=1 || args+=("$a"); done
set -- "${args[@]:-view}"
what=$1; shift || true
session
cd "$here"
py() { env -u VIRTUAL_ENV uv run --quiet python "$@"; }

case "$what" in
    view)
        flow=${1:-proposed}; act=${2:-return}; shift 2 2>/dev/null || shift $#
        run env PYTHONPATH="$here" uv run --quiet python -m dock.view "$flow" "$act" "$@" ;;
    tour)
        for flow in old_macro macro proposed; do
            echo "-- $flow return"
            env PYTHONPATH="$here" uv run --quiet python -m dock.view "$flow" return --seconds 4
        done ;;
    freecad)
        flow=${1:-proposed}; act=${2:-return}
        mkdir -p build/runs
        PYTHONPATH="$here" py -m dock.trace "$flow" "$act" --out "build/runs/$flow-$act.json"
        # the snap reads only under the home directory: the stage and the run from build/
        run env SIM_REPLAY="$here/build/runs/$flow-$act.json" /snap/bin/freecad "$here/build/limn-stage.FCStd" \
            "$here/fc_replay.py" ;;
    movie)
        flow=${1:-proposed}; act=${2:-return}; shift 2 2>/dev/null || shift $#
        mkdir -p build/movies
        out="$here/build/movies/$flow-$act.mp4"
        PYTHONPATH="$here" py -m dock.movie "$flow" "$act" --out "$out" "$@"
        BG=1 run xdg-open "$out" ;;
    *)
        sed -n '2,12p' "$0"; exit 2 ;;
esac
