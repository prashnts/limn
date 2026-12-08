# What MuJoCo's contacts don't do by themselves, applied each step as forces on the bodies:
#
#   Cam        the K dowel's ends on the plate's ramps: a spring on the interference (the cam table, the plate
#              shift, how far the tool has moved off the head), its ramp torque on the key, friction
#   KeyDrive   K's stepper: follows K_LOCK / K_UNLOCK's stroke up to its stall torque, slips past it, is
#              back-drivable when off
#   Pogo       four sprung pins on the plate's face
#   Magnets    the head's (an open tool on the head) and the holder's (the tool home in its holder)
#   Ceiling    the push-down a carried tool meets 5.2 mm before home (measured, not in the CAD)
#
# Every force is a point force on a body (xfrc_applied at the body's centre of mass: force + moment).
from dataclasses import dataclass, field

import mujoco
import numpy as np

from .features import OUT
from .frames import MM


def push(model, data, body, point, force):
    '''Add a force at a world point to a body's applied wrench.'''
    torque = np.zeros(3)
    mujoco.mj_applyFT(model, data, np.asarray(force, float), torque, np.asarray(point, float), body,
                      data.qfrc_applied)


def soft_sign(v, scale):
    '''Coulomb friction's sign, smoothed near zero speed (no chatter at rest).'''
    return np.tanh(v / scale)


@dataclass
class Frames:
    '''Body ids and where things are this step (world), read once per step.'''
    model: mujoco.MjModel
    head: int = field(init=False)
    key: int = field(init=False)
    tool: int = field(init=False)

    def __post_init__(self):
        name = lambda n: mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, n)
        self.head, self.key, self.tool = name('head'), name('key'), name('tool')

    def pose(self, data, body):
        return data.xpos[body].copy(), data.xmat[body].reshape(3, 3).copy()

    def tool_in_head(self, data):
        '''The tool's frame expressed in the head's: (offset, rotation). Seated: (0, I).'''
        hp, hr = self.pose(data, self.head)
        tp, tr = self.pose(data, self.tool)
        return hr.T @ (tp - hp), hr.T @ tr


class Cam:
    '''The dowel pulls the plate onto the head when the key is turned off the slot.'''

    def __init__(self, p, info):
        table = np.load(OUT / 'cam.npz')
        self.angles = np.radians(table['angles'])
        # open (the dowel in the slot): a wall 3 mm away, so the ramp's slope stays finite at the edges
        self.height = np.where(np.isfinite(table['height']), table['height'], -3.0 * MM)
        self.shift = info['plate_shift']
        self.k = p.si('cam', 'stiffness_N_per_mm')
        self.r = p.si('cam', 'contact_radius_mm')
        self.mu = p.si('cam', 'mu_dowel')
        self.reach = 2.0 * MM       # the dowel sits ~2 mm into the plate: further off, it is out
        self.damping = 15.0         # N s/m on the interference's rate (the 32 g tool on a 20 N/mm cam: ~0.3 critical)
        self.force = 0.0            # the last step's normal force (N), for the trace
        self._last = None

    def wall(self, theta):
        '''The wall's interference with the dowel at key angle theta (rad) for a seated tool (m); its slope
        (m per rad). The table covers 0..180 deg and repeats every half turn.'''
        a = theta % np.pi
        h = np.interp(a, self.angles, self.height)
        da = np.radians(0.5)
        slope = (np.interp(a + da, self.angles, self.height) - np.interp(a - da, self.angles, self.height)) / (2 * da)
        return h - self.shift, slope

    def apply(self, model, data, fr: Frames, theta, omega_rel):
        offset, rot = fr.tool_in_head(data)
        if offset[0] > self.reach or abs(offset[1]) > 2 * MM or abs(offset[2]) > 2 * MM:
            # the dowel is out of the plate's chamber (the tool came off): nothing to press on
            self.force, self._last = 0.0, None
            return 0.0
        h, slope = self.wall(theta)
        # the tool moved off the head along the key's axis (head x): the wall comes onto the dowel
        interference = h + offset[0]
        rate = 0.0 if self._last is None else (interference - self._last) / model.opt.timestep
        self._last = interference
        if interference <= 0:
            self.force = 0.0
            return 0.0
        f = max(0.0, self.k * interference + self.damping * rate)
        self.force = f
        hp, hr = fr.pose(data, fr.head)
        axis = hr[:, 0]
        # the two contact points, the dowel's ends at the contact radius, at the key's angle
        along = hr @ np.array([0.0, np.cos(theta), np.sin(theta)])
        for s in (1, -1):
            point = hp + s * self.r * along
            push(model, data, fr.tool, point, -axis * f / 2)
            push(model, data, fr.key, point, axis * f / 2)
        # the ramp turns the key back off it; friction against the key's turn on the plate
        torque = -f * slope - self.mu * f * self.r * soft_sign(omega_rel, 0.05)
        mujoco.mj_applyFT(model, data, np.zeros(3), axis * torque, hp, fr.key, data.qfrc_applied)
        mujoco.mj_applyFT(model, data, np.zeros(3), -axis * torque, hp, fr.tool, data.qfrc_applied)
        return torque


