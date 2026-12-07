# limn rig: the Fusion STEP as a FreeCAD assembly that moves. The bodies are sorted into rigid groups (frame,
# gantry, carriage, head, lead screw, key, K rack, pogo pins, switch levers, NFC slide, drag chain links, tools)
# and joined with Assembly workbench joints: drag a part with the mouse, or play the Tour simulation.
#   sim/vgui.sh sim/fc_rig_base.py    once per STEP export -> build/rig/base.FCStd (+ base.json for looking around)
#   sim/vgui.sh sim/fc_rig.py         -> build/rig/limn-rig.FCStd (RIG_OUT overrides)
# Both need FreeCAD's real GUI (vgui.sh: a private invisible desktop): a file saved by freecad.cmd has no view data
# (colours, joint icons), and the simulation classes only load with the GUI.
# Joint axes come from the geometry (rods, pins, bores), so a new export of the same design rigs the same way as
# long as the labels below still exist. STEP frame: +Y = machine +X, -X = machine +Y, Z = Z.
# What FreeCAD 1.1.4's solver made necessary (found with synthetic mouse drags, 2026-12-07):
# - pogo pins, switch levers, the key and its rack ship locked (JointType Fixed, see lock()): free, they lag or
#   wander when the head is dragged, and several limits active at once stall the drag;
# - the lead screw's thread ships suppressed and the screw locked: with it a Z drag jams;
# - joint limits act in mouse drags only, not in simulations.
import math
import os
import sys
import traceback

import FreeCAD as App

V = App.Vector
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('RIG_BASE', os.path.join(HERE, 'build', 'rig', 'base.FCStd'))
OUT = os.environ.get('RIG_OUT', os.path.join(HERE, 'build', 'rig', 'limn-rig.FCStd'))

POSE = dict(X=10.9, Y=21.95, Z=11.22)       # the STEP's pose in machine mm (fc_stage.py's anchor on holder 41)
TRAVEL = dict(X=(0, 180), Y=(0, 177), Z=(-3, 12))     # klipper/printer.cfg (Z max 10; 12 keeps the STEP pose inside)
SCREW_PITCH = 0.5                           # M3 lead screw, mm per turn
K_TEETH, K_TIP_R = 16, 5.4                  # the key's gear: module = tip / (teeth / 2 + 1) = 0.6, pitch radius 4.8
K_TRAVEL = (0.0, 6.0)                       # K rack: its rider between the ends of the 12.5 mm rails, from the STEP pose
POGO_TRAVEL = (-1.0, 0.0)                   # pogo tips, pressed in (the Fusion joints' limits)
LEVER_TRAVEL = (-40.0, 0.0)                 # switch levers, deg (the Fusion joints' limits)
NFC_TRAVEL = (0.0, 25.0)                    # NFC reader slide
CHAIN_BEND = 60.0                           # drag chain: each link against the next, deg either way from the STEP pose
CHAIN_PITCH = 35.0
TOUR_S, TOUR_STEP = 20.0, 0.05              # the Tour simulation: length and frame step, s
TOUR = (('X', 150.0, 1), ('Y', 170.0, 2), ('Z', 5.0, 1))    # axis, far point (machine mm), round trips. X stops short
                                            # of the dock; Z slow enough for the screw if it is freed (< 90 deg a frame)

CARRIAGE_MOD = ('Head top v3 - Tray', 'Camera mount v4', 'Camera mount v4 - board clamps',
                'Camera mount v4 - wire clamp', 'Ref - MPU 10DOF (31.11 x 16.84)', 'Ref - FFC path at v105 Z',
                'Ref - Camera main board (RP2350-Zero)')
HEAD_MOD = ('FFC holder v2 (back cover + slider)', 'FFC holder v2 - lid')
SCREW_PARTS = ('Limn-M3-Bolt-Leadscrew-Adapter', 'M3 Carbon Steel Square Nut - AB015 v4', 'Limn-Z-Axis-Coupler',
               'Carbon Steel full threaded rod M3x30 -AA227 v2', 'Shaft', 'M3-Bearing MR63zz-EA006 v001')
