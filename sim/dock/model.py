# The MuJoCo model of one case: the head on its carriage, the key, a tool, one holder. Built as MJCF text from
# the features (geometry) and the card (params), so a case is just a different card.
#
# Bodies (dock frame, metres):
#   carriage  driven along x, y, z by position actuators: where Klipper puts the toolhead
#   head      hangs on the carriage through the load cell and the Z rider: a pitch hinge behind the key (the
#             rider's loose bushings) and z, x slides (the cell), each a spring. No gravity of its own (the
#             empty head is the cell's tare): only what it carries or touches moves it.
#   key       the K dowel's carrier, a hinge on the head about the docking axis; K's stepper drives it
#             (forces.KeyDrive). Its cam on the plate is a force law (forces.Cam), not a contact.
#   tool      a free body: the th7 body (convex pieces), the plate's slot arms, the coupling's three balls,
#             an optional pen
#   world     the holder: its U as convex pieces
#
# Contacts: tool-holder and tool-head only (the head never touches the holder in the CAD).
from dataclasses import dataclass

import mujoco
import numpy as np

from .frames import MM
from .params import Params

DOCK, TOOL, HEAD, BODY = 1, 2, 4, 8     # contact groups (contype / conaffinity bits); BODY: the tool's body,
                                       # which meets the holder only


@dataclass(frozen=True)
class Case:
    '''What changes between runs besides the card: the tool's start, its plate's offsets.'''
    start: str = 'docked'               # 'docked': in the holder, head away; 'carried': locked on the head
    tool_dy: float = 0.0                # the tool's offset in the holder from where the CAD seats it (m)
    tool_dz: float = 0.0


def _vec(v):
    return ' '.join(f'{x:.7g}' for x in v)


def _mesh(name, piece, shift=(0, 0, 0)):
    v = np.asarray(piece['vertices']) + shift
    f = np.asarray(piece['faces'])
    return f'<mesh name="{name}" vertex="{_vec(v.ravel())}" face="{" ".join(map(str, f.ravel()))}"/>'


def _box_on_plane(name, point, normal, along, half, depth, group, conaff, extra=''):
    '''A box whose face lies on the plane (point, normal), the material behind it (against the normal):
    `along` is one in-plane direction, half = (half size along it, half size across), depth its thickness.'''
    n = np.asarray(normal, float) / np.linalg.norm(normal)
    a = np.asarray(along, float) - np.dot(along, n) * n
    a /= np.linalg.norm(a)
    b = np.cross(n, a)
    centre = np.asarray(point) - n * depth / 2
    quat = np.zeros(4)
    mujoco.mju_mat2Quat(quat, np.column_stack([a, b, n]).ravel())
    return (f'<geom name="{name}" type="box" pos="{_vec(centre)}" quat="{_vec(quat)}" '
            f'size="{half[0]:.7g} {half[1]:.7g} {depth / 2:.7g}" contype="{group}" conaffinity="{conaff}" {extra}/>')


def plate_shift(p: Params, features):
    '''How far the plate (and the tool's body) sit closer to the head than in the STEP: the button heads are
    screwed in until the key's flat overlaps the dowel by overlap_flat (the STEP has 0.85 mm).'''
    import numpy as np  # noqa: F401
    from .features import OUT
    cam = np.load(OUT / 'cam.npz')
    flat = np.nanmax(cam['height'][(cam['angles'] > 65) & (cam['angles'] < 85)])
    return flat - p.si('cam', 'overlap_flat_mm')