class CamGeo:
    '''v2: the K dowel as a body on the key, the plate's back face as a height map on the tool (features.cam_table).
    The dowel is sampled along its length (both ends, where the wall can be) in the key's own pose, so the key's
    tilt in its bore, the dowel's tilt, axial offset and offset across the key's axis (errors.*), the tool's tilt and offset on the head all act:
    each sample presses the wall by its interference (a line spring + damping, its normal from the wall's slope),
    with Coulomb friction against the sample's real sliding. Forces go to the key and the tool as one wrench each.'''

    def __init__(self, p, info):
        c = np.load(OUT / 'cam.npz')
        self.step_a = np.radians(c['table_angles'][1] - c['table_angles'][0])
        self.r0 = float(c['table_radii'][0])
        self.step_r = float(c['table_radii'][1] - c['table_radii'][0])
        t = c['table']
        open_ = np.isnan(t)
        self.open = open_.astype(float)
        self.T = np.where(open_, -5.0 * MM, t)               # open: a wall far behind (no contact)
        g = np.where(open_, np.nan, t)
        dT_da = np.gradient(g, self.step_a, axis=0)
        dT_dr = np.gradient(g, self.step_r, axis=1)
        self.dTa = np.nan_to_num(dT_da)                        # m/rad
        self.dTr = np.nan_to_num(dT_dr)                        # m/m
        self.na, self.nr = t.shape
        self.shift = info['tool_shift']                        # the tool's geoms vs the STEP (plate shift, dy, dz)
        e = p.card.get('errors', {})
        tilt = np.radians(e.get('dowel_tilt_deg', 0.0))
        offset = e.get('dowel_offset_mm', 0.0) * MM
        self.r_dowel = 1.0 * MM
        half = 6.03 * MM
        u = np.r_[np.linspace(-half, -2.6 * MM, 15), np.linspace(2.6 * MM, half, 15)] + offset
        self.du = (half - 2.6 * MM) / 14
        d = np.array([np.sin(tilt), np.cos(tilt), 0.0])     # the dowel along +y at key angle 0, tipped toward x
        self.pts = np.outer(u, d)                             # in the key's frame
        # v3 (user 2026-12-08: it looks centred, it may not be): the dowel's line off the key's axis, across it
        self.pts[:, 2] += e.get('dowel_offset_perp_mm', 0.0) * MM
        flat_len = 2.4 * MM                                   # a full contact along the ramp ring, each end
        self.k = p.si('cam', 'stiffness_N_per_mm') / (2 * flat_len)      # N/m per m of dowel
        self.c = 15.0 / (2 * flat_len)
        self.mu = p.si('cam', 'mu_dowel')
        self.v0 = 0.2 * MM
        self.beta = 0.0             # the key's turn friction: its bristle (rad), sticks within beta_max
        self.beta_max = np.radians(0.05)
        self.force = 0.0
        self.torque = 0.0           # about the key's axis, on the key (for K's log)
        self._v6 = np.zeros(6)

    def _lookup(self, a, r):
        fa = (a % (2 * np.pi)) / self.step_a
        fr = np.clip((r - self.r0) / self.step_r, 0, self.nr - 1.001)
        i0 = np.floor(fa).astype(int) % self.na
        i1 = (i0 + 1) % self.na
        j0 = np.floor(fr).astype(int)
        j1 = j0 + 1
        wa = fa - np.floor(fa)
        wr = fr - j0
        out = []
        for tab in (self.T, self.dTa, self.dTr, self.open):
            out.append((tab[i0, j0] * (1 - wa) + tab[i1, j0] * wa) * (1 - wr)
                       + (tab[i0, j1] * (1 - wa) + tab[i1, j1] * wa) * wr)
        return out

    def _velocity(self, model, data, body):
        mujoco.mj_objectVelocity(model, data, mujoco.mjtObj.mjOBJ_BODY, body, self._v6, 0)
        return self._v6[3:].copy(), self._v6[:3].copy()       # linear at the body's origin, angular (world)

    def apply(self, model, data, fr: 'Frames', theta=None, omega_rel=None):
        kp, kr = fr.pose(data, fr.key)
        tp, tr = fr.pose(data, fr.tool)
        world = kp + self.pts @ kr.T                          # the samples, world
        q = (world - tp) @ tr                                 # in the tool's frame
        y, z = q[:, 1] - self.shift[1], q[:, 2] - self.shift[2]
        r = np.hypot(y, z)
        a = np.arctan2(z, y)
        T, dTa, dTr, opn = self._lookup(a, r)
        pen = T + self.shift[0] - q[:, 0]
        # behind the plate only: a dowel more than 2 mm into the wall is in front of it (the tool off the head,
        # the head coming in): the plate's face, not its ramps, is what it would meet (the K pin's slot leads it)
        off = (tr.T @ (fr.pose(data, fr.head)[0] - tp))[0]
        if off < -2.5 * MM:
            self.force, self.torque = 0.0, 0.0
            return 0.0
        hit = (pen > 0) & (pen < 2.0 * MM) & (opn < 0.5) & (r > self.r0)
        self.force, self.torque = 0.0, 0.0
        if not hit.any():
            self.beta = 0.0
            return 0.0
        a, r, pen, dTa, dTr = a[hit], r[hit], pen[hit], dTa[hit], dTr[hit]
        ca, sa = np.cos(a), np.sin(a)
        gy = dTr * ca - dTa / r * sa                          # the wall's slope in the tool's y, z
        gz = dTr * sa + dTa / r * ca
        n_t = np.c_[np.ones_like(gy), -gy, -gz]
        n_t /= np.linalg.norm(n_t, axis=1)[:, None]
        n = n_t @ tr.T                                        # world: out of the wall, onto the dowel
        contact = world[hit] - n * self.r_dowel
        vk, wk = self._velocity(model, data, fr.key)
        vt, wt = self._velocity(model, data, fr.tool)
        v_rel = (vk + np.cross(wk, contact - kp)) - (vt + np.cross(wt, contact - tp))
        vn = np.einsum('ij,ij->i', v_rel, n)
        f = np.maximum(0.0, self.k * self.du * pen - self.c * self.du * vn)
        # friction: along the key's turn as a bristle (sticks for real: a stalled key holds; smoothed Coulomb
        # let it creep through the detent over a 3 s stroke), the rest of the sliding smoothed
        axis = kr[:, 0]
        arm = contact - kp
        arm -= np.outer(arm @ axis, axis)
        r_perp = np.linalg.norm(arm, axis=1)
        e_t = np.cross(axis, arm) / np.maximum(r_perp, 1e-9)[:, None]
        v_turn = np.einsum('ij,ij->i', v_rel, e_t)
        v_o = v_rel - vn[:, None] * n - v_turn[:, None] * e_t
        speed = np.linalg.norm(v_o, axis=1)
        fric = -(self.mu * f * np.tanh(speed / self.v0) / np.maximum(speed, 1e-9))[:, None] * v_o
        cap = float((self.mu * f * r_perp).sum())             # N m: what the dowel's friction can hold
        w_rel = float((wk - wt) @ axis)
        d = w_rel * model.opt.timestep
        self.beta += d - abs(d) * self.beta / self.beta_max
        self.beta = float(np.clip(self.beta, -self.beta_max, self.beta_max))
        t_fric = -cap * self.beta / self.beta_max
        F = f[:, None] * n + fric                             # on the dowel (key); minus on the tool
        f_key = F.sum(0)
        t_key = np.cross(contact - kp, F).sum(0) + axis * t_fric
        t_tool = np.cross(contact - tp, -F).sum(0) - axis * t_fric
        mujoco.mj_applyFT(model, data, f_key, t_key, kp, fr.key, data.qfrc_applied)
        mujoco.mj_applyFT(model, data, -f_key, t_tool, tp, fr.tool, data.qfrc_applied)
        self.force = float(f.sum())
        self.torque = float(t_key @ axis)
        return self.torque


