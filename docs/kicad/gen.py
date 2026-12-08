# Limn - generates the machine's KiCad project: docs/kicad/limn.kicad_pro and its sheets
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
#   python3 docs/kicad/gen.py [--force] [--check]
#   --check: ERC, the netlist audit (audit.py) and one SVG per sheet in svg/
#
# The root sheet is the overview, one sheet per role or board: power, host, tool dock, Melzi, toolhead,
# calibration bed, plot bed board (with the USB hub), beam bed, toolhead camera, vacuum. Sheets meet through global labels (USB_*, I2C1_*,
# MOT_*, ENDSTOP_*, PROBE_*, BED_*, ...) and the named power rails (+12V, +5V_AUX, +5V_TOOL, ...).
# Gathered from the code and the docs (see kicad_gen/boards.py). Once the files are edited in
# KiCad, don't regenerate over them: --force overwrites.
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from kicad_gen.core import Sheet, Q, dump, font, num, u, stable  # noqa: E402
from kicad_gen import sheets_a, sheets_b, sheets_c, sheets_d, sheets_e, sheets_f     # noqa: E402

PROJECT = 'limn'
ROOT_UUID = stable('root', 'limn.kicad_sch')

SHEETS = [  # file, name, builder, title, root position (x, y), size (w, h)
    ('power.kicad_sch', 'Power', sheets_a.power_sheet, 'Limn: power', (25.4, 50.8), (50.8, 25.4)),
    ('host.kicad_sch', 'Host (Pi 4)', sheets_a.host_sheet, 'Limn: host, Raspberry Pi 4', (114.3, 50.8), (50.8, 25.4)),
    ('melzi.kicad_sch', 'Melzi (motion)', sheets_a.melzi_sheet, 'Limn: Melzi, motion', (114.3, 109.22), (50.8, 25.4)),
    ('toolhead.kicad_sch', 'Toolhead', sheets_b.toolhead_sheet, 'Limn: toolhead PCB, the FFC and the drag chain', (114.3, 152.4), (50.8, 25.4)),
    ('tool_dock.kicad_sch', 'Tool dock', sheets_a.tool_dock_sheet, 'Limn: tool dock, holders and tags', (190.5, 50.8), (50.8, 25.4)),
    ('cal_bed.kicad_sch', 'Calibration bed', sheets_b.cal_bed_sheet, 'Limn: calibration bed', (266.7, 109.22), (50.8, 25.4)),
    ('plot_bed_board.kicad_sch', 'Plot bed board', sheets_b.plot_bed_board_sheet, 'Limn: the plot bed board (head cell, tool ID, bed dock)', (190.5, 152.4), (50.8, 25.4)),
    ('beam_slide.kicad_sch', 'Beam slide (XY)', sheets_b.beam_slide_sheet, 'Limn: the beam slide, XY by two IR break-beams', (266.7, 165.1), (50.8, 25.4)),
    ('toolhead_camera.kicad_sch', 'Toolhead camera', sheets_c.toolhead_camera_sheet, 'Limn: toolhead camera, OVM6946 tips on one MCU', (190.5, 109.22), (50.8, 25.4)),
    ('vacuum.kicad_sch', 'Vacuum', sheets_d.vacuum_sheet, 'Limn: the vacuum bed\'s fans', (266.7, 50.8), (50.8, 25.4)),
    ('inkjet_driver.kicad_sch', 'Inkjet driver', sheets_e.inkjet_driver_sheet, 'Limn: the inkjet tool\'s driver board (bottom of the stack)', (342.9, 50.8), (50.8, 25.4)),
    ('inkjet_power.kicad_sch', 'Inkjet power', sheets_e.inkjet_power_sheet, 'Limn: the inkjet tool\'s power board (over the RP2350)', (342.9, 88.9), (50.8, 25.4)),
    ('inkjet_fire_v1.kicad_sch', 'Inkjet fire v1', sheets_e.inkjet_fire_v1_sheet, 'Limn: the inkjet tool\'s fire board v1 (switched)', (342.9, 127.0), (50.8, 25.4)),
    ('inkjet_fire_v0.kicad_sch', 'Inkjet fire v0', sheets_e.inkjet_fire_v0_sheet, 'Limn: the inkjet fire board v0 (RC, bench)', (342.9, 165.1), (50.8, 25.4)),
]


