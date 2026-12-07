# limn sim: FreeCAD (headless) side. Imports the Fusion STEP assembly, keeps the bodies under the subtrees that
# matter for docking (the moving head and its tool, the rack), writes each body's mesh (machine-independent
# STEP frame, mm) and a manifest: tree path, global placement, bounding box, volume, centre of mass.
# freecad.cmd sim/fc_export.py  (env SIM_STEP=<file.step> SIM_OUT=<dir> SIM_KEEP="<FreeCAD container labels>")
import json
import os
import time

import FreeCAD
import Import
import Mesh
import MeshPart

STEP = os.environ.get('SIM_STEP', '/home/noop/limn-shot/Limn-Export-42-2.4.step')   # absolute: the snap's ~ is its own
OUT = os.environ.get('SIM_OUT', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'build', 'geometry'))
KEEP = [k.strip() for k in os.environ.get('SIM_KEEP', 'Limn 2.1,Limn-Export-42_Tool-Dock').split(',') if k.strip()]   # FreeCAD's labels: the moving head + tool, the rack
# SIM_KEEP_PART: or any label on the path containing one of these (the LED plate over the docks: 'LED,Led')
KEEP_PART = [k.strip() for k in os.environ.get('SIM_KEEP_PART', '').split(',') if k.strip()]
# SIM_BOX="x0,y0,z0,x1,y1,z1" (STEP mm): instead, every body whose bounding box overlaps this box
BOX = [float(v) for v in os.environ.get('SIM_BOX', '').split(',') if v.strip()]
LIN, ANG = 0.1, 0.4             # mesh deflection (mm, rad): contacts to ~0.1 mm

t0 = time.time()
doc = FreeCAD.newDocument('limn')
Import.insert(STEP, doc.Name)
print(f'imported {len(doc.Objects)} objects in {time.time() - t0:.0f} s', flush=True)


def path_of(obj):
    '''Labels from the root down (the first parent chain FreeCAD knows).'''
    names, o = [obj.Label], obj
    while True:
        parents = [p for p in o.InList if p.TypeId in ('App::Part', 'App::LinkGroup', 'App::Link')]
        if not parents:
            break
        o = parents[0]
        names.append(o.Label)
    return list(reversed(names))


def matrix(placement):
    '''4x4 rows, mm: FreeCAD's Matrix.A is the 16 values flat'''
    a = [round(v, 6) for v in placement.toMatrix().A]
    return [a[0:4], a[4:8], a[8:12], a[12:16]]


os.makedirs(OUT, exist_ok=True)
parts = []
for obj in doc.Objects:
    if not obj.isDerivedFrom('Part::Feature') or obj.Shape.isNull() or not obj.Shape.Solids:
        continue
    path = path_of(obj)
    if BOX:
        b = obj.Shape.copy()
        b.Placement = obj.getGlobalPlacement()
        b = b.BoundBox
        if b.XMax < BOX[0] or b.XMin > BOX[3] or b.YMax < BOX[1] or b.YMin > BOX[4] or b.ZMax < BOX[2] or b.ZMin > BOX[5]:
            continue
    elif KEEP_PART:
        if not any(k in label for k in KEEP_PART for label in path):
            continue
    elif KEEP and not any(k in path for k in KEEP):
        continue
    shape = obj.Shape.copy()
    shape.Placement = obj.getGlobalPlacement()
    name = f'{len(parts):04d}'
    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=LIN, AngularDeflection=ANG)
    mesh.write(os.path.join(OUT, name + '.stl'))
    bb = shape.BoundBox
    vol = sum(s.Volume for s in shape.Solids)
    com = shape.Solids[0].CenterOfMass if len(shape.Solids) == 1 else None
    parts.append(dict(id=name, label=obj.Label, path=path, volume=round(vol, 3),
                      bbox=[round(v, 3) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)],
                      com=[round(c, 3) for c in com] if com else None,
                      placement=matrix(obj.getGlobalPlacement()), solids=len(shape.Solids)))
json.dump(dict(step=STEP, keep=KEEP, parts=parts), open(os.path.join(OUT, 'parts.json'), 'w'), indent=1)
print(f'{len(parts)} bodies -> {OUT} in {time.time() - t0:.0f} s', flush=True)