class KeyDrive:
    '''K's stepper on the key hinge. A move counts its steps out on time (speed, units); the motor's field
    leads the key by at most a full step: past that it slips and loses those steps for good (it never
    catches up), so the key may end short of the command. Its torque toward the field tops out at the stall
    torque. After the move it is switched off (ENABLE=0): back-drivable, a little friction.'''

    def __init__(self, p, info, joint='key'):
        k = p.key
        self.rad_per_unit = np.radians(k.mm_per_unit * k.deg_per_mm)
        base = p.si('key', 'stall_rack_N')
        key = p.card['key']
        self.stall_lock = key.get('stall_lock_N', base) * 4.8 * MM               # N m at the key
        self.stall_unlock = key.get('stall_unlock_N', base) * 4.8 * MM
        self.stall = max(self.stall_lock, self.stall_unlock)
        self.slip = np.radians(k.slip_deg)
        self.off_friction = p.si('key', 'detent_torque_Nmm')
        self.joint = joint
        self.command = None         # rad, the steps sent so far; None: off
        self.end = None
        self.lost = 0.0             # rad of steps lost to slipping in this move
        self.direction = 0
        self.rate = 0.0
        self.slips = 0              # moves that lost steps (a stall)

    def start(self, theta, units, speed):
        '''A move of `units` (+ locks) at `speed` units/s from where the key is.'''
        self.command = theta
        self.end = theta + units * self.rad_per_unit
        self.direction = 1 if units > 0 else -1
        self.rate = speed * self.rad_per_unit
        self._stall = self.stall_lock if units > 0 else self.stall_unlock
        self.lost = 0.0
        self._slipped = False

    @property
    def running(self):
        return self.command is not None

    def torque(self, theta, omega, dt):
        if self.command is None:
            return -self.off_friction * soft_sign(omega, 0.05)
        self.command += self.direction * self.rate * dt
        if self.direction * (self.command - self.end) >= 0:
            self.command = None         # the move is over: ENABLE=0
            if self._slipped:
                self.slips += 1
            return 0.0
        field = self.command - self.lost
        lead = field - theta
        if abs(lead) > self.slip:
            # held back: the field slips past the rotor, those steps are gone
            self.lost += lead - np.sign(lead) * self.slip
            self._slipped = True
            lead = np.sign(lead) * self.slip
        return float(np.clip(self._stall * lead / self.slip - 2e-5 * omega, -self._stall, self._stall))