# Boards with a project of their own, so the board and its schematic link (F8, cross-probing): the same sheet,
# drawn again as that project's root. Edit the generator, not one copy: the two are written together
STANDALONE = [  # file, project, builder, title
    ('toolhead_board.kicad_sch', 'toolhead_board', sheets_b.toolhead_sheet, 'Limn: the toolhead PCB (its own project)'),
    ('camera_board.kicad_sch', 'camera_board', sheets_c.toolhead_camera_sheet, 'Limn: the toolhead camera board (its own project)'),
    ('inkjet_driver_board.kicad_sch', 'inkjet_driver_board', sheets_e.inkjet_driver_sheet, 'Limn: the inkjet driver board (its own project)'),
    ('inkjet_power_board.kicad_sch', 'inkjet_power_board', sheets_e.inkjet_power_sheet, 'Limn: the inkjet power board (its own project)'),
    ('inkjet_fire_v1_board.kicad_sch', 'inkjet_fire_v1_board', sheets_e.inkjet_fire_v1_sheet, 'Limn: the inkjet fire board v1 (its own project)'),
    ('inkjet_fire_v0_board.kicad_sch', 'inkjet_fire_v0_board', sheets_e.inkjet_fire_v0_sheet, 'Limn: the inkjet fire board v0 (its own project)'),
    ('inkjet_v1_driver_board.kicad_sch', 'inkjet_v1_driver_board', sheets_f.inkjet_v1_driver_sheet, 'Limn: the inkjet v1 driver board, from the drawer (its own project)'),
    ('inkjet_v1_power_board.kicad_sch', 'inkjet_v1_power_board', sheets_f.inkjet_v1_power_sheet, 'Limn: the inkjet v1 power board, from the drawer (its own project)'),
]

DESCRIPTIONS = [
    'Nexode 100W: C1 12 V (motion,\nswitched), C2 the Pi, C3 =\n+5V_AUX, A never. No bucks.\nRails: +12V, +5V_AUX, +5V_LOAD.',
    'Pi 4: the overhead camera, the\nhub on LIT (data), the Unicorn\nHAT HD, I2C1 to the MPU9250.',
    'Melzi v2.0: motors A, B, Z, K,\nthe endstops, the EXT header,\nthe probe pin (PROBE_A4).',
    'The toolchanger PCB (coupling,\nK lock, cell pads, FFC), the\naxis, the drag chain.',
    'MCP23017 + 5 holder switches,\nthe PN532 (LIT\'s Qwiic), the\nindockator strip (LIT DO).',
    'The detachable bed: ID resistor,\nthe FSR node and its 4 x 8\nsheet, on the pogo.',
    'limn.kicad_pcb: the head cell,\nADS1220, touch, tool ID, bed\ndock, C3, +5V_LOAD, USB hub.',
    'RP2040-Tiny on LIT\'s link\n(GP8/9), two IR LEDs + PT1206BS\nin an L, a servo slide.',
    'Camera MCU (abstract), 1-4\nOVM6946 tips, LEDs; stills\nover USB_ENDO to the Pi.',
    'Two 5015 fans, 12 V, a Pololu\nlatch over PC817s, a seesaw +\nBMP180 on LIT\'s Qwiic.',
    'HP 302 tool, bottom: link\npads, 5 x TC4427, 9 V, the\nRP2350\'s down pins, spine.',
    'Over the RP2350: coupling,\n16 V boost, sense, ID link,\nthe up pins, spine.',
    'F3/F5 switched: AO3407A +\nAO3400 (AC gate, ~10 us\nlimit), bank, shunt.',
    'Bench: F3/F5 on RC caps\n(no switch), the first fire.',
]


