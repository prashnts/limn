# What the geometry decides, measured from the STEP meshes, in the dock frame (metres):
#
#   coupling   three balls (the tool's M3 button heads, spheres fitted to their domes) in three V's (pairs of
#              M2 shoulder screws' shanks, capsules): where the tool sits on the head
#   cam        the key's lock: the K dowel's ends ride ramps behind the plate's slot. The wall's height under
#              the dowel against the key's turn, from a height map of the plate (rays), widened by the
#              dowel's round section. The flat's overlap is set per tool by its button heads (params).
#   pin, slot  the K pin goes through the plate's slot before the plates mate: the slot's height decides how
#              far Z may be off (the approach profiles: ~0.3 mm)
#   pogo       the four pins' tips and axis
#   U          the holder: its arms, back wall (convex pieces sliced at the U's inner faces), the arms' top
#              (where the tool's lip rests), the switch's plunger
#   tool       the th7 body sliced at its lip (convex pieces), its centre of mass from the parts' volumes
#
# python -m dock.features   -> build/dock/features.json + cam.npz, and prints the checks
import json
from pathlib import Path

import numpy as np
import trimesh

from .frames import MM
from .parts import Parts, SIM

OUT = SIM / 'build' / 'dock'

DOWEL_RADIUS = 1.0 * MM         # 2x12 K dowel
SHANK_RADIUS = 1.25 * MM        # M2x2.5x6 shoulder screw: the 2.5 shoulder
CAM_RADII = np.arange(3.6, 6.01, 0.1) * MM      # where along the dowel the wall is looked at (its ends)
CAM_STEP_DEG = 0.5


# -- small helpers ---------------------------------------------------------------------------------------

def axis_of(points):
    '''The longest principal axis of a point cloud, and its centre.'''
    centre = points.mean(0)
    _, vectors = np.linalg.eigh((points - centre).T @ (points - centre))
    return vectors[:, -1], centre


def sphere_fit(points):
    '''Least squares sphere -> centre, radius.'''
    a = np.c_[2 * points, np.ones(len(points))]
    sol = np.linalg.lstsq(a, (points ** 2).sum(1), rcond=None)[0]
    centre = sol[:3]
    return centre, float(np.sqrt(sol[3] + centre @ centre))


def hull_pieces(mesh, cuts):
    '''Cut a mesh by the planes [(origin, normal)] into cells (each side of every plane), the convex hull of
    each non-empty cell. -> [trimesh]'''
    cells = [mesh]
    for origin, normal in cuts:
        nxt = []
        for c in cells:
            for n in (np.asarray(normal), -np.asarray(normal)):
                part = trimesh.intersections.slice_mesh_plane(c, n, origin, cap=True)
                if part is not None and len(part.faces) and part.volume > 1e-12:
                    nxt.append(part)
        cells = nxt
    return [c.convex_hull for c in cells]


# -- features ----------------------------------------------------------------------------------------------

def coupling(P):
    balls = []
    for part in P.tool_balls:
        m = part.mesh(P.head_place)
        dome = m.vertices[m.vertices[:, 0] < m.vertices[:, 0].min() + 1.5 * MM]   # toward the head
        centre, radius = sphere_fit(dome)
        balls.append({'centre': centre.tolist(), 'radius': radius})
    shanks = []
    for part in P.coupling_screws:
        v = part.mesh(P.head_place).vertices
        axis, centre = axis_of(v)
        # the shank: the part of the screw within the shoulder's radius of its axis (the head is wider)
        t = (v - centre) @ axis
        radial = np.linalg.norm((v - centre) - np.outer(t, axis), axis=1)
        shank = t[radial < SHANK_RADIUS * 1.05]
        a, b = centre + axis * shank.min(), centre + axis * shank.max()
        shanks.append({'from': a.tolist(), 'to': b.tolist(), 'radius': SHANK_RADIUS})
    return {'balls': balls, 'shanks': shanks}


def wall_map(P, step=0.05 * MM, half=8 * MM):
    '''The plate's back face as a height map: x of the wall (m, head frame, the tool seated as in the STEP)
    over (z, y), NaN where there is none (the slot). -> ys, zs, wall[z, y]'''
    plate = P.tool_plate.mesh(P.head_place)
    ys = np.arange(-half, half, step)
    zs = np.arange(-half, half, step)
    Y, Z = np.meshgrid(ys, zs)
    origins = np.c_[np.full(Y.size, 1.2 * MM), Y.ravel(), Z.ravel()]     # inside the chamber, behind the wall
    hits, index, _ = plate.ray.intersects_location(origins, np.tile([-1.0, 0, 0], (len(origins), 1)),
                                                   multiple_hits=False)
    wall = np.full(Y.size, np.nan)
    wall[index] = hits[:, 0]
    return ys, zs, wall.reshape(Y.shape)