class Pogo:
    '''The four pins: their tips stand `protrusion` past the plate's face at the mate; pressed, each pushes
    the plate off the head with preload + k x compression ('pad'); in 'slot' mode the plate has holes.'''

    def __init__(self, p, features):
        self.on = p.pogo.mode == 'pad'
        self.k = p.si('pogo', 'stiffness_N_per_mm')
        self.preload = p.si('pogo', 'preload_N')
        self.protrusion = p.si('pogo', 'protrusion_mm')
        self.pins = [np.array(t['tip'][1:]) for t in features['pogo']]      # y, z in the head
        self.force = 0.0

    def apply(self, model, data, fr: Frames):
        self.force = 0.0
        if not self.on:
            return
        offset, rot = fr.tool_in_head(data)
        hp, hr = fr.pose(data, fr.head)
        for yz in self.pins:
            # the plate's face moves with the tool: its x at the pin, in the head (small turns)
            face_x = offset[0] + rot[0, 1] * yz[0] + rot[0, 2] * yz[1]
            compression = self.protrusion - face_x
            if compression <= 0:
                continue
            f = self.preload + self.k * compression
            point = hp + hr @ np.array([0.0, yz[0], yz[1]])
            push(model, data, fr.tool, point, hr[:, 0] * f)
            push(model, data, fr.head, point, -hr[:, 0] * f)
            self.force += f


