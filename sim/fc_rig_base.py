# limn rig, step 1: the Fusion STEP imported once (in the GUI, so its colours are kept) and saved as
# build/rig/base.FCStd, which fc_rig.py rigs. Also build/rig/base.json for looking around without FreeCAD: every
# object (tree, global placement, box, volume) and each body's largest cylinders (axis, radius, length).
#   sim/vgui.sh sim/fc_rig_base.py
import json
import os
import time
import traceback

import FreeCAD as App

HERE = os.path.dirname(os.path.abspath(__file__))
STEP = os.environ.get('SIM_STEP', '/home/noop/limn-shot/Limn-Export-42-2.4.step')
OUT = os.path.join(HERE, 'build', 'rig')


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    doc = App.newDocument('limn_rig')
    if App.GuiUp:
        import ImportGui
        ImportGui.insert(STEP, doc.Name)
    else:
        import Import
        Import.insert(STEP, doc.Name)
    print(f'imported {len(doc.Objects)} objects in {time.time() - t0:.0f} s', flush=True)
    r = lambda v: [round(x, 4) for x in v]
    objs = []
    for o in doc.Objects:
        if o.TypeId not in ('App::Part', 'App::Link') and not o.isDerivedFrom('Part::Feature'):
            continue
        parents = [p for p in o.InList if p.TypeId in ('App::Part', 'App::LinkGroup', 'App::Link')]
        d = dict(name=o.Name, label=o.Label, type=o.TypeId, parent=parents[0].Name if parents else None,
                 nparents=len(parents), placement=r(o.getGlobalPlacement().toMatrix().A))
        if o.TypeId == 'App::Link':
            d['linked'] = o.LinkedObject.Name
        if o.isDerivedFrom('Part::Feature') and not o.Shape.isNull():
            s = o.Shape.copy()
            s.Placement = o.getGlobalPlacement()
            b = s.BoundBox
            d.update(box=r((b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)), volume=round(s.Volume, 2),
                     solids=len(s.Solids), faces=len(s.Faces))
            cyl = []
            for i, f in enumerate(s.Faces):
                surf = f.Surface
                if surf.TypeId != 'Part::GeomCylinder':
                    continue
                u0, u1, v0, v1 = f.ParameterRange
                c = surf.Center + surf.Axis * ((v0 + v1) / 2)
                cyl.append(dict(face=i + 1, r=round(surf.Radius, 4), axis=r(surf.Axis), at=r(c),
                                len=round(abs(v1 - v0), 3), sweep=round(abs(u1 - u0), 3), area=round(f.Area, 2)))
            cyl.sort(key=lambda c: -c['area'])
            d['cyl'] = cyl[:24]
        objs.append(d)
    json.dump(dict(step=STEP, objects=objs), open(os.path.join(OUT, 'base.json'), 'w'))
    tmp = os.path.join(OUT, 'base.part.FCStd')
    doc.saveAs(tmp)
    os.replace(tmp, os.path.join(OUT, 'base.FCStd'))
    print(f'saved in {time.time() - t0:.0f} s', flush=True)


try:
    main()
    open(os.path.join(OUT, 'base.ok'), 'w').write('ok')
except Exception:
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, 'base.err'), 'w').write(traceback.format_exc())
os._exit(0)