def sheet_block(uid, name, file, at, size, page):
    x, y = at
    w, h = size
    return ['sheet', ['at', num(x), num(y)], ['size', num(w), num(h)], ['exclude_from_sim', 'no'], ['in_bom', 'yes'],
            ['on_board', 'yes'], ['dnp', 'no'], ['fields_autoplaced', 'yes'],
            ['stroke', ['width', '0.1524'], ['type', 'solid']], ['fill', ['color', '0', '0', '0', '0.0000']],
            ['uuid', Q(uid)],
            ['property', Q('Sheetname'), Q(name), ['at', num(x), num(y - 0.7116), '0'], font(justify='left bottom')],
            ['property', Q('Sheetfile'), Q(file), ['at', num(x), num(y + h + 0.5846), '0'], font(justify='left top')],
            ['instances', ['project', Q(PROJECT), ['path', Q(f'/{ROOT_UUID}'), ['page', Q(str(page))]]]]]


def main():
    out = {}
    blocks, libs = [], {}
    for page, (file, name, build, title, at, size) in enumerate(SHEETS, 2):
        block_uuid = stable('block', file)
        s = Sheet(name, file, PROJECT, f'/{ROOT_UUID}/{block_uuid}', title)
        build(s)
        out[file] = dump(s.sexpr()) + '\n'
        blocks.append(sheet_block(block_uuid, name, file, at, size, page))
        for lib_id, sym in s.lib.items():
            if lib_id.startswith('limn:'):
                libs[lib_id] = sym

    root = Sheet('Root', 'limn.kicad_sch', PROJECT, f'/{ROOT_UUID}', 'Limn: the machine')
    root.uuid = ROOT_UUID
    root.title_text('LIMN: the electronics, one sheet per role', 15.24, 15.24)
    root.text('Open a block for its sheet. Sheets meet through global labels and named power rails.\n'
              'Solid boxes: one board or assembly. Dashed: planned, or going (its parts DNP). Wires turn at 45 degrees.\n'
              'Gathered from the code and docs (2026-10-16): notebooks/pinout.md, micropython/nodes, klipper/*.cfg,\n'
              'projects/limn/content/electronics.md, docs/block-diagrams.md, docs/load-cell.md. Missing details: marked "to fill in".',
              15.24, 22.86)
    root.enclose(17.78, 40.64, 83.82, 85.09, 'Supply')
    root.enclose(17.78, 99.06, 83.82, 143.51, 'At the back')
    root.enclose(104.14, 40.64, 172.72, 85.09, 'Host')
    root.enclose(104.14, 99.06, 248.92, 187.96, 'Motion and the toolhead')
    root.enclose(180.34, 40.64, 248.92, 85.09, 'Docks')
    root.enclose(256.54, 40.64, 330.2, 85.09, 'Vacuum')
    root.enclose(256.54, 99.06, 330.2, 200.66, 'Beds')
    root.enclose(335.28, 40.64, 401.32, 200.66, 'Inkjet tool')
    for (file, name, build, title, at, size), desc in zip(SHEETS, DESCRIPTIONS):
        root.text(desc, at[0] + 2.54, at[1] + 2.54)
    root.items.extend(blocks)
    for lib_id, sym in libs.items():          # the root needs no symbols; the library gets them
        pass
    rs = root.sexpr()
    rs.insert(-1, ['sheet_instances', ['path', Q('/'), ['page', Q('1')]]])
    out['limn.kicad_sch'] = dump(rs) + '\n'

    for file, project, build, title in STANDALONE:          # a board's own project: its sheet as the root
        uid = stable('sheet', file)
        s = Sheet('Root', file, project, f'/{uid}', title)
        build(s, standalone=True)
        for lib_id, sym in s.lib.items():                   # its own blocks into the library too (the machine's win)
            if lib_id.startswith('limn:'):
                libs.setdefault(lib_id, sym)
        rs = s.sexpr()
        rs.insert(-1, ['sheet_instances', ['path', Q('/'), ['page', Q('1')]]])
        out[file] = dump(rs) + '\n'
        pro = HERE / f'{project}.kicad_pro'
        proj = json.loads(pro.read_text()) if pro.exists() else {'meta': {'filename': f'{project}.kicad_pro', 'version': 3},
                                                                  'boards': [], 'text_variables': {}}
        proj['sheets'] = [[uid, 'Root']]
        out[pro.name] = json.dumps(proj, indent=2) + '\n'

    if (HERE / 'limn.kicad_sch').exists() and '--force' not in sys.argv:
        sys.exit(f'{HERE}/limn.kicad_sch exists (maybe edited in KiCad): --force to overwrite')
    for file, text in out.items():
        (HERE / file).write_text(text)
    lib = ['kicad_symbol_lib', ['version', '20241209'], ['generator', Q('kicad_symbol_editor')], ['generator_version', Q('9.0')]]
    for lib_id, sym in sorted(libs.items()):
        s2 = list(sym)
        s2[1] = Q(lib_id.split(':')[1])
        lib.append(s2)
    (HERE / 'limn.kicad_sym').write_text(dump(lib) + '\n')
    from kicad_gen import footprints
    pretty = HERE / 'limn.pretty'
    pretty.mkdir(exist_ok=True)
    for name, make in footprints.ALL.items():
        (pretty / f'{name}.kicad_mod').write_text(make())
    (HERE / 'fp-lib-table').write_text('(fp_lib_table\n  (version 7)\n  (lib (name "limn")(type "KiCad")'
                                       '(uri "${KIPRJMOD}/limn.pretty")(options "")(descr "Limn modules, perfboard"))\n)\n')
    if not (HERE / 'limn.kicad_pcb').exists():
        from kicad_gen import perfboard
        (HERE / 'limn.kicad_pcb').write_text(perfboard.board())
    (HERE / 'sym-lib-table').write_text('(sym_lib_table\n  (version 7)\n  (lib (name "limn")(type "KiCad")'
                                        '(uri "${KIPRJMOD}/limn.kicad_sym")(options "")(descr "Limn boards and modules"))\n)\n')
    sheets = [[ROOT_UUID, "Root"]] + [[str(b[10][1]), str(b[11][2])] for b in blocks]
    pro = HERE / 'limn.kicad_pro'             # KiCad keeps the board's settings in it: only the sheets are ours
    proj = json.loads(pro.read_text()) if pro.exists() else {'meta': {'filename': 'limn.kicad_pro', 'version': 3},
                                                              'boards': [], 'text_variables': {}}
    proj['sheets'] = sheets
    pro.write_text(json.dumps(proj, indent=2) + '\n')
    print('wrote', ', '.join(out))
    if '--check' in sys.argv:
        check()