class Magnets:
    '''The head's magnets hold an open tool onto it; the holder's pull it home. Both as a pull that falls off
    with distance: F = pull / (1 + (d / reach)^2).'''

    def __init__(self, p, balls=None, tool_shift=None):
        self.balls = None if balls is None else np.asarray(balls)      # v2: the tool's balls (tool frame)
        self.tool_shift = np.zeros(3) if tool_shift is None else np.asarray(tool_shift)
        self.head_pull = p.si('head_magnets', 'pull_N')
        self.head_reach = p.si('head_magnets', 'reach_mm')
        # v3b (user 2026-12-08): two stacks of 2 round 4x2 magnets on each radial's shoulder-screw heads (NN), the
        # steel screws carry their flux to the groove: each ball pulled into its groove (toward a point behind its
        # seat between its two shanks), by how far it has left the seat across the groove. 'axial': v2's pull along x
        self.head_kind = p.head_magnets.__dict__.get('model', 'axial')
        self.groove_depth = 2.0 * MM
        self.grooves = None             # set by the Sim: per ball (seat, groove axis), head frame
        self.dock_pull = p.si('dock', 'magnet_pull_N')
        self.dock_reach = p.si('dock', 'magnet_reach_mm')
        # v3 (2026-12-08 live): the holder's side magnets also line the tool up in height. A tool that comes in
        # high (carried Z - pick Z ~1.05 on every slot) is pulled down to its home height; locked, it drags the
        # head down (the rides' "push-back", stronger the higher), open, the head's K pin in its slot (the
        # returns: -27..-193 g by slot; a Z drop relieves it at ~2 N/mm). 0: off (v2).
        d = p.dock.__dict__
        self.z_k = d.get('magnet_z_N_per_mm', 0.0) * 1e3
        self.z_onset = d.get('magnet_z_onset_mm', 5.2) * MM
        self.z_ramp = d.get('magnet_z_ramp_mm', 3.0) * MM
        self.z_cap = d.get('magnet_z_cap_N', 3.0)
        # the same magnets (10x5x1) in every slot (user 2026-12-08): a slot differs by its gap only, which scales
        # the pull in and the height alignment together
        self.gap_scale = float(np.exp(-d.get('magnet_gap_mm', 0.0) / d.get('magnet_gap_scale_mm', 1.0)))
        self.dock_pull *= self.gap_scale
        self.z_k *= self.gap_scale
        self.z_cap *= self.gap_scale
        self.z_force = 0.0
        self.rest = np.zeros(3)
        # v3b (2026-12-08): the real magnets, 10 x 5 x 1 cuboids at their CAD pockets (dock frame, docked; the tool's
        # in its frame = the CAD's + tool_shift), magnetised across the gap (y); the force from forces.cuboid
        # (Akoun-Yonnet). polarity +1: the faces across each gap attract, -1: they repel. One Br for all; a slot's
        # walls (their magnets) further out by magnet_wall_mm.
        self.kind = d.get('magnet_model', 'law')
        if self.kind == 'cuboid':
            br, pol, wall = d.get('magnet_Br_T', 1.3), d.get('magnet_polarity', 1.0), d.get('magnet_wall_mm', 0.0)
            sx, sz = d.get('magnet_dx_mm', 0.0), d.get('magnet_dz_mm', 0.0)     # the holder's magnets off the CAD
            self.cub_h = (2.5 * MM, 5.0 * MM, 0.5 * MM)          # formula axes: dock x (5), dock z (10), dock y (1)
            self.cub_holder = [(np.array([16.50 + sx, 13.10 + wall, -0.02 + sz]) * MM, -br),
                               (np.array([16.50 + sx, -12.72 - wall, -0.02 + sz]) * MM, br)]
            self.cub_tool = [(np.array([16.45, 11.21, -0.22]) * MM, -br * pol),
                             (np.array([16.45, -11.21, -0.21]) * MM, br * pol)]
            self._holder_id = None

    def apply(self, model, data, fr: Frames):
        offset, _ = fr.tool_in_head(data)
        hp, hr = fr.pose(data, fr.head)
        tp, _ = fr.pose(data, fr.tool)
        if self.balls is not None and self.head_kind == 'groove' and self.grooves is not None:
            _, tr = fr.pose(data, fr.tool)
            for b_, (seat, gaxis) in zip(self.balls, self.grooves):
                w = tp + tr @ b_
                q = hr.T @ (w - hp)                      # the ball in the head frame
                d = q - seat
                d_perp = d - gaxis * d.dot(gaxis)
                gap = float(np.linalg.norm(d_perp))
                if gap > 5 * MM:
                    continue
                focus = seat - np.array([self.groove_depth, 0.0, 0.0])
                u = focus - q
                u -= gaxis * u.dot(gaxis)
                u /= np.linalg.norm(u)
                f = self.head_pull / 3 / (1 + (gap / self.head_reach) ** 2)
                push(model, data, fr.tool, w, hr @ u * f)
                push(model, data, fr.head, w, -(hr @ u) * f)
        elif self.balls is not None:
            # behind each coupling screw: each pulls its steel button head by its own gap
            _, tr = fr.pose(data, fr.tool)
            for b in self.balls:
                w = tp + tr @ b
                gap = max((hr.T @ (w - hp))[0] - b[0], 0.0)
                if gap < 5 * MM:
                    f = self.head_pull / 3 / (1 + (gap / self.head_reach) ** 2)
                    push(model, data, fr.tool, w, -hr[:, 0] * f)
                    push(model, data, fr.head, w, hr[:, 0] * f)
        else:
            gap = max(offset[0], 0.0)
            if gap < 5 * MM:
                f = self.head_pull / (1 + (gap / self.head_reach) ** 2)
                push(model, data, fr.tool, tp, -hr[:, 0] * f)
                push(model, data, fr.head, hp, hr[:, 0] * f)
        if self.kind == 'cuboid':
            self._cuboids(model, data, fr, tp)
            return
        # the tool's home in the holder: where a docked tool rests (Magnets.rest, set by the Sim)
        rel = tp - self.rest
        out = max(-rel[0], 0.0)
        if out < 12 * MM and abs(rel[1]) < 3 * MM:
            f = self.dock_pull / (1 + (out / self.dock_reach) ** 2)
            push(model, data, fr.tool, tp, [f, 0.0, 0.0])
        self.z_force = 0.0
        if self.z_k and out < self.z_onset and abs(rel[1]) < 3 * MM:
            ramp = min(1.0, (self.z_onset - out) / self.z_ramp)
            fz = -float(np.clip(self.z_k * rel[2], -self.z_cap, self.z_cap)) * ramp
            self.z_force = fz
            push(model, data, fr.tool, tp, [0.0, 0.0, fz])


    def _cuboids(self, model, data, fr, tp):
        from .cuboid import force_fast
        if self._holder_id is None:
            self._holder_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, 'holder')
        hp, hr = data.xpos[self._holder_id], data.xmat[self._holder_id].reshape(3, 3)
        _, tr = fr.pose(data, fr.tool)
        self.z_force = 0.0
        for tm, jt in self.cub_tool:
            w = tp + tr @ (tm + self.tool_shift)
            total = np.zeros(3)
            for hm, jh in self.cub_holder:
                rel = hr.T @ (w - (hp + hr @ hm))
                if abs(rel[0]) > 25 * MM or abs(rel[2]) > 30 * MM or abs(rel[1]) > 30 * MM:
                    continue
                f = force_fast(self.cub_h, self.cub_h, np.array([rel[0], rel[2], rel[1]]), jh * jt)
                total += hr @ np.array([f[0], f[2], f[1]])
            if total.any():
                push(model, data, fr.tool, w, total)
                self.z_force += total[2]