def cam_table(ys, zs, wall, radii=np.arange(2.0, 7.01, 0.1) * MM, step_deg=0.5):
    '''Where a dowel's axis touches the wall, per point along it: T[angle, radius] = the axis x (m) at which a
    dowel of DOWEL_RADIUS lying along `angle` (deg, 0 = +y, toward +z) touches the wall at `radius` from the
    key's axis (its round section's footprint across). NaN: open (the slot). Both ends: angle and angle + 180.'''
    angles = np.arange(0, 360, step_deg)
    a = np.radians(angles)[:, None, None]
    r = radii[None, :, None]
    s = np.linspace(-DOWEL_RADIUS, DOWEL_RADIUS, 21)[None, None, :]
    y = r * np.cos(a) - s * np.sin(a)
    z = r * np.sin(a) + s * np.cos(a)
    step = ys[1] - ys[0]
    k = np.clip(np.round((y - ys[0]) / step).astype(int), 0, len(ys) - 1)
    j = np.clip(np.round((z - zs[0]) / step).astype(int), 0, len(zs) - 1)
    touch = wall[j, k] + np.sqrt(np.maximum(DOWEL_RADIUS ** 2 - s ** 2, 0.0))
    with np.errstate(invalid='ignore'):
        table = np.nanmax(np.where(np.isnan(touch), -np.inf, touch), axis=2)
    table[~np.isfinite(table)] = np.nan
    return angles, radii, table


def cam(P):
    '''The wall the dowel's ends press on, against the key's turn. -> angles (deg, 0 = the dowel along the
    slot), wall x (m, the most +x of the wall under the dowel's footprint, dowel radius included).'''
    ys, zs, wall = wall_map(P)
    step = ys[1] - ys[0]
    angles = np.arange(0, 180 + 1e-9, CAM_STEP_DEG)
    height = np.full(angles.shape, np.nan)
    # the dowel's front at the lateral offset s from its axis reaches x = -sqrt(r^2 - s^2): a wall point at
    # x_w touches it when x_w > that; the dowel's ends (radii CAM_RADII) along the angle, both ends
    offsets = np.linspace(-DOWEL_RADIUS, DOWEL_RADIUS, 21)
    for i, a in enumerate(np.radians(angles)):
        along = np.array([np.cos(a), np.sin(a)])
        across = np.array([-np.sin(a), np.cos(a)])
        best = -np.inf
        for sign in (1, -1):
            for r in CAM_RADII:
                for s in offsets:
                    y, z = sign * r * along + s * across
                    j, k = int(round((z - zs[0]) / step)), int(round((y - ys[0]) / step))
                    x_w = wall[j, k]
                    if not np.isnan(x_w):
                        best = max(best, x_w + np.sqrt(DOWEL_RADIUS ** 2 - s ** 2))
        height[i] = best
    return angles, height


def dowel_angle(P):
    '''The dowel's angle in the STEP (deg, about the docking axis, from the slot's direction).'''
    v = P.find('2x12 K-Dowel').mesh(P.head_place).vertices
    axis, _ = axis_of(v)
    return float(np.degrees(np.arctan2(axis[2], axis[1])) % 180)


def slot_and_pin(P):
    '''The slot's opening in the plate's face (rays up and down from the middle, at a few depths) and the K
    pin's section there.'''
    plate = P.tool_plate.mesh(P.head_place)
    face = plate.bounds[0, 0]
    rows = []
    for depth in (0.3, 1.0, 2.0) * np.array(MM):
        o = np.array([face + depth, 0.0, 0.0])
        up = plate.ray.intersects_location([o], [[0, 0, 1.0]], multiple_hits=False)[0]
        down = plate.ray.intersects_location([o], [[0, 0, -1.0]], multiple_hits=False)[0]
        rows.append({'x': float(o[0]), 'top': float(up[0, 2]), 'bottom': float(down[0, 2])})
    pin = P.find('K-Pin-Bot').mesh(P.head_place)
    section = pin.section(plane_origin=[face + 1.0 * MM, 0, 0], plane_normal=[1, 0, 0])
    pz = section.vertices[:, 2] if section is not None else np.array([np.nan])
    return {'face_x': float(face), 'slot': rows, 'pin_top': float(pz.max()), 'pin_bottom': float(pz.min()),
            'pin_tip_x': float(pin.bounds[1, 0])}


