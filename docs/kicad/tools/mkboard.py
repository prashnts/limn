# Make a board of its own for one sheet (the Aux PCB, the beam bed; the hub board: merged into LIT 2026-11-10): the sheet's parts that have a
# footprint, with the netlist's nets, placed in rows on the board (not routed). limn.kicad_pcb stays the plot bed
# board's: these sheets' parts are "not on board" there (sheets_b.own_board), so Update PCB never brings them in.
# Never writes over an existing board (--force does); later changes: by hand, or a sync like tools/sync.py.
#
#   python3 tools/mkboard.py aux|beam|head|cam|ink|power|fire1|fire0|v1drv|v1pwr [--force]
import json, re, sys, subprocess, tempfile
from pathlib import Path
import pcbnew

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from kicad_gen import perfboard  # noqa: E402

P = 2.54
# a first placement, to move: perfboards in holes from the first one (col, row; SMD at .5 bridges two holes),
# the beam bed in mm from the board's first grid point; (col, row, rotation)
LAYOUT = {
    'aux': {'U601': (1, 1, 0), 'Q601': (11, 4, 0), 'BZ601': (16, 4, 0), 'J601': (7, 12, 0)},
    'beam': {'U851': (1.27, 2.54, 0), 'R860': (20.3, 1.5, 0), 'R861': (20.3, 5.0, 0),
             'R852': (25.0, 2.0, 0), 'R854': (25.0, 5.0, 0), 'Q851': (29.5, 3.5, 0), 'R853': (34.0, 2.0, 0), 'D852': (38.5, 2.0, 0),
             'R855': (25.0, 10.0, 0), 'R857': (25.0, 13.0, 0), 'Q852': (29.5, 11.5, 0), 'R856': (34.0, 10.0, 0), 'D853': (38.5, 10.0, 0),
             'R858': (25.0, 19.0, 0), 'Q853': (30.0, 19.0, 0), 'R859': (25.0, 23.0, 0), 'Q854': (30.0, 23.0, 0),
             'J851': (3.0, 28.5, 90), 'R851': (24.0, 28.5, 0)},
    'head': {'U506': (55.0, 30.0, 0), 'M502': (9.0, 13.0, 0), 'SW503': (30.0, 8.0, 0), 'C503': (25.0, 16.0, 90),
             'J502': (40.0, 6.0, 0), 'J503': (43.0, 6.0, 0), 'J504': (40.0, 10.0, 0), 'J505': (43.0, 10.0, 0),
             'H501': (34.0, 19.0, 0), 'H502': (52.0, 5.0, 0), 'H503': (56.0, 17.0, 0),
             'J501': (5.0, 28.0, 270), 'C504': (10.0, 32.0, 90), 'C505': (10.0, 36.0, 90),
             'C501': (16.0, 32.0, 90), 'C502': (16.0, 36.0, 90), 'R501': (16.0, 41.0, 90), 'D501': (16.0, 45.0, 90)},
}
BOARDS = {   # sheet name, file, title, perfboard args
    'aux': ('Aux MCU (rpi)', 'aux_board.kicad_pcb', 'Limn Aux PCB: perfboard', {}),
    'beam': ('Beam slide (XY)', 'beam_bed_board.kicad_pcb', 'Limn beam slide: the beam node',
             dict(cols=17, rows=13, margin=1.27, holes=False)),       # 43.2 x 33.0 mm, to fit the bed
    'head': ('', 'toolhead_board.kicad_pcb', 'Limn toolhead PCB: the toolchanger',        # its own project's root
             dict(cols=25, rows=21, margin=1.27, holes=False)),       # 61 x 50.8 mm: a first outline, to fit the head
    'cam': ('', 'camera_board.kicad_pcb', 'Limn toolhead camera: plotted carrier',         # its own project's root
            dict(cols=17, rows=15, margin=1.27, holes=False)),        # 43 x 38 mm: a first outline (the user's to draw)
    # the inkjet tool (2026-12-07): plotted boards, first outlines until the tool body's CAD sets them
    'ink': ('', 'inkjet_driver_board.kicad_pcb', 'Limn inkjet tool: driver board (plotted)',
            dict(cols=25, rows=17, margin=1.27, holes=False)),        # 63.5 x 43 mm
    'power': ('', 'inkjet_power_board.kicad_pcb', 'Limn inkjet tool: power board (plotted)',
              dict(cols=25, rows=17, margin=1.27, holes=False)),       # 63.5 x 43 mm
    'fire1': ('', 'inkjet_fire_v1_board.kicad_pcb', 'Limn inkjet tool: fire board v1 (plotted)',
              dict(cols=13, rows=9, margin=1.27, holes=False)),       # 33 x 23 mm
    'fire0': ('', 'inkjet_fire_v0_board.kicad_pcb', 'Limn inkjet tool: fire board v0, bench (plotted)',
              dict(cols=9, rows=7, margin=1.27, holes=False)),        # 23 x 18 mm
    # the inkjet v1, from the drawer (2026-12-08): the cartridge's top (48 x 31.8), placed + routed by tools/inkjet_v1/
    'v1drv': ('', 'inkjet_v1_driver_board.kicad_pcb', 'Limn inkjet v1: driver board, from the drawer (plotted)',
              dict(cols=19, rows=13, margin=1.27, holes=False)),
    'v1pwr': ('', 'inkjet_v1_power_board.kicad_pcb', 'Limn inkjet v1: power board, from the drawer (plotted)',
              dict(cols=19, rows=13, margin=1.27, holes=False)),
}
PLOTTED_BOARDS = ('cam', 'ink', 'power', 'fire1', 'fire0', 'v1drv', 'v1pwr')