class Cradle:
    '''Measured 2026-12-07, not in the CAD: going home, a carried tool meets a resistance from 5.2 mm before home
    (41: -25 g at X171 to -165 g at X174.3, Z8.45), stronger the higher it rides (174: -84 / -124 / -165 / -177 g
    at Z7.85 / 8.15 / 8.45 / 8.75), none when it rides low (42 at Z8.05: +18..+32 g). It never pushes a released
    tool out and it keeps its load when the head stops: friction, from a squeeze that grows with depth (likely
    the side magnets pulling the tool onto a wall as they line up). A Dahl friction (it builds over a short
    slide, holds when the slide stops, unloads when it reverses), its limit depth x (k + k_z x height).'''

    def __init__(self, p, rest):
        d = p.dock
        self.onset = p.si('dock', 'cradle_onset_mm')
        self.k = p.si('dock', 'cradle_N_per_mm')                       # N/m of depth at the docked height
        self.k_z = d.cradle_per_mm_height * 1e6                        # N/m of depth per m of height
        self.cap = d.cradle_max_N
        self.sigma = 50e3                                              # N/m: builds within ~0.03 mm of slide
        self.rest = rest
        self.mode = d.__dict__.get('cradle_mode', 'friction_x')        # v2: friction_x (v1) | elastic_x | ceiling_z
        self.top = np.array([15.0, 0.0, 18.5]) * MM                    # the tool's top (tool frame)
        self.point = np.asarray(d.__dict__.get('cradle_point_mm', [0.0, 0.0, 0.0])) * MM    # where it acts
        self.lock = 0.0             # the key's clamp (N), set each step by the Sim (locked_x)
        self.by_command = self.mode == 'locked_x'
        self.sag = p.si('head', 'carried_sag_mm')
        self._carriage = None
        self.lock_ref = 0.5
        self.force = 0.0            # + resists going in (pushes the tool out)
        self._x = None

    def apply(self, model, data, fr: Frames):
        tp, tr = fr.pose(data, fr.tool)
        x, y, z = tp - self.rest
        depth = x + self.onset
        if depth <= 0 or abs(y) > 3 * MM or z < -3 * MM:
            self.force, self._x = 0.0, None
            return 0.0
        if self.by_command:
            # v2: how high the head was sent vs the carried Z (the bench's rides: by Z), not where the arms have
            # lifted the tool to (riding low, they carry it up to its rest: the tool's own height reads 0)
            if self._carriage is None:
                self._carriage = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, 'carriage')
            z = data.xpos[self._carriage][2] - self.rest[2] - self.sag
        limit = min(self.cap, max(0.0, depth * (self.k + self.k_z * z)))
        if self.mode == 'ceiling_z':
            # v2: a push down on the tool's top (bench trial C: 0.8 mm back off kept -103 g: elastic, not
            # friction; never ejects a released tool; more the higher it rides): a function of where it is
            self.force = limit
            push(model, data, fr.tool, tp + tr @ self.top, [0.0, 0.0, -limit])
            return limit
        if self.mode == 'elastic_x':
            self.force = limit
            push(model, data, fr.tool, tp, [-limit, 0.0, 0.0])
            return limit
        if self.mode == 'locked_x':
            # v2: elastic while the key holds the tool off the pose the holder wants (bench trial C: kept on a
            # 0.8 mm back off), gone once it lets go (a released tool stays home, never pushed out): the head's
            # grip is what strains it. Scaled by the key's clamp (the cam's force, last step).
            f = limit * min(1.0, self.lock / self.lock_ref)
            self.force = f
            push(model, data, fr.tool, tp + tr @ self.point, [-f, 0.0, 0.0])
            return f
        if self._x is not None:
            dx = x - self._x
            self.force += self.sigma * dx * (1 - (self.force / limit if limit > 1e-6 else 1.0) * np.sign(dx))
        self.force = float(np.clip(self.force, -limit, limit))
        self._x = x
        push(model, data, fr.tool, tp, [-self.force, 0.0, 0.0])
        return self.force


