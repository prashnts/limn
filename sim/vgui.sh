#!/usr/bin/env bash
# FreeCAD's GUI on a private, invisible desktop, for scripts that need the real GUI (colours and joint icons in the
# saved file, the Assembly simulation classes, mouse drags): kwin --virtual with its own D-Bus and Xwayland.
#   sim/vgui.sh <script.py> [timeout s]      FreeCAD's log -> build/rig/fc.log
# QT_QPA_PLATFORM=offscreen is not enough: opening a large .FCStd hangs there (FreeCAD 1.1.4 snap).
set -u
here=$(cd "$(dirname "$0")" && pwd)
work=$here/build/rig
mkdir -p "$work"
script=$(realpath "$1")
limit=${2:-600}
inner=$work/.vgui-inner.sh
cat >| "$inner" <<EOF
#!/usr/bin/env bash
# the snap needs the user's session bus (kwin runs on its own)
DBUS_SESSION_BUS_ADDRESS=unix:path=\$XDG_RUNTIME_DIR/bus QT_QPA_PLATFORM=xcb timeout $limit \\
  /snap/bin/freecad --log-file "$work/fc.log" "$script" > "$work/vgui-fc.out" 2>&1
echo "freecad exit \$?" > "$work/vgui-exit.txt"
EOF
chmod +x "$inner"
timeout $((limit + 30)) dbus-run-session -- kwin_wayland --virtual --width 1600 --height 1000 \
  --socket "wl-rig-$$" --xwayland --no-lockscreen --no-global-shortcuts --exit-with-session "$inner" \
  > "$work/vgui-kwin.out" 2>&1
cat "$work/vgui-exit.txt"