def build(p: Params, features, case: Case = Case()):
    '''-> (MjModel, info): info holds what forces.py needs (sites, numbers in SI).'''
    e = plate_shift(p, features)
    tshift = np.array([-e, case.tool_dy, case.tool_dz])
    mu = p.si('dock', 'mu_tool_dock')
    mu_c = p.si('coupling', 'mu_ball_shank')
    soft_c = p.si('coupling', 'contact_timeconst_s')      # the printed head gives under the balls
    tc = p.si('sim', 'timestep_s')
    assets, dock_geoms, tool_geoms, head_geoms = [], [], [], []
    assets.append('<texture name="grid" type="2d" builtin="checker" width="8" height="8"/>')

    # the holder's U and the tool's body as their measured faces (features.faces): a box behind each face. The
    # back wall and its 45 deg corners are fixed; each arm (its inner wall, lead-in and top) is on a sideways
    # spring: the arms flex as tools go in and out (Tool system: the plate "flexes", the U-cradle self-centres)
    u, t = features['faces']['u'], features['faces']['tool']
    paint = f'contype="{DOCK}" conaffinity="{BODY}" friction="{mu} 0.005 0.0001" rgba="0.3 0.35 0.8 1"'
    depth, z0, z1 = 3 * MM, u['bottom_z'], u['top_z']
    zmid, zhalf = (z0 + z1) / 2, (z1 - z0) / 2
    arms = {}
    for side, s, inner, mouth in (('plus', 1, u['inner_plus'], u['mouth_plus']),
                                  ('minus', -1, u['inner_minus'], u['mouth_minus'])):
        corner_start = u['corner'][0][1 if s > 0 else 2]
        x_wall = (u['lead_end_x'] + u['corner'][0][0]) / 2
        half_wall = (u['corner'][0][0] - u['lead_end_x']) / 2
        g = [_box_on_plane(f'wall_{side}', [x_wall, s * inner, zmid], [0, -s, 0], [1, 0, 0], (half_wall, zhalf),
                           depth, DOCK, BODY, paint[paint.index('friction'):])]
        a, b = np.array([u['mouth_x'], s * mouth]), np.array([u['lead_end_x'], s * inner])
        along = np.append(b - a, 0.0)
        normal = np.array([-(b - a)[1], (b - a)[0], 0.0]) * s          # into the U's free space
        if normal[0] > 0:
            normal = -normal
        g.append(_box_on_plane(f'lead_{side}', [*((a + b) / 2), zmid], normal, along,
                               (np.linalg.norm(b - a) / 2, zhalf), depth, DOCK, BODY, paint[paint.index('friction'):]))
        top_y = (inner + 21.5 * MM) / 2
        g.append(_box_on_plane(f'top_{side}', [(u['top_front_x'] + u['outer_x']) / 2, s * top_y, z1], [0, 0, 1],
                               [1, 0, 0], ((u['outer_x'] - u['top_front_x']) / 2, (21.5 * MM - inner) / 2), depth, DOCK,
                               BODY, paint[paint.index('friction'):]))
        arms[side] = g
        # the back corner (fixed)
        c0, c1 = u['corner']
        a = np.array([c0[0], s * c0[1 if s > 0 else 2]])
        b = np.array([c1[0], s * c1[1 if s > 0 else 2]])
        normal = np.array([-(b - a)[1], (b - a)[0], 0.0]) * s
        if normal[0] > 0:
            normal = -normal
        dock_geoms.append(_box_on_plane(f'corner_{side}', [*((a + b) / 2), zmid], normal, np.append(b - a, 0.0),
                                        (np.linalg.norm(b - a) / 2 + 0.5 * MM, zhalf), depth, DOCK, BODY,
                                        paint[paint.index('friction'):]))
    dock_geoms.append(_box_on_plane('back', [u['back_x'], 0.0, zmid], [-1, 0, 0], [0, 1, 0], (8.3 * MM, zhalf),
                                    depth, DOCK, BODY, paint[paint.index('friction'):]))
    k_arm = p.si('dock', 'arm_stiffness_N_per_mm')
    for side, geoms in arms.items():
        dock_geoms.append(f'''<body name="arm_{side}">
      <joint name="arm_{side}" type="slide" axis="0 1 0" stiffness="{k_arm}" damping="15" range="-0.002 0.002"/>
      <inertial pos="0.02 0 0" mass="0.03" diaginertia="1e-6 1e-6 1e-6"/>
      {chr(10).join(geoms)}
    </body>''')

    tpaint = f'friction="{mu} 0.005 0.0001" rgba="0.9 0.5 0.1 1"'
    sx, sy, sz = tshift
    side_half = (t['chamfer'][0][0] - t['front_x']) / 2
    tool_geoms.append(_box_on_plane('body_plus', [t['front_x'] + side_half + sx, t['side'] + sy, (t['bottom_z'] + t['lip_z']) / 2 + sz],
                                    [0, 1, 0], [1, 0, 0], (side_half, (t['lip_z'] - t['bottom_z']) / 2), depth, BODY, DOCK, tpaint))
    tool_geoms.append(_box_on_plane('body_minus', [t['front_x'] + side_half + sx, -t['side'] + sy, (t['bottom_z'] + t['lip_z']) / 2 + sz],
                                    [0, -1, 0], [1, 0, 0], (side_half, (t['lip_z'] - t['bottom_z']) / 2), depth, BODY, DOCK, tpaint))
    for side, s in (('plus', 1), ('minus', -1)):
        (x0, y0), (x1, y1) = t['chamfer']
        a, b = np.array([x0 + sx, s * y0 + sy]), np.array([x1 + sx, s * y1 + sy])
        normal = np.array([(b - a)[1], -(b - a)[0], 0.0]) * -s          # out of the tool
        if normal[0] < 0:
            normal = -normal
        tool_geoms.append(_box_on_plane(f'chamfer_{side}', [*((a + b) / 2), (t['bottom_z'] + t['lip_z']) / 2 + sz], normal,
                                        np.append(b - a, 0.0), (np.linalg.norm(b - a) / 2 + 0.3 * MM, (t['lip_z'] - t['bottom_z']) / 2),
                                        depth, BODY, DOCK, tpaint))
    tool_geoms.append(_box_on_plane('back_face', [t['back_x'] + sx, sy, (t['bottom_z'] + t['lip_z']) / 2 + sz], [1, 0, 0], [0, 1, 0],
                                    (t['chamfer'][1][1], (t['lip_z'] - t['bottom_z']) / 2), depth, BODY, DOCK, tpaint))
    # the lip, its leading (back) end rounded as in the CAD: a carried tool a little low rides up over the arms'
    # front edge (the rides: +5 g at the carried Z) instead of hitting it
    r_lip = 1.75 * MM
    lip_end = t['lip_back_x'] - r_lip
    lip_half = (lip_end - t['lip_front_x']) / 2
    lip_z = t['lip_z'] + r_lip + sz
    tool_geoms.append(f'<geom name="lip" type="box" pos="{_vec([t["lip_front_x"] + lip_half + sx, sy, lip_z])}" '
                      f'size="{lip_half:.7g} {t["lip"]:.7g} {r_lip:.7g}" contype="{BODY}" conaffinity="{DOCK}" {tpaint}/>')
    tool_geoms.append(f'<geom name="lip_end" type="capsule" size="{r_lip:.7g}" '
                      f'fromto="{_vec([lip_end + sx, -t["lip"] + sy, lip_z])} {_vec([lip_end + sx, t["lip"] + sy, lip_z])}" '
                      f'contype="{BODY}" conaffinity="{DOCK}" {tpaint}/>')
    sp = features['slot_pin']
    face = sp['face_x'] + tshift[0]
    arm_z = 2.0 * MM            # the slot's arms: 4 mm tall (the nose corners reach 1.9)
    mouth_z = 2.85 * MM         # at the face: the 45 deg chamfer, 0.85 deep
    # v3 (user 2026-12-08: the printed K pin aligns the plate): the slot is two arms (|y| from the relief's edge to
    # 7.5) around a round relief (r 3.5, the K-Pin's block turns in it, its corners at r 3.57 centring the plate)
    relief_r = 3.5 * MM
    y_in = float(np.sqrt(relief_r ** 2 - arm_z ** 2))                  # 2.87: where the arms meet the relief
    y_mid, y_half = (y_in + 7.5 * MM) / 2, (7.5 * MM - y_in) / 2
    for side, s in (('top', 1), ('bottom', -1)):
        for part, sy_ in (('p', 1), ('m', -1)):
            tool_geoms.append(_box_on_plane(
                f'slot_{side}_{part}', [face + 2.0 * MM, tshift[1] + sy_ * y_mid, s * arm_z + tshift[2]], [0, 0, -s],
                [1, 0, 0], (1.15 * MM, y_half), 1.5 * MM, TOOL, HEAD, f'friction="{mu} 0.005 0.0001" rgba="0.9 0.6 0.2 1"'))
            chamfer = [face + 0.425 * MM, tshift[1] + sy_ * y_mid, s * (arm_z + 0.425 * MM) + tshift[2]]
            tool_geoms.append(_box_on_plane(
                f'mouth_{side}_{part}', chamfer, [-1, 0, -s], [1, 0, s * -1], (0.6 * MM, y_half), 1.0 * MM, TOOL, HEAD,
                f'friction="{mu} 0.005 0.0001" rgba="0.9 0.6 0.2 1"'))
        a0 = np.arctan2(arm_z, y_in)
        phis = np.linspace(a0, np.pi - a0, 9)
        rm = relief_r + 0.425 * MM          # the relief's lead-in: the same 45 deg chamfer as the arms' mouths (STEP:
        for i, (p0, p1) in enumerate(zip(phis[:-1], phis[1:])):     # r 3.8 at the face, 3.5 from ~1.2 in)
            ph = s * (p0 + p1) / 2
            c_, s_ = np.cos(ph), np.sin(ph)
            tool_geoms.append(_box_on_plane(
                f'relief_mouth_{side}{i}', [face + 0.425 * MM, tshift[1] + rm * c_, tshift[2] + rm * s_],
                [-1, -c_, -s_], [1, -c_, -s_], (0.6 * MM, rm * (p1 - p0) / 2 * 1.08), 1.0 * MM, TOOL, HEAD,
                f'friction="{mu} 0.005 0.0001" rgba="0.95 0.7 0.3 1"'))
        for i, (p0, p1) in enumerate(zip(phis[:-1], phis[1:])):
            ph = s * (p0 + p1) / 2
            n_out = np.array([0.0, np.cos(ph), np.sin(ph)])
            seg = relief_r * (p1 - p0) / 2 * 1.08
            tool_geoms.append(_box_on_plane(
                f'relief_{side}{i}', [face + 2.0 * MM, tshift[1] + relief_r * n_out[1], tshift[2] + relief_r * n_out[2]],
                -n_out, [1, 0, 0], (1.15 * MM, seg), 1.0 * MM, TOOL, HEAD,
                f'friction="{mu} 0.005 0.0001" rgba="0.95 0.7 0.3 1"'))
    err = p.card.get('errors', {})
    balls = []
    for i, ball in enumerate(features['coupling']['balls']):
        # v2: each button head hand-screwed: out of its nominal depth (+ = stands further out, toward the head)
        # and off its axis (a tilted screw: its dome's centre moves sideways), errors.ball_*_mm
        c = np.asarray(ball['centre']) + [0, case.tool_dy, case.tool_dz]
        c = c + [-err.get('ball_depth_mm', [0, 0, 0])[i] * MM, err.get('ball_dy_mm', [0, 0, 0])[i] * MM,
                 err.get('ball_dz_mm', [0, 0, 0])[i] * MM]
        balls.append(c)
        tool_geoms.append(f'<geom name="ball{i}" type="sphere" size="{ball["radius"]:.7g}" '
                          f'pos="{_vec(c)}" '
                          f'contype="{TOOL}" conaffinity="{HEAD}" friction="{mu_c} 0.005 0.0001" solref="{soft_c} 1" '
                          f'rgba="0.8 0.8 0.8 1"/>')
    pen_mass = p.si('pen', 'mass_g')
    pen_axis = np.array([15.2 * MM, 0, 0]) + tshift
    if pen_mass > 0:
        length = p.si('pen', 'length_mm')
        tip = -17.9 * MM - p.si('pen', 'tip_below_body_mm')
        tool_geoms.append(f'<geom name="pen" type="capsule" size="{4.5 * MM}" '
                          f'fromto="{_vec(pen_axis + [0, 0, tip])} {_vec(pen_axis + [0, 0, tip + length])}" '
                          f'mass="{pen_mass}" contype="0" conaffinity="0" rgba="0.2 0.6 0.9 1"/>')

    # the head: the coupling's shanks, the K pin's nose (its four rounded corners)
    for i, s in enumerate(features['coupling']['shanks']):
        head_geoms.append(f'<geom name="shank{i}" type="capsule" size="{s["radius"]:.7g}" '
                          f'fromto="{_vec(s["from"])} {_vec(s["to"])}" contype="{HEAD}" conaffinity="{TOOL}" '
                          f'friction="{mu_c} 0.005 0.0001" rgba="0.6 0.6 0.7 1"/>')
    # v3: the K-Pin-Bot's block (STEP: 5.9 x 4.0, x -3.0..tip, corners r ~0.3) on the key: it turns with K; in the
    # plate's slot its corners meet the arms, turned they bear on the relief (r 3.57 vs 3.5) and centre the plate.
    # key.pin_clearance_mm: the printed fit in z (CAD 0; v2's fixed corners had 0.1)
    nose_tip = sp['pin_tip_x']
    clear = p.card.get('key', {}).get('pin_clearance_mm', 0.1) * MM
    r_c = 0.3 * MM
    key_geoms = []
    for i, (y, z) in enumerate(((1, 1), (-1, 1), (1, -1), (-1, -1))):
        cy, cz = y * (2.96 * MM - r_c), z * (2.0 * MM - clear - r_c)
        key_geoms.append(f'<geom name="nose{i}" type="capsule" size="{r_c}" '
                         f'fromto="{_vec([-3.0 * MM + r_c, cy, cz])} {_vec([nose_tip - r_c, cy, cz])}" '
                         f'contype="{HEAD}" conaffinity="{TOOL}" friction="{mu} 0.005 0.0001" rgba="0.3 0.5 0.9 1"/>')

    # masses
    tool_mass = p.si('tool', 'mass_g')
    com = np.asarray(features['tool']['com']) + tshift
    # inertia of a 25 x 31 x 36 mm block of the tool's mass (the body's envelope)
    size = np.array([25.0, 31.0, 36.0]) * MM
    inertia = tool_mass / 12 * np.array([size[1] ** 2 + size[2] ** 2, size[0] ** 2 + size[2] ** 2,
                                          size[0] ** 2 + size[1] ** 2])
    head_mass = p.si('head', 'mass_g')
    pivot = -p.si('head', 'pivot_behind_key_mm')
    k_pitch = p.card['head']['pitch_stiffness_Nmm_per_deg'] * 1e-3 * 180 / np.pi    # N m / rad
    k_x = p.si('head', 'x_stiffness_N_per_mm')
    key = p.key
    travel = np.radians(key.rack_travel_mm * key.deg_per_mm)
    unlock_end = np.radians(key.unlock_end_deg)
    kp = 2e5
    kb = p.card.get('key', {})
    bore_x = kb.get('tilt_pivot_behind_mm', 9.0) * MM
    k_tilt = kb.get('tilt_stiffness_Nmm_per_deg', 40.0) * 1e-3 * 180 / np.pi     # N m / rad
    k_ax = kb.get('axial_stiffness_N_per_mm', 50.0) * 1e3
    tilt_y = np.radians(err.get('key_tilt_y_deg', 0.0))
    tilt_z = np.radians(err.get('key_tilt_z_deg', 0.0))
    d_tilt = np.radians(err.get('dowel_tilt_deg', 0.0))
    d_dir = np.array([np.sin(d_tilt), np.cos(d_tilt), 0.0])
    d_off = err.get('dowel_offset_mm', 0.0) * MM
    d_perp = np.array([0.0, 0.0, err.get('dowel_offset_perp_mm', 0.0) * MM])           # v3: off the key's axis
    dowel_a, dowel_b = (d_off - 5.03 * MM) * d_dir + d_perp, (d_off + 5.03 * MM) * d_dir + d_perp   # 12.06 long, r 1
    yaw = np.radians(err.get('holder_yaw_deg', 0.0))
    hpitch = np.radians(err.get('holder_pitch_deg', 0.0))

    xml = f'''
<mujoco model="limn-dock">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="{tc}" gravity="0 0 -9.81" cone="elliptic" impratio="10" integrator="implicitfast">
    <flag multiccd="enable"/>
  </option>
  <visual>
    <global offwidth="1280" offheight="800"/>
    <headlight ambient="0.35 0.35 0.35" diffuse="0.6 0.6 0.6"/>
  </visual>
  <default>
    <geom solref="{p.si('sim', 'contact_timeconst_s')} 1" solimp="0.95 0.99 0.0002" condim="4"/>
  </default>
  <asset>
    {chr(10).join(assets)}
  </asset>
  <worldbody>
    <light pos="0 0 0.3" dir="0 0 -1"/>
    <body name="holder" euler="0 {hpitch} {yaw}">
    {chr(10).join(dock_geoms)}
    </body>
    <body name="carriage">
      <joint name="cx" type="slide" axis="1 0 0" damping="50"/>
      <joint name="cy" type="slide" axis="0 1 0" damping="50"/>
      <joint name="cz" type="slide" axis="0 0 1" damping="50"/>
      <inertial pos="0 0 0" mass="1" diaginertia="1e-3 1e-3 1e-3"/>
      <body name="head" gravcomp="1">
        <joint name="pitch" type="hinge" axis="0 1 0" pos="{pivot} 0 0" stiffness="{k_pitch}" damping="{k_pitch * 0.01}"/>
        <joint name="hz" type="slide" axis="0 0 1" range="-0.004 0.004"/>
        <joint name="hx" type="slide" axis="1 0 0" stiffness="{k_x}" damping="{k_x * 0.01}"/>
        <inertial pos="-0.01 0 0" mass="{head_mass}" diaginertia="5e-5 5e-5 5e-5"/>
        {chr(10).join(head_geoms)}
        <site name="key_axis" pos="0 0 0" size="0.0006" rgba="1 0.3 0.3 1"/>   <!-- a dot; the default 5 mm sphere read as a ball -->
        <body name="bore" pos="{-bore_x} 0 0" gravcomp="1">
          <!-- v2: the key (K pin + gear) in its printed bore: tilts about a point behind the key, gives along x
               (the O-ring under the gear); errors.key_tilt_* is a built-in tilt (the spring's rest) -->
          <joint name="bore_ty" type="hinge" axis="0 1 0" stiffness="{k_tilt}" springref="{tilt_y}" damping="{k_tilt * 0.002}" armature="1e-5" range="-0.035 0.035"/>
          <joint name="bore_tz" type="hinge" axis="0 0 1" stiffness="{k_tilt}" springref="{tilt_z}" damping="{k_tilt * 0.002}" armature="1e-5" range="-0.035 0.035"/>
          <joint name="bore_x" type="slide" axis="1 0 0" stiffness="{k_ax}" damping="{k_ax * 0.002}" armature="1e-3" range="-0.0005 0.0005"/>
          <inertial pos="{bore_x} 0 0" mass="0.002" diaginertia="1e-7 1e-7 1e-7"/>
          <body name="key" pos="{bore_x} 0 0" gravcomp="1">
            <joint name="key" type="hinge" axis="1 0 0" range="{unlock_end} {unlock_end + travel}" damping="1e-5"/>
            <!-- K's rotor seen through its 18:1 gearbox and the 1:1 rack: ~1e-5 kg m2 at the key -->
            <inertial pos="0 0 0" mass="0.003" diaginertia="1.5e-5 1e-5 1e-5"/>
            <!-- the dowel, drawn only (its contact is forces.CamGeo, on the plate's height map) -->
            <geom name="dowel" type="capsule" size="0.001" fromto="{_vec(dowel_a)} {_vec(dowel_b)}" contype="0" conaffinity="0" group="1" rgba="0.85 0.15 0.15 1"/>
            {chr(10).join(key_geoms)}
          </body>
        </body>
      </body>
    </body>
    <body name="tool">
      <freejoint name="tool"/>
      <inertial pos="{_vec(com)}" mass="{tool_mass}" diaginertia="{_vec(inertia)}"/>
      {chr(10).join(tool_geoms)}
    </body>
  </worldbody>
  <actuator>
    <position name="ax" joint="cx" kp="{kp}" kv="{2 * np.sqrt(kp)}"/>
    <position name="ay" joint="cy" kp="{kp}" kv="{2 * np.sqrt(kp)}"/>
    <position name="az" joint="cz" kp="{kp}" kv="{2 * np.sqrt(kp)}"/>
    <motor name="k" joint="key" gear="1" ctrlrange="-1 1"/>
  </actuator>
</mujoco>'''
    model = mujoco.MjModel.from_xml_string(xml)
    info = {'plate_shift': e, 'tool_shift': tshift, 'face_x': face, 'unlock_end': unlock_end,
            'lock_end': unlock_end + travel, 'pen_mass': pen_mass, 'xml': xml, 'balls': balls}
    return model, info
