# add (or replace) a GND pour over the whole board on F.Cu (text), then fill it with pcbnew in this process.
# The v1 outline (100, 100) + 48 x 31.8; floating islands (no GND item) go (island_removal_mode 0), the router links the rest.
#   /usr/bin/python3 zone.py board.kicad_pcb [net]
import re, sys, uuid
src = sys.argv[1]
net = sys.argv[2] if len(sys.argv) > 2 else 'GND'
t = open(src).read()
t = re.sub(r'\n\t\(zone\b.*?\n\t\)', '', t, flags=re.S)
n = re.search(rf'\n\t\(net (\d+) "{re.escape(net)}"\)', t).group(1)
x0, y0, x1, y1 = 100, 100, 148, 131.8
z = f'''\t(zone (net {n}) (net_name "{net}") (layer "F.Cu") (uuid "{uuid.uuid4()}") (hatch edge 0.5)
\t\t(connect_pads yes (clearance 0.5)) (min_thickness 0.5) (filled_areas_thickness no)
\t\t(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.6) (island_removal_mode 0) (island_area_min 2))
\t\t(polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})))
\t)'''
i = t.rstrip().rfind(')')
open(src, 'w').write(t[:i] + z + '\n' + t[i:])
import pcbnew
b = pcbnew.LoadBoard(src)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save(src)
print('zone filled')
