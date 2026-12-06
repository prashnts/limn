# limn sim, pass 1: the stage. The Fusion STEP assembly rigged in FreeCAD so it moves like the machine: one
# spreadsheet (Machine) drives the gantry (X), the carriage on it (Y), the head on the carriage (Z), the key, and
# which holder's tool rides on the head. Pen tools are the th7 holders (body + clamp v5, registered onto the old
# tool body, register_tool.py); the cutter and the laser stay as they are.
# freecad.cmd sim/fc_stage.py   -> sim/build/limn-stage.FCStd   (SIM_STEP, SIM_TH7, SIM_OUT override the paths)
# With the GUI (QT_QPA_PLATFORM=offscreen freecad sim/fc_stage.py): the STEP's colours and the view state are kept
# (a console-built file has no GuiDocument.xml: 2026-12-06 the user saw no bodies in it); quits once saved.
import os

import numpy as np

import FreeCAD as App
import Import

V = App.Vector
HERE = os.path.dirname(os.path.abspath(__file__))
STEP = os.environ.get('SIM_STEP', '/home/noop/limn-shot/Limn-Export-42-2.4.step')    # absolute: the snap's ~ is its own
TH7 = os.environ.get('SIM_TH7', os.path.join(HERE, 'build', 'th7', 'limn-holder-clamp-v5.step'))
OUT = os.environ.get('SIM_OUT', os.path.join(HERE, 'build', 'limn-stage.FCStd'))

# STEP frame: +Y = machine +X (into the rack), -X = machine +Y (holders 41 at STEP x +79.6 .. 45 at -80.4), Z = Z.
# The STEP's own pose in machine mm, anchored on holder 41 (its plates mate at X175.4: the pogo wall at 174.2 + 1.2,
# 2026-12-06 log; its pick Z 7.4) and 45's calibrated Y 176.0.
ANCHOR = dict(Xs=10.9, Ys=21.95, Zs=11.22, sigma=-1)
DOCKED = dict(dX=164.498, dZ=-3.823)            # the head's move from its STEP pose to a slot's docked pose
SLOT_X = {41: 79.6, 42: 39.6, 43: -0.4, 44: -40.4, 45: -80.4}     # slot centres (tool plates), STEP x
ACTIVE_X = 73.65                                # the STEP's carried tool plate centre, STEP x
# th7 (clamp STEP frame) -> the STEP's carried tool pose: a quarter turn (its +x, front, into the rack) and the fit
# (register_tool.py on the active Stabilo body: x/y from the envelope ICP; z from the bottoms, both bodies 35 tall)
TH7_TURN, TH7_MOVE = 90.0, None                 # TH7_MOVE computed below from the fit
PENS = {41: 'cyan', 42: 'magenta', 43: 'black'}
SPECIAL = {44: 'Limn-Laser-Pointer-Tool v3', 45: 'Plot-Cutter-Tool v11'}
OLD_PEN_TOOLS = ('[F] Limn-plot-tool-object-staedtler v4', '[F] Limn-plot-tool-object-stabio v2', 'PEN Stabilo v1')

def insert(path, name):
    if App.GuiUp:
        import ImportGui
        ImportGui.insert(path, name)
    else:
        Import.insert(path, name)


doc = App.newDocument('limn_stage')
insert(STEP, doc.Name)
part = lambda label: next(o for o in doc.Objects if o.Label == label and o.TypeId == 'App::Part')
feat = lambda label: next(o for o in doc.Objects if o.Label == label and o.isDerivedFrom('Part::Feature'))


def global_of(o):
    return o.getGlobalPlacement()


def move_into(group, obj):
    '''obj into group (at the root's frame while the group rests at identity), keeping where it is'''
    g = global_of(obj)
    group.addObject(obj)
    obj.Placement = g


def drop(obj):
    for c in list(getattr(obj, 'Group', [])):
        drop(c)
    doc.removeObject(obj.Name)