# Boards made on limn (marker resist, notebooks/pcb-20261117): what the 0.5 pen draws. Traces < 0.7 came out dashed
# (0.5 only as a fan-out between fine pads), gaps 0.5 not yet proven by an etch. One copper side; B.Cu = wire links
# (a "jumper" layer): straight hops between two vias (2.0 ring, 0.8 drill), never a second routed side
PLOTTED = {
    'rules': {'min_clearance': 0.5, 'min_track_width': 0.5, 'min_via_diameter': 1.7, 'min_via_annular_width': 0.3,
              'min_through_hole_diameter': 0.6, 'min_hole_clearance': 0.5, 'min_hole_to_hole': 1.0,
              'min_copper_edge_clearance': 1.0, 'min_connection': 0.5},
    'track_widths': [0.0, 0.5, 0.8, 1.0, 1.2, 1.6],         # 0 = the netclass's; 0.5 fan-out only
    'via_dimensions': [{'diameter': 0.0, 'drill': 0.0}, {'diameter': 2.0, 'drill': 0.8}, {'diameter': 1.7, 'drill': 0.6}],
    'classes': [('Default', 0.8, 0.6), ('Power', 1.2, 0.6)],  # name, track, clearance; vias 2.0 / 0.8
    'patterns': [('Power', '+*'), ('Power', 'GND')],
    # pads keep their footprints' own gaps (the 3528 LED: 0.55) down to the pen's 0.5; tracks keep the netclass's 0.6
    'dru': '(version 1)\n(rule "pad to pad: the footprints\' own gaps"\n  (condition "A.Type == \'Pad\' && B.Type == \'Pad\'")\n'
           '  (constraint clearance (min 0.5mm)))\n',
}

