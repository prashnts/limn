# limn sim: does an HP 302 cartridge fit as a tool, lying sideways (its length along machine Y, the nozzle column
# too, so a swath is a machine X move)? The cartridge body (the user's HP302.FCStd) plus a block for the pogo
# board on its contact face, behind the tool plate like a pen body, shifted s mm towards machine -Y (the dead
# strip left of holder 41). Clearances against the stage: carried, docked in 41, docked at Y0, printing.
# freecad.cmd sim/ink_fit.py   (SIM_STAGE, SIM_CART override the paths)
import os

import FreeCAD as App
import Part

V = App.Vector
HERE = os.path.dirname(os.path.abspath(__file__))
STAGE = os.environ.get('SIM_STAGE', os.path.join(HERE, 'build', 'limn-stage.FCStd'))
CART = os.environ.get('SIM_CART', os.path.join(HERE, 'build', 'hp302', 'HP302.FCStd'))
XS, YS, ZS = 10.9, 21.95, 11.22                 # the STEP pose (fc_stage.py ANCHOR)
PLATE_X, PLATE_BACK_Y, TIP_Z = 73.65, -43.0, 17.0   # carried tool plate centre, its rack side, the pen tip (STEP)
DOCK = dict(dX=164.498, dZ=-3.823)
BED_TOP = 9.0                                   # the A5 frame's top, STEP z
NOZZLE_GAP = 1.0
BOARD = (6.0, 22.0, 32.0)                       # pogo board + carrier on the contact face: thick, wide, tall

cart_doc = App.openDocument(CART)
cart = cart_doc.getObject('Body').Shape.copy()
bb = cart.BoundBox
board = Part.makeBox(BOARD[0], BOARD[1], BOARD[2], V(bb.XMin - BOARD[0], -BOARD[1] / 2, bb.ZMin + 3))
tool0 = Part.makeCompound([cart, board])
App.closeDocument(cart_doc.Name)

doc = App.openDocument(STAGE)
sheet = doc.getObject('Machine')
for alias, value in dict(X=XS, Y=YS, Z=ZS, Key=0, Carried=0).items():
    sheet.set(alias, str(value))
doc.recompute()


def group_of(o):
    names = {p.Name for p in o.InListRecursive}
    for g in ('Tool41', 'Tool42', 'Tool43', 'Tool44', 'Tool45'):
        if g in names:
            return g
    if 'Head' in names or 'Carriage' in names:
        return 'head'
    if 'Gantry' in names:
        return 'gantry'
    return 'static'


bodies = []
for o in doc.Objects:
    if not o.isDerivedFrom('Part::Feature') or not o.Shape.Solids:
        continue
    if any(p.Label == 'Drag-Chain' for p in o.InListRecursive):
        continue
    s = o.Shape.copy()
    s.Placement = o.getGlobalPlacement()
    owner = next((p.Label for p in o.InList if p.TypeId == 'App::Part'), '')
    bodies.append((group_of(o), f'{owner}/{o.Label}', s, s.BoundBox))
print('bodies', len(bodies), {g: sum(b[0] == g for b in bodies) for g in sorted({b[0] for b in bodies})}, flush=True)


def carried(orient, s):
    t = tool0.copy()
    turn = 180 if orient == 'L' else 0          # L: contacts towards STEP +x (machine -Y, the left)
    t.rotate(V(0, 0, 0), V(0, 0, 1), turn)
    b = t.BoundBox
    cy = PLATE_BACK_Y + 1 - cart.BoundBox.YMin  # 1 mm of wall behind the plate
    t.translate(V(PLATE_X + s - (cart.BoundBox.Center.x if turn == 0 else -cart.BoundBox.Center.x),
                  cy, TIP_Z + NOZZLE_GAP - cart.BoundBox.ZMin))
    return t


def clearance(tool, groups, skip=()):
    '''min distance to the bodies of these groups (0: touching or inside), and which body'''
    tb = tool.BoundBox
    best, who = 99.0, '-'
    for g, label, s, b in bodies:
        if g not in groups or any(k in label for k in skip):
            continue
        gap = max(b.XMin - tb.XMax, tb.XMin - b.XMax, b.YMin - tb.YMax, tb.YMin - b.YMax,
                  b.ZMin - tb.ZMax, tb.ZMin - b.ZMax)
        if gap > best:
            continue
        d = tool.distToShape(s)[0]
        if d < best:
            best, who = d, label
    return best, who


def moved(tool, X, Y, dz):
    t = tool.copy()
    t.translate(V(-(Y - YS), X - XS, dz))
    return t


RACK = ('static', 'Tool42', 'Tool43', 'Tool44', 'Tool45')
X_DOCK, Z_DOCK = XS + DOCK['dX'], DOCK['dZ']
Z_PRINT = BED_TOP + NOZZLE_GAP - (TIP_Z + NOZZLE_GAP)
fmt = lambda r: f'{r[0]:5.1f} {r[1][-34:]:34s}'
for orient in 'LR':
    for s in range(-10, 51, 10):
        t = carried(orient, s)
        b = t.BoundBox
        rows = {'head': clearance(t, ('head',), skip=('Limn-ToolHead-Key-Basic',)),
                'gantry Y0': clearance(moved(t, XS, 0, 0), ('gantry',)),
                'dock41': clearance(moved(t, X_DOCK, 16, Z_DOCK), RACK),
                'dock41 no item': clearance(moved(t, X_DOCK, 16, Z_DOCK), RACK, skip=('Plot-Tool-Dock-Item001',)),
                'dock Y0': clearance(moved(t, X_DOCK, 0, Z_DOCK), RACK + ('Tool41',)),
                'dock Y0 no items': clearance(moved(t, X_DOCK, 0, Z_DOCK), RACK + ('Tool41',),
                                              skip=('Plot-Tool-Dock-Item001', 'NFC')),
                'approach41': min((clearance(moved(t, X, 16, Z_DOCK), RACK, skip=('Plot-Tool-Dock-Item001',))
                                   for X in range(110, 175, 8)), key=lambda r: r[0]),
                'print Y0': min((clearance(moved(t, X, 0, Z_PRINT), RACK + ('Tool41',))
                                 for X in (0, 50, 100, 140)), key=lambda r: r[0]),
                'print Y177': min((clearance(moved(t, X, 177, Z_PRINT), RACK + ('Tool41',))
                                   for X in (0, 50, 100, 140)), key=lambda r: r[0])}
        print(f'\n{orient} s={s:3d}  tool STEP x {b.XMin:.1f}..{b.XMax:.1f} y {b.YMin:.1f}..{b.YMax:.1f} '
              f'z {b.ZMin:.1f}..{b.ZMax:.1f}', flush=True)
        for k, r in rows.items():
            print(f'   {k:17s} {fmt(r)}', flush=True)