def pogo(P):
    tips = []
    for part in P.pogo_pins:
        m = part.mesh(P.head_place)
        tips.append({'tip': [float(m.bounds[1, 0]), *m.vertices[:, 1:].mean(0).tolist()],
                     'radius': float(np.ptp(m.vertices[:, 1]) / 2)})
    return tips


def holder(P):
    '''The U: convex pieces cut at the arms' inner faces, the arms' top, the switch plunger.'''
    item = P.dock_item.mesh(P.dock_place)
    # the arms' inner faces stand at |y| ~12.4: cut just inside them; the back wall's 45 deg corners apart from
    # its middle (one hull over both would fill the corner where the tool's back sits)
    cuts = [([0, y * MM, 0], [0, 1, 0]) for y in (12.0, -12.0, 6.0, -6.0)]
    pieces = hull_pieces(item, cuts)
    nub = P.holder_switch['nub'].mesh(P.dock_place)
    return {'pieces': [{'vertices': p.vertices.tolist(), 'faces': p.faces.tolist()} for p in pieces],
            'top_z': float(item.bounds[1, 2]),
            'front_x': float(item.bounds[0, 0]),
            'switch_tip': [float(nub.bounds[0, 0]), *nub.vertices[:, 1:].mean(0).tolist()],
            'switch_box': nub.bounds.tolist()}


def tool(P):
    '''The th7 body as convex pieces (below the lip, the lip), the plate's outline, the centre of mass.'''
    body = P.th7_body.mesh(P.head_place)
    # the lip apart (it overhangs the arms), its flare below (z 12-13.5, onto the arms' top chamfer) apart from
    # the straight sides, and the wide front (the plate's pocket, tapering into the U by x 10) apart from the
    # body behind: each piece narrows or widens steadily, so its hull is the body itself
    cuts = [([0, 0, 13.5 * MM], [0, 0, 1]), ([0, 0, 12.0 * MM], [0, 0, 1]), ([10.0 * MM, 0, 0], [1, 0, 0])]
    pieces = hull_pieces(body, cuts)
    plate = P.tool_plate.mesh(P.head_place)
    masses, coms = [], []
    for part in P.th7 + [P.tool_plate] + P.tool_balls:
        m = part.mesh(P.head_place)
        density = 7.9 if 'BHCS' in part.label else 1.25         # g/cm3: steel, PLA
        masses.append(m.volume * 1e6 * density)
        coms.append(m.center_mass)
    masses = np.array(masses)
    com = (np.array(coms) * masses[:, None]).sum(0) / masses.sum()
    return {'pieces': [{'vertices': p.vertices.tolist(), 'faces': p.faces.tolist()} for p in pieces],
            'plate_box': plate.bounds.tolist(),
            'com': com.tolist(), 'mass_from_volumes_g': float(masses.sum())}


def build(out=OUT):
    P = Parts()
    angles, height = cam(P)
    ys, zs, wall = wall_map(P)
    t_angles, t_radii, table = cam_table(ys, zs, wall)
    features = {
        'docked_shift_step_mm': P.docked_shift().tolist(),
        'coupling': coupling(P),
        'dowel_angle_step_deg': dowel_angle(P),
        'slot_pin': slot_and_pin(P),
        'pogo': pogo(P),
        'holder': holder(P),
        'tool': tool(P),
        'faces': faces(P),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / 'features.json').write_text(json.dumps(features))
    np.savez(out / 'cam.npz', angles=angles, height=height, ys=ys, zs=zs, wall=wall,
             table_angles=t_angles, table_radii=t_radii, table=table)
    return features, angles, height