def check():
    '''ERC, the netlist audit (shorts ERC can't see) and the SVGs in svg/, one per sheet.'''
    import re
    import shutil
    import subprocess
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    subprocess.run(['kicad-cli', 'sch', 'erc', '--severity-all', '-o', str(tmp / 'erc.rpt'), str(HERE / 'limn.kicad_sch')],
                   check=True, capture_output=True)
    print(re.search(r'ERC messages.*', (tmp / 'erc.rpt').read_text()).group(0))
    subprocess.run(['kicad-cli', 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', str(tmp / 'limn.net'),
                    str(HERE / 'limn.kicad_sch')], check=True, capture_output=True)
    subprocess.run([sys.executable, str(HERE / 'audit.py'), str(tmp / 'limn.net')])
    svg = HERE / 'svg'
    shutil.rmtree(svg, ignore_errors=True)
    subprocess.run(['kicad-cli', 'sch', 'export', 'svg', '-n', '-o', str(tmp / 'svg'), str(HERE / 'limn.kicad_sch')],
                   check=True, capture_output=True)
    svg.mkdir()
    names = {name: Path(file).stem for file, name, *_ in SHEETS}
    for f in (tmp / 'svg').glob('*.svg'):
        sheet = f.stem[len('limn-'):] if f.stem.startswith('limn-') else ''
        shutil.copy(f, svg / ((names.get(sheet) or 'root') + '.svg'))
    print('svg:', ', '.join(sorted(p.name for p in svg.glob('*.svg'))))


if __name__ == '__main__':
    main()