NFC_FIXED = ('Limn-NFC-Rail', 'dowel - 2x50 v1', 'dowel - 2x50 v001')
DOCKED = {'Tool 45: cutter': 'Plot-Cutter-Tool v11', 'Tool 44: laser': 'Limn-Laser-Pointer-Tool v3',
          'Tool 42: Staedtler': '[F] Limn-plot-tool-object-staedtler v4'}


def build():
    sys.path.insert(0, os.path.join(App.getHomePath(), 'Mod', 'Assembly'))
    import JointObject

    doc = App.openDocument(BASE)
    labels = {}
    for o in doc.Objects:
        labels.setdefault(o.Label, []).append(o)

    def part(label):
        return next(o for o in labels[label] if o.TypeId == 'App::Part')

    def feat(label):
        return next(o for o in labels[label] if o.isDerivedFrom('Part::Feature'))

    def feats(prefix):
        return sorted((o for o in doc.Objects if o.isDerivedFrom('Part::Feature') and o.Label.startswith(prefix)),
                      key=lambda o: o.Name)

    def shape(o):
        s = o.Shape.copy()
        s.Placement = o.getGlobalPlacement()
        return s

    def axis(o, radius, hint, full=False):
        '''(a point on the axis, its direction turned towards hint) of o's largest cylinder of that radius'''
        best = None
        for f in shape(o).Faces:
            s = f.Surface
            if s.TypeId != 'Part::GeomCylinder' or abs(s.Radius - radius) > 0.01:
                continue
            u0, u1, v0, v1 = f.ParameterRange
            if full and abs(u1 - u0) < 6.2:
                continue
            if best is None or f.Area > best[0]:
                best = (f.Area, s.Center + s.Axis * ((v0 + v1) / 2), V(s.Axis))
        if best is None:
            raise ValueError(f'{o.Label}: no cylinder of radius {radius}')
        _, at, d = best
        return at, (d if d.dot(V(*hint)) > 0 else -d)

    def jcs(at, direction):
        return App.Placement(V(at), App.Rotation(V(0, 0, 1), V(direction)))

    # -- the assembly and its groups (all at identity while the bodies are sorted into them) ----------------------
    asm = doc.addObject('Assembly::AssemblyObject', 'Assembly')
    asm.Type = 'Assembly'
    asm.Label = 'Limn (rigged)'
    joints = asm.newObject('Assembly::JointGroup', 'Joints')
    groups = {}

    def group(name, label, *objs):
        g = asm.newObject('App::Part', name)
        g.Label = label
        groups[name] = g
        for o in objs:
            move(g, o)
        return g

    def move(g, o):
        at = o.getGlobalPlacement()
        g.addObject(o)
        o.Placement = at

    def owner(o):
        '''the group a body ended up in'''
        while True:
            p = next((p for p in o.InList if p.TypeId == 'App::Part'), None)
            if p is None:
                raise ValueError(f'{o.Label}: outside the groups')
            if p in groups.values():
                return p
            o = p

    def ref(o):
        g, names = owner(o), [o.Name]
        p = o
        while True:
            p = next(p for p in p.InList if p.TypeId == 'App::Part')
            if p == g:
                break
            names.insert(0, p.Name)
        path = '.'.join(names)
        return [g, [path + '.Face1', path + '.Vertex1']]

    made = []

    def joint(label, kind, a, b, at_a, at_b=None, **props):
        '''a joint between the groups of bodies a and b; its two connectors given in the world (detached from the
        faces, so they stay where the geometry put them)'''
        j = joints.newObject('App::FeaturePython', 'Joint')
        JointObject.Joint(j, JointObject.JointTypes.index(kind))
        if App.GuiUp:
            JointObject.ViewProviderJoint(j.ViewObject)
        j.Label = label
        j.Detach1 = j.Detach2 = True
        j.Reference1, j.Reference2 = ref(a), ref(b)
        j.Placement1 = a.getGlobalPlacement().inverse() * at_a
        j.Placement2 = b.getGlobalPlacement().inverse() * (at_b or at_a)
        for k, v in props.items():
            setattr(j, k, v)
        made.append(j)
        return j

    def lock(j):
        '''small parts ship locked: with several of their limits active at once a drag of the head stalls
        (FreeCAD 1.1.4). Its limits stay set; JointType back to the named type frees it.'''
        kind = j.JointType
        j.Label = f'{j.Label}: locked ({kind} when free)'
        j.JointType = 'Fixed'
        return j

    def limits(lo, hi, angle=False):
        k = 'Angle' if angle else 'Length'
        return {f'Enable{k}Min': True, f'Enable{k}Max': True, f'{k}Min': lo, f'{k}Max': hi}

    # movers first, out of the STEP's own tree; what is left of it is the frame
    key = group('Key', 'Key (K gear + pin)', part('plot-lock'))
    rack = group('KRack', 'K rack', feat('plot-linear-gear'), feat('rider(Symétrie miroir)'))
    pogo_tips = feats('Pogo Pin')
    pogo_tips = [o for o in pogo_tips if 'Base' not in o.Label]
    for i, o in enumerate(pogo_tips, 1):
        group(f'Pogo{i}', f'Pogo pin {i}', o)
    levers = feats('nub')
    lever_bodies = {o: next(k for k in o.InList if k.TypeId == 'App::Part') for o in levers}
    lever_body = {o: next(f for f in p.Group if f.Label.startswith('key')) for o, p in lever_bodies.items()}
    for i, o in enumerate(levers, 1):
        group(f'Lever{i}', f'Switch lever {i}', o)
    screw = group('Leadscrew', 'Z lead screw', *[feat(n) for n in SCREW_PARTS])
    nfc_tree = part('Limn-NFC-Slider v16')
    nfc = group('NFC', 'NFC reader slide', *[o for o in nfc_tree.Group if o.Label not in NFC_FIXED])
    chain_start = feat('ChainLink FFC')
    links = [o for o in feats('ChainLink') if o != chain_start]
    pin = {o: axis(o, 1.725, (0, 0, 1), full=True)[0] for o in links + [chain_start]}
    for o in pin:                                   # mid height of the link (its two pins are top and bottom)
        b = shape(o).BoundBox
        pin[o] = V(pin[o].x, pin[o].y, (b.ZMin + b.ZMax) / 2)
    order, left = [chain_start], set(links)
    while left:                                     # each link's pin sits one pitch from the next link's pin
        xy = lambda o: V(pin[o].x, pin[o].y, 0)
        nxt = [o for o in left if abs((xy(o) - xy(order[-1])).Length - CHAIN_PITCH) < 0.6]
        if len(nxt) != 1:
            raise ValueError(f'drag chain: {len(nxt)} links follow {order[-1].Label}')
        order.append(nxt[0])
        left.discard(nxt[0])
    for i, o in enumerate(order[1:], 1):
        group(f'Chain{i:02d}', f'Chain link {i}', o)
    group('ToolOnHead', 'Tool on the head: Stabilo', part('ActiveTool'))
    for i, (label, name) in enumerate(DOCKED.items(), 1):
        group(f'Docked{i}', label, part(name))
    head = group('Head', 'Stage Z: head', part('Limn-Z-Axis-Rider'), *[part(n) for n in HEAD_MOD])
    carriage = group('Carriage', 'Stage Y: carriage', part('Limn-Y-Axis'), part('Chain Start'),
                     *[part(n) for n in CARRIAGE_MOD])
    gantry = group('Gantry', 'Stage X: gantry', part('Limn-Axis-Right-Pulleys'), part('Limn-Axis-Left-Pulleys'),
                   feat('SteelRod-6x270 v1'), feat('SteelRod-6x270 v001'), part('limn ai key-post-left v1'),
                   part('Belt-Movable002'))
    frame = group('Frame', 'Frame', part('Limn-Export-42'))
    doc.recompute()

    # -- joints -------------------------------------------------------------------------------------------------------
    g = joints.newObject('App::FeaturePython', 'GroundedJoint')
    JointObject.GroundedJoint(g, frame)
    if App.GuiUp:
        JointObject.ViewProviderGroundedJoint(g.ViewObject)
    g.Label = 'Frame fixed'

    # X: the gantry on the long 8 mm rods. The frame's connector sits at machine 0, so the joint reads machine mm.
    rod8, rod6 = feat('SteelRod-8x285 v1'), feat('SteelRod-6x270 v1')
    at, d = axis(rod8, 4.0, (0, 1, 0))
    at6, d6 = axis(rod6, 3.0, (-1, 0, 0))
    at = V(at.x, at6.y, at.z)
    joint('X: gantry on the frame rods', 'Slider', rod8, feat('Plot-Axis-Rider'),
          jcs(at - d * POSE['X'], d), jcs(at, d), **limits(*TRAVEL['X']))
    rider = feat('Limn-Y-Axis-Rider')
    at = V(axis(rider, 6.2, (-1, 0, 0))[0].x, at6.y, at6.z)
    joint('Y: carriage on the gantry rods', 'Slider', rod6, rider,
          jcs(at - d6 * POSE['Y'], d6), jcs(at, d6), **limits(*TRAVEL['Y']))
    dowel = feats('3x50 mm Stainless Steel Dowel Pin')[0]
    at, d = axis(dowel, 1.5, (0, 0, 1))
    top = feat('ZAxisRider_Top')
    at = V(at.x, at.y, shape(top).BoundBox.Center.z)
    joint('Z: head on the carriage pins', 'Slider', dowel, top,
          jcs(at - d * POSE['Z'], d), jcs(at, d), **limits(*TRAVEL['Z']))
    rod = feat('Carbon Steel full threaded rod M3x30 -AA227 v2')
    at, d = axis(rod, 1.5, (0, 0, 1))
    motor_base = feat('Limn-Z42-Motor-Base')
    up = V(at.x, at.y, shape(motor_base).BoundBox.Center.z)
    lock(joint('Z screw turns in the carriage', 'Revolute', motor_base, feat('Limn-Z-Axis-Coupler'), jcs(up, d)))
    nut = feat('M3 Carbon Steel Square Nut - AB015')
    down = V(at.x, at.y, shape(nut).BoundBox.Center.z)
    # the thread: 720 deg of screw per mm of Z is more than a mouse drag's solver steps follow (Z jams), so it ships
    # suppressed with the screw locked; free both for a slow simulation
    j = joint('Z screw thread in the head nut', 'Screw', rod, nut, jcs(down, d), Distance=SCREW_PITCH)
    j.Label += ': suppressed (blocks Z drags)'
    j.Suppressed = True

    # the key: gear on the head, rack on its rails, meshed
    gear = feat('K-Gear')
    at, d = axis(gear, 3.3, (0, 1, 0))
    base = feat('plot-toolch-base')
    key_jcs = jcs(at, d)
    lock(joint('K key turns in the head', 'Revolute', base, gear, key_jcs))      # a fixed rack alone lets it wander
    rail = feat('rails(Symétrie miroir)')
    at, d = axis(rail, 0.75, (1, 0, 0))
    rider = feat('rider(Symétrie miroir)')
    at = V(shape(rider).BoundBox.Center.x, at.y, at.z)
    rack_jcs = jcs(at, d)
    lock(joint('K rack on its rails', 'Slider', rail, rider, rack_jcs, **limits(*K_TRAVEL)))
    module = K_TIP_R / (K_TEETH / 2 + 1)
    joint('K rack turns the key', 'RackPinion', rider, gear, rack_jcs, key_jcs, Distance=module * K_TEETH / 2)

    for i, o in enumerate(pogo_tips, 1):
        at, d = axis(o, 0.45, (0, 1, 0))
        seat = next(f for f in next(p for p in feat(o.Label.replace('Pin', 'Pin Base')).InList).Group
                    if 'Base' in f.Label)
        lock(joint(f'Pogo {i}', 'Slider', seat, o, jcs(at, d), **limits(*POGO_TRAVEL)))
    for i, o in enumerate(levers, 1):
        f = next(f for f in shape(o).Faces if f.Surface.TypeId == 'Part::GeomCylinder')
        s = f.Surface                               # the lever's swing arc: its centre is the pivot
        lock(joint(f'Lever {i}', 'Revolute', lever_body[o], o,
                   jcs(s.Center + s.Axis * sum(f.ParameterRange[2:]) / 2, s.Axis), **limits(*LEVER_TRAVEL, angle=True)))
    dowel = feat('dowel - 2x50 v1')
    at, d = axis(dowel, 1.0, (0, 1, 0))
    nfc_rider = feat('Limn-NFC-Rider')
    at = V(at.x, shape(nfc_rider).BoundBox.Center.y, at.z)
    joint('NFC: slide on its dowels', 'Slider', dowel, nfc_rider, jcs(at, d), **limits(*NFC_TRAVEL))

    # drag chain: carriage end (Chain Start) -> links -> the duct anchor on the frame
    up = V(0, 0, 1)
    bend = limits(-CHAIN_BEND, CHAIN_BEND, angle=True) if CHAIN_BEND else {}
    for i in range(1, len(order)):
        joint(f'Chain {i}', 'Revolute', order[i - 1], order[i], jcs(pin[order[i - 1]], up), **bend)
    joint(f'Chain {len(order)}: anchor', 'Revolute', feat('SOLID003'), order[-1], jcs(pin[order[-1]], up), **bend)

    # tools: fixed where they are; suppress a tool's joint to move it by hand
    plate = next(f for f in part('ActiveTool').OutListRecursive if f.Label.startswith('Limn-Tool-Dock-Plate'))
    joint('Tool on the head: locked', 'Fixed', base, plate, jcs(shape(plate).BoundBox.Center, (0, 1, 0)))
    dock = feat('DockBase2mm')
    for i, (label, name) in enumerate(DOCKED.items(), 1):
        plate = next(f for f in part(name).OutListRecursive if f.Label.startswith('Limn-Tool-Dock-Plate'))
        joint(f'{label}: docked', 'Fixed', dock, plate, jcs(shape(plate).BoundBox.Center, (0, 1, 0)))

    if App.GuiUp:                               # joint markers: only the main ones shown (Space on a joint shows it)
        for j in made:
            j.ViewObject.Visibility = j.Label[:2] in ('X:', 'Y:', 'Z:') or j.Label.startswith(('K key', 'NFC'))
    doc.recompute()
    code = asm.solve()
    drift = max((g.Placement.Base.Length + math.degrees(g.Placement.Rotation.Angle)) for g in groups.values())
    print(f'{len(groups)} groups, {len(made)} joints; solve {code}; largest drift from the STEP pose {drift:.2e}',
          flush=True)
    if code != 0 or drift > 1e-3:
        raise RuntimeError('the rig does not hold the STEP pose')
    if App.GuiUp:                               # the simulation classes need the GUI
        tour(asm, {j.Label.split(':')[0]: j for j in made})
    doc.recompute()
    tmp = OUT.replace('.FCStd', '.part.FCStd')
    doc.saveAs(tmp)
    os.replace(tmp, OUT)
    print('saved', OUT, flush=True)