def report(features, angles, height):
    mm = lambda v: np.round(np.asarray(v) / MM, 3)
    c = features['coupling']
    print('balls (centre mm, radius mm):', [(mm(b['centre']).tolist(), mm(b['radius'])) for b in c['balls']])
    print('dowel angle in the STEP:', round(features['dowel_angle_step_deg'], 2), 'deg')
    flat = np.nanmax(height[(angles > 65) & (angles < 85)])
    print('cam: flat at x', mm(flat), 'mm; heights above the flat by 10 deg:')
    for a in range(0, 181, 10):
        h = height[np.argmin(abs(angles - a))]
        print(f'  {a:3d} deg  {"open" if np.isinf(h) else f"{(h - flat) / MM:+.3f} mm"}')
    sp = features['slot_pin']
    print('slot (mm):', [(mm(r['x']), mm(r['bottom']), mm(r['top'])) for r in sp['slot']],
          'pin z', mm(sp['pin_bottom']), mm(sp['pin_top']), 'pin tip x', mm(sp['pin_tip_x']), 'face', mm(sp['face_x']))
    print('pogo tips (mm):', [mm(p['tip']).tolist() for p in features['pogo']])
    h = features['holder']
    print('holder: pieces', len(h['pieces']), 'top z', mm(h['top_z']), 'front x', mm(h['front_x']),
          'switch tip', mm(h['switch_tip']).tolist())
    f = features['faces']
    print('faces (mm):', {k: (mm(v).tolist() if not isinstance(v, (int, float)) else float(mm(v))) for k, v in f['u'].items()})
    print('           ', {k: (mm(v).tolist() if not isinstance(v, (int, float)) else float(mm(v))) for k, v in f['tool'].items()})
    t = features['tool']
    print('tool: pieces', len(t['pieces']), 'com mm', mm(t['com']).tolist(),
          'mass from volumes', round(t['mass_from_volumes_g'], 1), 'g')



# -- the holder and the tool as measured faces (what model.py builds the contacts from) -------------------

def _ray_y(mesh, x, z, sign):
    '''From the U's middle (y = 0) at (x, z), along +y or -y: the first face's |y| (m); inf: none.'''
    loc, _, _ = mesh.ray.intersects_location([[x, 0.0, z]], [[0.0, sign, 0.0]], multiple_hits=False)
    return float(abs(loc[0, 1])) if len(loc) else float('inf')


def _ray_x(mesh, y, z):
    '''Along +x at (y, z) from in front of the holder: where the first face stands (m), both sides' mean.'''
    xs = []
    for s in (1, -1):
        loc, _, _ = mesh.ray.intersects_location([[-0.02, s * y, z]], [[1.0, 0.0, 0.0]], multiple_hits=False)
        if len(loc):
            xs.append(float(loc[0, 0]))
    return float(np.mean(xs)) if xs else float('nan')


def _outer_y(mesh, x, z_lo, z_hi):
    '''The body's half-width at x between two heights (m): the widest section vertex.'''
    s = mesh.section(plane_origin=[x, 0, 0], plane_normal=[1, 0, 0])
    v = s.vertices[(s.vertices[:, 2] > z_lo) & (s.vertices[:, 2] < z_hi)]
    return float(np.abs(v[:, 1]).max())


def faces(P):
    '''The faces that meet between a tool and its holder, measured (m, dock frame, the CAD's docked pose):
    the U's inner walls (+y, -y), its mouth's lead-in, the arms' tops (the lip's rest), the back's 45 deg
    corners and wall; the tool's sides, lip, back chamfer and back face.'''
    item = P.dock_item.mesh(P.dock_place)
    body = P.th7_body.mesh(P.head_place)
    mid = 2.0 * MM
    u = {'inner_plus': _ray_y(item, 16 * MM, 8 * MM, 1), 'inner_minus': _ray_y(item, 16 * MM, 8 * MM, -1),
         'mouth_x': float(item.bounds[0, 0]),
         'mouth_plus': _ray_y(item, 8 * MM, mid, 1), 'mouth_minus': _ray_y(item, 8 * MM, mid, -1),
         'lead_end_x': 10.5 * MM,
         'top_z': float(item.bounds[1, 2]), 'bottom_z': float(item.bounds[0, 2]),
         'top_front_x': _ray_x(item, 13.6 * MM, float(item.bounds[1, 2]) - 0.3 * MM),
         'corner': [(x, _ray_y(item, x, 8 * MM, 1), _ray_y(item, x, 8 * MM, -1)) for x in (22 * MM, 26 * MM)],
         'back_x': 27.6 * MM, 'outer_x': float(item.bounds[1, 0])}
    t = {'side': _outer_y(body, 16 * MM, -10 * MM, 10 * MM),
         'lip': _outer_y(body, 16 * MM, 13.6 * MM, 18 * MM),
         'lip_z': 13.5 * MM, 'top_z': float(body.bounds[1, 2]), 'bottom_z': float(body.bounds[0, 2]),
         'front_x': 10.0 * MM, 'lip_front_x': 4.5 * MM, 'lip_back_x': 23.5 * MM,
         'chamfer': [(x, _outer_y(body, x, -10 * MM, 10 * MM)) for x in (22 * MM, 26 * MM)],
         'back_x': float(body.bounds[1, 0])}
    return {'u': u, 'tool': t}


if __name__ == '__main__':
    report(*build())
