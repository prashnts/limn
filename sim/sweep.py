# limn sim: a kinematic sweep along the docking axis (no physics yet). The head (and its tool, for a return) moves
# in the STEP frame from its pose toward a holder's docked pose; at each step the closest pairs between the moving
# bodies and the rack (with or without a seated tool) say where things touch first, and what.
# STEP frame: +Y = machine +X (into the rack), X = machine Y (holders 40 apart), Z = machine Z.
# .venv/bin/python sweep.py pick|return [--slot staedtler] [--dz 0] [--from -25] [--to 1] [--step 0.1]
import json
import sys
from pathlib import Path

import numpy as np
import trimesh

GEO = Path(__file__).resolve().parent / 'build' / 'geometry'
SLOTS = {'staedtler': 'Limn-Tool-Dock-Plate002', 'laser': 'Limn-Tool-Dock-Plate001', 'cutter': 'Limn-Tool-Dock-Plate'}
DOCKED_TOOL = {'staedtler': '[F] Limn-plot-tool-object-staedtler v4', 'laser': 'Limn-Laser-Pointer-Tool v3',
               'cutter': 'Plot-Cutter-Tool v11'}


def load():
    m = json.loads((GEO / 'parts.json').read_text())
    for p in m['parts']:
        p['mesh'] = trimesh.load(GEO / f"{p['id']}.stl", force='mesh')
    return m['parts']


def find(parts, label):
    return next(p for p in parts if p['label'] == label)


def groups(parts, slot, carried):
    '''moving bodies (the head, + its tool when carried) and the rack (the slot's own tool out when carried)'''
    in_ = lambda p, k: k in p['path']
    head = [p for p in parts if in_(p, 'Limn 2.1') and not in_(p, 'Drag-Chain') and (carried or not in_(p, 'ActiveTool'))]
    rack = [p for p in parts if in_(p, 'Limn-Export-42_Tool-Dock') and not (carried and in_(p, DOCKED_TOOL[slot]))]
    return head, rack


def docked_offset(parts, slot):
    '''the head's move (STEP mm) that puts its tool's plate where the slot's docked plate is'''
    a, b = find(parts, 'Limn-Tool-Dock-Plate003')['bbox'], find(parts, SLOTS[slot])['bbox']
    return np.array([(b[0] + b[3]) / 2 - (a[0] + a[3]) / 2, b[1] - a[1], b[2] - a[2]])


def sweep(kind='pick', slot='staedtler', dz=0.0, s0=-25.0, s1=1.0, step=0.1):
    parts = load()
    head, rack = groups(parts, slot, carried=kind == 'return')
    d = docked_offset(parts, slot) + [0, 0, dz]
    still = trimesh.collision.CollisionManager()
    for p in rack:
        still.add_object(p['id'], p['mesh'])
    moving = trimesh.collision.CollisionManager()
    for p in head:
        moving.add_object(p['id'], p['mesh'])
    label = {p['id']: p['label'] for p in parts}
    rows, first = [], None
    for s in np.arange(s0, s1 + 1e-9, step):
        T = trimesh.transformations.translation_matrix(d + [0, s, 0])
        for p in head:
            moving.set_transform(p['id'], T)
        hit, pairs = still.in_collision_other(moving, return_names=True)
        dist, names = (0.0, None) if hit else still.min_distance_other(moving, return_names=True)
        rows.append((round(float(s), 2), round(float(dist), 3), sorted({(label[a], label[b]) for a, b in pairs}) if hit else
                     [(label[names[0]], label[names[1]])]))
        if hit and first is None:
            first = rows[-1]
    return d, rows, first


if __name__ == '__main__':
    a = sys.argv[1:]
    opt = lambda k, v: type(v)(a[a.index(k) + 1]) if k in a else v
    d, rows, first = sweep(a[0] if a else 'pick', opt('--slot', 'staedtler'), opt('--dz', 0.0), opt('--from', -25.0),
                           opt('--to', 1.0), opt('--step', 0.1))
    print('docked offset (STEP mm)', d.round(3))
    last = None
    for s, dist, pairs in rows:
        key = (dist == 0, tuple(pairs[:2]))
        if key != last or s in (0.0,):
            print(f's {s:+6.2f} mm  {"CONTACT" if dist == 0 else f"gap {dist:.3f}"}  {pairs[:4]}')
            last = key
    print('first contact', first)