def tour(asm, joint_of):
    '''a simulation that walks X, Y and Z over the bed: double-click the Tour object in the tree, then play'''
    import CommandCreateSimulation as Sim
    import UtilsAssembly
    sim = UtilsAssembly.getSimulationGroup(asm).newObject('App::FeaturePython', 'Tour')
    Sim.Simulation(sim)
    Sim.ViewProviderSimulation(sim.ViewObject)
    sim.Label = 'Tour (X, Y, Z)'
    sim.aTimeStart, sim.bTimeEnd, sim.cTimeStepOutput = 0.0, TOUR_S, TOUR_STEP
    motions = []
    drive = [(joint_of[a], f'{(POSE[a] + far) / 2:.4f} + {(POSE[a] - far) / 2:.4f}*cos({2 * turns}*pi*time/{TOUR_S:g})')
             for a, far, turns in TOUR]         # each axis from the STEP pose to a far point and back. Every free
    # main axis is driven (an undriven one wanders); a constant motion on the NFC slide made the solver singular
    for i, (j, formula) in enumerate(drive):
        m = asm.newObject('App::FeaturePython', f'Motion{i}')
        Sim.Motion(m, 'Linear', j, formula)
        Sim.ViewProviderMotion(m.ViewObject)
        motions.append(m)
    sim.Group = motions


try:
    build()
    open(OUT + '.ok', 'w').write('ok')
except Exception:
    traceback.print_exc()
    open(OUT + '.err', 'w').write(traceback.format_exc())
if App.GuiUp:
    os._exit(0)