# The inkjet v1 boards (2026-12-08): the user's S-size markers draw thinner lines, on 1 mm clad: tracks 0.6 (power 0.8),
# gaps 0.5 everywhere; a link may land on a part's pad (a pad tap: 1.2 ring, 0.5 drill)
PLOTTED_S = dict(PLOTTED, rules=dict(PLOTTED['rules'], min_via_diameter=1.2, min_through_hole_diameter=0.5),
                 via_dimensions=[{'diameter': 0.0, 'drill': 0.0}, {'diameter': 2.0, 'drill': 0.8}, {'diameter': 1.2, 'drill': 0.5}],
                 classes=[('Default', 0.6, 0.5), ('Power', 0.8, 0.5)],
                 severities={'silk_over_copper': 'ignore', 'silk_overlap': 'ignore'})     # etched: no silkscreen
S_MARKER_BOARDS = ('v1drv', 'v1pwr')


def plotted_settings(pro, pcb, rules=PLOTTED):
    '''A plotted board's rules into its project (KiCad fills in the rest on open) and B.Cu as the links layer.'''
    proj = json.loads(pro.read_text()) if pro.exists() else {'meta': {'filename': pro.name, 'version': 3}}
    ds = proj.setdefault('board', {}).setdefault('design_settings', {})
    ds.setdefault('rules', {}).update(rules['rules'])
    ds['track_widths'], ds['via_dimensions'] = rules['track_widths'], rules['via_dimensions']
    ds.setdefault('rule_severities', {}).update(rules.get('severities', {}))
    ns = proj.setdefault('net_settings', {'meta': {'version': 4}})
    ns['classes'] = [{'name': n, 'track_width': t, 'clearance': c, 'via_diameter': 2.0, 'via_drill': 0.8,
                      'priority': 2147483647 if n == 'Default' else 0} for n, t, c in rules['classes']]
    ns['netclass_patterns'] = [{'netclass': n, 'pattern': p} for n, p in rules['patterns']]
    pro.write_text(json.dumps(proj, indent=2) + '\n')
    pro.with_suffix('.kicad_dru').write_text(rules['dru'])
    text = pcb.read_text()
    links = re.sub(r'\((\d+) "B\.Cu" \w+( "[^"]*")?\)', r'(\1 "B.Cu" jumper "B.Links")', text, count=1)
    if links == text:
        sys.exit('B.Cu not found in the board\'s layers')
    pcb.write_text(links)


def netlist(project='limn'):
    # kicad-cli leaves "not on board" parts out of the netlist: export from a copy with them back on
    tmp = Path(tempfile.mkdtemp())
    for f in list(HERE.glob('*.kicad_sch')) + [HERE / f'{project}.kicad_pro', HERE / 'limn.kicad_sym', HERE / 'sym-lib-table']:
        (tmp / f.name).write_text(f.read_text().replace('(on_board no)', '(on_board yes)'))
    out = tmp / 'limn.net'
    subprocess.run(['kicad-cli', 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', str(out),
                    str(tmp / f'{project}.kicad_sch')], check=True, capture_output=True)
    nl = out.read_text()
    comps = {}
    for m in re.finditer(r'\(comp \(ref "([^"]+)"\)(.*?)\n\s*\(tstamps "([^"]+)"\)\)', nl, re.S):
        body = m.group(2)
        fp = re.search(r'\(footprint "([^"]*)"\)', body)
        sheet = re.search(r'\(sheetpath \(names "([^"]*)"\) \(tstamps "([^"]*)"\)\)', body)
        comps[m.group(1)] = dict(value=re.search(r'\(value "([^"]*)"\)', body).group(1), fp=fp.group(1) if fp else '',
                                 dnp='(property (name "dnp")' in body, no_bom='(property (name "exclude_from_bom")' in body,
                                 sheet=sheet.group(1), path=sheet.group(2) + m.group(3))
    pinnet = {}
    for block in nl.split('(net (code ')[1:]:
        name = re.match(r'"\d+"\) \(name "([^"]*)"\)', block).group(1)
        for ref, pin in re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', block):
            pinnet[(ref, pin)] = name
    return comps, pinnet


def lib_path(lib):
    return str(HERE / 'limn.pretty') if lib == 'limn' else f'/usr/share/kicad/footprints/{lib}.pretty'


