#!/bin/bash
# Lay out an inkjet v1 board (the cartridge's top, 48 x 31.8): place from <board>.place.json, route on one copper side
# with wire links on B.Links (router.py), then (power) a GND pour and its island links, into the board file, and the
# Kapton mask (tools/kapton.py).
#   tools/inkjet_v1/run.sh driver|power      (from docs/kicad; KiCad closed; pcbnew = the system python's bindings)
# Writes over the board's tracks, vias and zones (not its parts' other properties). Work files go to $TMPDIR.
set -e
cd "$(dirname "$0")/../.."
T=tools/inkjet_v1; W=$(mktemp -d)
case $1 in
  driver) B=inkjet_v1_driver_board;;
  power) B=inkjet_v1_power_board;;
  *) echo "usage: $0 driver|power"; exit 1;;
esac
PY=/usr/bin/python3                                    # pcbnew
$PY $T/place.py $B.kicad_pcb $T/$1.place.json $W/pads.json place
$PY $T/place.py $B.kicad_pcb $T/$1.place.json $W/pads.json dump
if [ "$1" = driver ]; then
  python3 $T/router.py $W/pads.json $W/routes.json $T/driver.opt.json | tail -1
  python3 $T/apply.py $B.kicad_pcb $W/routes.json
else
  python3 $T/router.py $W/pads.json $W/r1.json $T/power.opt.json | tail -1      # signals (GND skipped)
  command cp -f $B.kicad_pcb $W/p1.kicad_pcb
  python3 $T/apply.py $W/p1.kicad_pcb $W/r1.json
  $PY $T/zone.py $W/p1.kicad_pcb GND                                             # the pour, to link its islands
  python3 - $T/power.opt.json $W <<'PY'
import json, sys
o = json.load(open(sys.argv[1])); w = sys.argv[2]
o.update(order=['GND'], only=['GND'], bend=True, attempts=1, skip=[], pre_routes=f'{w}/r1.json', preload=[f'{w}/p1.kicad_pcb', 'GND', 100, 100])
json.dump(o, open(f'{w}/opt2.json', 'w'))
PY
  python3 $T/router.py $W/pads.json $W/r2.json $W/opt2.json | tail -1
  python3 $T/apply.py $B.kicad_pcb $W/r2.json
  $PY $T/zone.py $B.kicad_pcb GND
fi
$PY -I tools/kapton.py $B.kicad_pcb | tail -1                                  # the mask follows the link pads
kicad-cli pcb drc --severity-all --schematic-parity -o $W/drc.rpt $B.kicad_pcb >/dev/null || true
grep -E "^\*\* Found" $W/drc.rpt
echo "work files: $W"