# -- the spreadsheet ------------------------------------------------------------------------------------------
sheet = doc.addObject('Spreadsheet::Sheet', 'Machine')
# built at the STEP pose (every stage at identity while globals are read), set to START at the end
START = dict(X=125.0, Y=16.0, Z=8.45, Key=0.0, Carried=41)
rows = [('X', ANCHOR['Xs'], 'machine X, mm (gantry: into the rack is +X)'),
        ('Y', ANCHOR['Ys'], 'machine Y, mm (head along the gantry; holder 41 at 16)'),
        ('Z', ANCHOR['Zs'], 'machine Z, mm (up)'),
        ('Key', 0.0, 'key turn from the STEP pose, deg (K: Kelvin to FreeCAD)'),
        ('Carried', 0, 'the holder whose tool is on the head (0: none)'),
        ('Kr', 5.0, 'K rack mm per rad of key turn (to measure)'),
        ('Xs', ANCHOR['Xs'], 'the STEP pose in machine X'), ('Ys', ANCHOR['Ys'], 'the STEP pose in machine Y'),
        ('Zs', ANCHOR['Zs'], 'the STEP pose in machine Z'), ('sigma', ANCHOR['sigma'], 'STEP x per machine Y')]
for h in SLOT_X:
    rows += [(f'X_{h}', ANCHOR['Xs'] + DOCKED['dX'], f'holder {h}: machine X where its tool is docked (plates mate)'),
             (f'Y_{h}', ANCHOR['Ys'] + ANCHOR['sigma'] * (SLOT_X[h] - ACTIVE_X), f'holder {h}: machine Y'),
             (f'Z_{h}', ANCHOR['Zs'] + DOCKED['dZ'], f'holder {h}: machine Z')]
for i, (alias, value, note) in enumerate(rows, start=1):
    sheet.set(f'A{i}', alias)
    sheet.set(f'B{i}', str(value))
    sheet.setAlias(f'B{i}', alias)
    sheet.set(f'C{i}', note)
doc.recompute()

# -- the stages -------------------------------------------------------------------------------------------------
gantry = doc.addObject('App::Part', 'Gantry')
gantry.Label = 'Stage X: gantry'
carriage = doc.addObject('App::Part', 'Carriage')
carriage.Label = 'Stage Y: carriage'
head = doc.addObject('App::Part', 'Head')
head.Label = 'Stage Z: head'
gantry.addObject(carriage)
carriage.addObject(head)
for label in ('Limn-Axis-Right-Pulleys', 'Limn-Axis-Left-Pulleys'):
    move_into(gantry, part(label))
for o in [o for o in doc.Objects if o.Label.startswith('SteelRod-6x270')] + \
         [o for o in doc.Objects if o.TypeId == 'App::Part' and o.Label.startswith('limn ai key-post')]:
    move_into(gantry, o)
move_into(carriage, part('Limn-Y-Axis'))
move_into(head, part('Limn-Z-Axis-Rider'))
move_into(head, part('limn-head-camera-v1 -- mod'))
gantry.setExpression('Placement.Base.y', 'Machine.X - Machine.Xs')
carriage.setExpression('Placement.Base.x', 'Machine.sigma * (Machine.Y - Machine.Ys)')
head.setExpression('Placement.Base.z', 'Machine.Z - Machine.Zs')
chain = part('Drag-Chain')
chain.Visibility = False                        # flexible: not rigged

# the key: plot-lock turns about its pin's axis (STEP Y, through the K gear's centre); the K rack slides along x
lock = part('plot-lock')
gear_bb = feat('K-Gear').Shape.copy()
gear_bb.Placement = global_of(feat('K-Gear'))
c = gear_bb.BoundBox.Center
key = doc.addObject('App::Part', 'Key')
key.Label = 'Key (K)'
head.addObject(key)
g = global_of(lock)
key.Placement = App.Placement(V(c.x, 0, c.z), App.Rotation(V(0, 1, 0), 0))
key.addObject(lock)
lock.Placement = App.Placement(V(-c.x, 0, -c.z), App.Rotation()).multiply(g)
key.setExpression('Placement.Rotation.Angle', 'Machine.Key')
rack = feat('plot-linear-gear')
move_into(head, rack)
x0 = rack.Placement.Base.x
rack.setExpression('Placement.Base.x', f'{x0:.4f} + Machine.Key * pi / 180 * Machine.Kr')