def main():
    key = sys.argv[1]
    sheet, file, title, args = BOARDS[key]
    dst = HERE / file
    if dst.exists() and '--force' not in sys.argv:
        sys.exit(f'{file} exists (a layout?): not touched; --force to write over it')
    project = file.replace('.kicad_pcb', '') if (HERE / file.replace('.kicad_pcb', '.kicad_sch')).exists() else 'limn'
    comps, pinnet = netlist(project)
    sheet = f'/{sheet}/' if sheet else '/'
    parts = sorted((r for r, c in comps.items() if c['sheet'] == sheet and c['fp']),
                   key=lambda r: (not r.startswith('U'), r[0] != 'J', r))      # modules first, then connectors
    dst.write_text(perfboard.board(title=title, **args))
    board = pcbnew.LoadBoard(str(dst))
    nets = {}

    def net(name):
        if name not in nets:
            nets[name] = pcbnew.NETINFO_ITEM(board, name)
            board.Add(nets[name])
        return nets[name]

    cols, rows, margin = args.get('cols', 38), args.get('rows', 17), args.get('margin', 3.81)
    x0, y0 = 50.8, 50.8
    right = x0 + (cols - 1) * P
    x, y, shelf = x0, y0, 0.0          # rows of parts, left to right, on the 2.54 grid; past the edge: below the board
    layout, unit = LAYOUT.get(key, {}), (1.0 if not args.get('holes', True) else P)
    y = y0 + (rows - 1) * P + margin + 5 if layout else y0     # parts with no place: below the board
    for ref in parts:
        c = comps[ref]
        lib, name = c['fp'].split(':')
        fp = pcbnew.FootprintLoad(lib_path(lib), name)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))          # else the library nickname is empty: a parity mismatch
        fp.SetDNP(c['dnp'])                           # and the symbol's DNP / BOM, not the library's
        fp.SetExcludedFromBOM(c['no_bom'])
        fp.SetReference(ref)
        fp.SetValue(c['value'])
        fp.SetPath(pcbnew.KIID_PATH(c['path']))
        board.Add(fp)
        for pad in fp.Pads():
            n = pinnet.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(net(n))
        if ref in layout:
            col, row, angle = layout[ref]
            fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x0 + col * unit), pcbnew.FromMM(y0 + row * unit)))
            fp.SetOrientationDegrees(angle)
            continue
        fp.SetPosition(pcbnew.VECTOR2I(0, 0))
        box = fp.GetCourtyard(pcbnew.F_CrtYd).BBox() if fp.GetCourtyard(pcbnew.F_CrtYd).OutlineCount() else fp.GetBoundingBox(False)
        bx, by = pcbnew.ToMM(box.GetX()), pcbnew.ToMM(box.GetY())
        bw, bh = pcbnew.ToMM(box.GetWidth()), pcbnew.ToMM(box.GetHeight())
        if x > x0 and x + bw > right + P:
            x, y, shelf = x0, y + shelf + P, 0.0
        px = round((x - bx - x0) / P + 0.4999) * P + x0      # the part's origin on a grid point, its box right of x
        py = round((y - by - y0) / P + 0.4999) * P + y0
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(px), pcbnew.FromMM(py)))
        x = px + bx + bw + P
        shelf = max(shelf, py + by + bh - y)
    board.Save(str(dst))
    if key in PLOTTED_BOARDS:
        plotted_settings(dst.with_suffix('.kicad_pro'), dst, PLOTTED_S if key in S_MARKER_BOARDS else PLOTTED)
    off = [r for r, c in comps.items() if c['sheet'] == sheet and not c['fp'] and not r.startswith('#')]
    print(f'wrote {file}: {len(parts)} parts, {len(nets)} nets; no footprint (off the board): {" ".join(off) or "-"}')


if __name__ == '__main__':
    main()