class HeadSpring:
    '''The head's height on its carriage, from the bench (2026-12-07): a carried tool (32 g) sags it 1.05 mm,
    and it springs back once the tool is released (the K pin then drags the slot's top: -64 g); pushed up by
    the K pin from below it resists ~3 N/mm (Z-0.6: +100..+180 g). Soft down to the sag, stiff past it and
    upward. A force on the head's z slide (its stiffness in the MJCF is 0).'''

    def __init__(self, p):
        h = p.head
        self.up = p.si('head', 'z_stiffness_N_per_mm')
        self.sag = h.carried_sag_mm * MM
        self.soft = p.si('tool', 'mass_g') * 9.81 / self.sag * 0.95     # reaches the sag under the tool alone
        self.damping = 2.0                                              # N s/m

    def force(self, dz, vz):
        '''dz: the head up from its empty rest (m) -> the spring's force on it, up positive (N).'''
        if dz >= 0:
            f = -self.up * dz
        elif dz >= -self.sag:
            f = -self.soft * dz
        else:
            f = self.soft * self.sag - self.up * (dz + self.sag)
        return f - self.damping * vz


class HolderSwitch:
    '''The holder's micro switch at the back wall: pressed from switch_on_before_mate before home, its plunger
    pushes the tool back toward the head.'''

    def __init__(self, p, rest):
        self.on_at = -p.si('dock', 'switch_on_before_mate_mm')
        self.k = p.si('dock', 'switch_spring_N_per_mm')
        self.rest = rest

    def apply(self, model, data, fr: Frames):
        tp, _ = fr.pose(data, fr.tool)
        pressed = (tp[0] - self.rest[0]) - self.on_at
        if pressed > 0 and abs(tp[1] - self.rest[1]) < 3 * MM:
            push(model, data, fr.tool, tp + [0.013, 0.0, -0.011], [-(0.03 + self.k * pressed), 0.0, 0.0])