# -- the tools ---------------------------------------------------------------------------------------------------
active = part('ActiveTool')
plate = part('Limn-ToolHead-Key-Basic v9 (2)')
old_body = next(o for o in doc.Objects if o.Label == 'SOLID014')         # the active Stabilo body
ob = old_body.Shape.copy(); ob.Placement = global_of(old_body); ob = ob.BoundBox
for label in OLD_PEN_TOOLS:
    for o in [o for o in doc.Objects if o.Label == label and o.TypeId == 'App::Part']:
        if label.startswith('[F] Limn-plot-tool-object-staedtler'):
            drop(o)                             # docked old pen tool: out (its plate too: each th7 brings one)
        elif o.Label != 'ActiveTool':
            drop(o)

# th7 parts, from the clamp STEP into the carried pose
before = set(doc.Objects)
insert(TH7, doc.Name)
th7 = [o for o in doc.Objects if o not in before and o.isDerivedFrom('Part::Feature') and o.Shape.Solids]
th7_root = [o for o in doc.Objects if o not in before and o.TypeId == 'App::Part']
body = next(o for o in th7 if o.Label == 'limn holder body')
bs = body.Shape.copy(); bs.Placement = global_of(body); bb = bs.BoundBox
turn = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), TH7_TURN))
tb = bs.copy(); tb.Placement = turn.multiply(bs.Placement); tbb = tb.BoundBox
# x/y: centre on the old body's (the envelope fit agrees to 0.14 mm); z: bottom on its bottom (both 35 tall)
move = V(ob.Center.x - tbb.Center.x, ob.Center.y - tbb.Center.y, ob.ZMin - tbb.ZMin)
carried_pose = App.Placement(move, App.Rotation()).multiply(turn)


def new_tool(h):
    t = doc.addObject('App::Part', f'Tool{h}')
    t.Label = f'Tool {h}: th7 {PENS[h]}'
    for o in th7:
        s = o.Shape.copy()
        s.Placement = carried_pose.multiply(global_of(o))
        f = doc.addObject('Part::Feature', f'T{h}_{o.Name}')
        f.Label = f'{o.Label} ({PENS[h]})'
        f.Shape = s
        t.addObject(f)
    p = doc.copyObject(plate, True)
    if isinstance(p, (list, tuple)):
        p = p[0]
    g = global_of(plate)
    t.addObject(p)
    p.Placement = g
    return t


tools = {h: new_tool(h) for h in PENS}
for o in th7_root:
    drop(o)
drop(active)                                    # the old carried tool (its plate copied into each th7)
for h, t in tools.items():
    d = (f'Machine.sigma * (Machine.Y_{h} - Machine.Ys)', f'Machine.X_{h} - Machine.Xs', f'Machine.Z_{h} - Machine.Zs')
    on = ('Machine.sigma * (Machine.Y - Machine.Ys)', 'Machine.X - Machine.Xs', 'Machine.Z - Machine.Zs')
    for axis, a, b in zip('xyz', on, d):
        t.setExpression(f'Placement.Base.{axis}', f'Machine.Carried == {h} ? {a} : {b}')
for h, label in SPECIAL.items():               # in their slots in the STEP; on the head when carried
    o = part(label)
    g = global_of(o)
    holder = doc.addObject('App::Part', f'Tool{h}')
    holder.Label = f'Tool {h}: {label}'
    holder.addObject(o)
    o.Placement = g
    d = (f'(Machine.Y_{h} - Machine.Ys) * Machine.sigma', f'Machine.X_{h} - Machine.Xs', f'Machine.Z_{h} - Machine.Zs')
    on = ('Machine.sigma * (Machine.Y - Machine.Ys)', 'Machine.X - Machine.Xs', 'Machine.Z - Machine.Zs')
    for axis, a, b in zip('xyz', on, d):
        holder.setExpression(f'Placement.Base.{axis}', f'Machine.Carried == {h} ? ({a}) - ({b}) : 0')

doc.recompute()
for alias, value in START.items():
    sheet.set(alias, str(value))
doc.recompute()
part_tmp = OUT.replace('.FCStd', '.part.FCStd')
doc.saveAs(part_tmp)
os.replace(part_tmp, OUT)
print('saved', OUT, len(doc.Objects), 'objects; th7 move', [round(v, 3) for v in move], flush=True)
if App.GuiUp:
    import FreeCADGui
    from PySide import QtCore
    QtCore.QTimer.singleShot(0, FreeCADGui.getMainWindow().close)
