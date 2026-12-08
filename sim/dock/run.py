# One case through one dock flow: the simulator the flows (sequences.py) drive like Klipper.
#
#   sim = Sim(holder=HOLDERS[41], start='carried')      # the tool locked on the head, the head at X125
#   sim.g1(x=160, f=3000); sim.tare(); sim.g1(x=173.3, f=120); sim.k_unlock(); ...
#   sim.trace -> rows at 200 Hz; sim.state() -> where the tool is; outcome.judge(sim) -> the verdict
#
# Moves are Klipper's straight lines with a trapezoid speed (max_accel), from the last commanded position, in
# machine mm. The head follows them through its carriage; the cell, the holder's switch and K's switch read as
# the machine's do.
import json
from dataclasses import dataclass

import mujoco
import numpy as np

from .features import OUT
from .forces import Cam, CamGeo, Cradle, Frames, HeadSpring, HolderSwitch, KeyDrive, Magnets, Pogo
from .frames import HOLDERS, MM
from .model import Case, build
from .params import load

ACCEL = 3000.0          # mm/s2, printer.cfg max_accel
MAX_SPEED = 300.0       # mm/s
FRONT_X = 125.0         # where every dock path starts
RECORD_HZ = 200
KEY_ON_FLAT = np.radians(75.0)      # a carried start: the key on the plate's flat, then K_LOCK in the air
                                    #   (both macros end a pick so) leaves it where K stalls
K_SWITCH_WINDOW = np.radians(10.0)  # K's switch reads triggered within this of either rack end


class SimError(Exception):
    pass


@dataclass
class Row:
    t: float
    cmd: tuple              # machine X, Y, Z commanded
    grams: float            # the cell, from its last tare
    key_deg: float
    cam_N: float
    pogo_N: float
    motor_Nmm: float
    tool_home: tuple        # the tool's centre from its home in the holder (mm): x (+ = deeper), y, z
    tool_head: tuple        # the tool off its seat on the head (mm): x (+ = off), y, z
    tool_tilt_deg: float    # the tool's turn from the head's frame
    holder_switch: bool
    k_switch: bool
    dock_N: float           # contact force tool-holder
    head_N: float           # contact force tool-head (coupling, K pin)


class Sim:

    def __init__(self, params=None, holder=None, start='docked', case=None, features=None, truth=None):
        '''holder: the calibration the flow uses (saved numbers); truth: where that holder really is (default:
        the same). Their difference is a calibration error.'''
        self.p = params or load()
        self.features = features or json.loads((OUT / 'features.json').read_text())
        self.h = holder or HOLDERS[41]
        self.truth = truth or self.h
        self.case = case or Case(start=start)
        self.model, self.info = build(self.p, self.features, self.case)
        self.data = mujoco.MjData(self.model)
        self.dt = self.model.opt.timestep
        self.fr = Frames(self.model)
        self.cam = CamGeo(self.p, self.info) if self.p.card.get('sim', {}).get('cam', 'geo') == 'geo' \
            else Cam(self.p, self.info)
        self.drive = KeyDrive(self.p, self.info)
        self.pogo = Pogo(self.p, self.features)
        self.magnets = Magnets(self.p, balls=self.info['balls'], tool_shift=self.info['tool_shift'])
        if self.magnets.head_kind == 'groove':
            sh = self.features['coupling']['shanks']
            grooves = []
            for c in self.info['balls']:
                near = sorted(sh, key=lambda s: np.linalg.norm(np.cross(np.subtract(s['to'], s['from']),
                                                                       np.subtract(c, s['from'])))
                              / np.linalg.norm(np.subtract(s['to'], s['from'])))[:2]
                a = np.subtract(near[0]['to'], near[0]['from'])
                grooves.append((np.asarray(c, float), a / np.linalg.norm(a)))
            self.magnets.grooves = grooves
        self.spring = HeadSpring(self.p)
        self.per_z = self.p.card['cell']['per_z_N']
        self.per_x = self.p.card['cell']['per_x_N']
        self.k_x = self.p.si('head', 'x_stiffness_N_per_mm')
        self.switch_on = -self.p.si('dock', 'switch_on_before_mate_mm')
        joint = lambda n: self.model.joint(n)
        self.adr = {n: (joint(n).qposadr[0], joint(n).dofadr[0]) for n in ('cx', 'cy', 'cz', 'hz', 'hx', 'pitch', 'key')}
        self.tool_q = joint('tool').qposadr[0]
        self.tool_v = joint('tool').dofadr[0]
        holder = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, 'holder')
        self.dock_bodies = {b for b in range(self.model.nbody) if self.model.body_rootid[b] == holder}
        self.t = 0.0
        self.tare_g = 0.0
        self.trace = []
        self._next_record = 0.0
        self.events = []        # (t, what) the flow did, for the report
        self.k_log = []         # one row per K move: its peak torque, where the key went
        self.rest = rest_pose(self.p, self.features, self.case)
        self.magnets.rest = self.rest
        self.switch = HolderSwitch(self.p, self.rest)
        self.cradle = Cradle(self.p, self.rest)
        start = (FRONT_X, self.h.y, self.h.zc if self.case.start == 'carried' else self.h.z)
        self.cmd = np.array(start, float)
        self._place(start)
        self.settle(0.2)
        if self.case.start == 'carried':
            self.k_lock()
            self.events.clear()
            self.k_log.clear()
        self.settle(0.2)
        self.tare()
        self.trace.clear()
        self.t = 0.0
        self._next_record = 0.0

    # -- placing and stepping -------------------------------------------------------------------------------

    def _offset(self, xyz):
        '''Machine mm -> the carriage's offset: the holder's calibration is to the tool as it rests in it.'''
        return self.truth.head_offset(*xyz) + self.rest

    def _set_carriage(self, xyz, velocity=None):
        off = self._offset(xyz)
        self.data.ctrl[:3] = off

    def _place(self, xyz):
        off = self._offset(xyz)
        for i, n in enumerate(('cx', 'cy', 'cz')):
            self.data.qpos[self.adr[n][0]] = off[i]
        self.data.ctrl[:3] = off
        q = self.tool_q
        if self.case.start == 'carried':
            # the tool seated on the head, the key in its detent; the head's sag set as the tool would set it
            sag = -self.spring.sag
            self.data.qpos[self.adr['hz'][0]] = sag
            self.data.qpos[q:q + 3] = off + [0, 0, sag]
            self.data.qpos[self.adr['key'][0]] = KEY_ON_FLAT
        else:
            self.data.qpos[q:q + 3] = self.rest
            self.data.qpos[self.adr['key'][0]] = self.info['unlock_end']
        self.data.qpos[q + 3:q + 7] = [1, 0, 0, 0]
        mujoco.mj_forward(self.model, self.data)

    def _forces(self):
        d = self.data
        d.qfrc_applied[:] = 0.0
        hz_q, hz_v = self.adr['hz']
        d.qfrc_applied[hz_v] += self.spring.force(d.qpos[hz_q], d.qvel[hz_v])
        self.pogo.apply(self.model, d, self.fr)
        self.magnets.apply(self.model, d, self.fr)
        self.cradle.lock = self.cam.force
        self.cradle.apply(self.model, d, self.fr)
        self.switch.apply(self.model, d, self.fr)
        kq, kv = self.adr['key']
        theta, omega = d.qpos[kq], d.qvel[kv]
        tool_spin = d.qvel[self.tool_v + 3:self.tool_v + 6] @ d.xmat[self.fr.head].reshape(3, 3)[:, 0]
        self.cam_torque = self.cam.apply(self.model, d, self.fr, theta, omega - tool_spin) or 0.0
        self.motor = self.drive.torque(theta, omega, self.dt)
        d.qfrc_applied[kv] += self.motor

    def step(self):
        self._forces()
        mujoco.mj_step(self.model, self.data)
        self.t += self.dt
        if self.t >= self._next_record:
            self._next_record += 1.0 / RECORD_HZ
            self.trace.append(self.row())
        if self.data.warning[mujoco.mjtWarning.mjWARN_BADQACC].number:
            raise SimError(f'the simulation went unstable at t={self.t:.3f}')

    def settle(self, seconds):
        for _ in range(int(seconds / self.dt)):
            self.step()

    # -- what the machine does ----------------------------------------------------------------------------

    def g1(self, x=None, y=None, z=None, f=6000.0):
        '''A straight move to (x, y, z) machine mm at f mm/min, Klipper's trapezoid (no shaper).'''
        start = self.cmd.copy()
        end = np.array([start[0] if x is None else x, start[1] if y is None else y, start[2] if z is None else z])
        length = float(np.linalg.norm(end - start))
        if length < 1e-6:
            return
        v = min(f / 60.0, MAX_SPEED)
        t_acc = v / ACCEL
        d_acc = 0.5 * ACCEL * t_acc ** 2
        if 2 * d_acc > length:              # a triangle: never reaches v
            t_acc = np.sqrt(length / ACCEL)
            v = ACCEL * t_acc
            d_acc = length / 2
        t_flat = (length - 2 * d_acc) / v
        total = 2 * t_acc + t_flat
        direction = (end - start) / length
        t0 = self.t
        while self.t - t0 < total:
            s = self.t - t0
            if s < t_acc:
                along = 0.5 * ACCEL * s ** 2
            elif s < t_acc + t_flat:
                along = d_acc + v * (s - t_acc)
            else:
                r = total - s
                along = length - 0.5 * ACCEL * r ** 2
            self._set_carriage(start + direction * along)
            self.step()
        self._set_carriage(end)
        self.cmd = end

    def dwell(self, seconds):
        self.settle(seconds)

    def k_lock(self):
        self.k_move(+16)

    def k_unlock(self):
        self.k_move(-16)

    def k_move(self, units, speed=5.0):
        '''MANUAL_STEPPER axis_k MOVE by `units` (+ locks) at `speed` units/s, then ENABLE=0.'''
        kq, _ = self.adr['key']
        start = float(self.data.qpos[kq])
        self.drive.start(start, units, speed)
        self.events.append((self.t, f'K {units:+d}'))
        # v2, measured, not modelled (2026-12-07 kfree + bench): in its holder a locked tool's key opens only when
        # the holder's push-back reaches P* (stuck at -44 g, open at -66 g and more; riding low, none: stuck);
        # in free air it opens. The sim's holder doesn't load the key itself: this is the rule standing in.
        rule = None
        p_star = self.p.card['key'].get('holder_unlock_N', 0.0)
        before_g = self.grams()                 # the cell, as the bench read it (its tare: carried, free air)
        home, _, _ = self.tool_pose()
        touching = home[0] > -12.7 * MM and abs(home[1]) < 3 * MM      # its lip on the arms (41: X162.8 of 175.5)
        if units < 0 and p_star and touching and np.degrees(start) > 30.0:
            rule = 'open' if -before_g / 102.0 >= p_star else 'stuck'
            if rule == 'stuck':
                self.drive._stall = 0.0
                self.drive.off_friction_hold = True
        peak, load = 0.0, 0.0
        sign = 1 if units > 0 else -1
        while self.drive.running:
            self.step()
            peak = max(peak, abs(self.motor))
            load = max(load, -sign * self.cam_torque)       # the cam turning the key back against the move
        self.settle(0.1)
        # what this move took from K: its peak torque (N mm at the key), where the key went
        self.k_log.append({'units': units, 'peak_Nmm': round(peak * 1e3, 2), 'load_Nmm': round(load * 1e3, 2),
                           'from_deg': round(np.degrees(start), 1),
                           'to_deg': round(np.degrees(self.key_angle()), 1), 'k_switch': self.k_switch(),
                           'cell_before_g': round(before_g, 1), 'holder_rule': rule})

    def tare(self):
        self.tare_g = self.raw_grams()

    # -- what the machine reads -----------------------------------------------------------------------------

    def raw_grams(self):
        d = self.data
        hz_q, hz_v = self.adr['hz']
        hx_q, _ = self.adr['hx']
        f_z = self.spring.force(d.qpos[hz_q], 0.0)
        f_x = -self.k_x * d.qpos[hx_q]
        return -self.per_z * f_z - self.per_x * f_x

    def grams(self):
        return self.raw_grams() - self.tare_g

    def tool_pose(self):
        '''-> (from home in the holder, off its seat on the head, the turn off the head in deg), metres.'''
        home = self.data.xpos[self.fr.tool] - self.rest
        offset, rot = self.fr.tool_in_head(self.data)
        tilt = np.degrees(np.arccos(np.clip((np.trace(rot) - 1) / 2, -1, 1)))
        return home, offset, tilt

    def holder_switch(self):
        home, _, _ = self.tool_pose()
        return bool(home[0] >= self.switch_on and abs(home[1]) < 3 * MM and abs(home[2]) < 4 * MM)

    def key_angle(self):
        return float(self.data.qpos[self.adr['key'][0]])

    def k_switch(self):
        '''K's switch: triggered within its window of either rack end, open between (2026-12-07 evidence).'''
        a = self.key_angle()
        return bool(a < self.info['unlock_end'] + K_SWITCH_WINDOW or a > self.info['lock_end'] - K_SWITCH_WINDOW)

    def contact_forces(self):
        dock = head = 0.0
        f6 = np.zeros(6)
        tool = self.fr.tool
        for i in range(self.data.ncon):
            c = self.data.contact[i]
            b1 = self.model.geom_bodyid[c.geom1]
            b2 = self.model.geom_bodyid[c.geom2]
            if tool not in (b1, b2):
                continue
            mujoco.mj_contactForce(self.model, self.data, i, f6)
            other = b2 if b1 == tool else b1
            if other == 0 or other in self.dock_bodies:
                dock += abs(f6[0])
            else:
                head += abs(f6[0])
        return dock, head

    def row(self):
        home, offset, tilt = self.tool_pose()
        dock, head = self.contact_forces()
        return Row(round(self.t, 4), tuple(np.round(self.cmd, 3)), round(self.grams(), 2),
                   round(np.degrees(self.key_angle()), 2), round(self.cam.force, 3), round(self.pogo.force, 3),
                   round(getattr(self, 'motor', 0.0) * 1e3, 3), tuple(np.round(home / MM, 3)),
                   tuple(np.round(offset / MM, 3)), round(tilt, 3), self.holder_switch(), self.k_switch(),
                   round(dock, 3), round(head, 3))

    def state(self):
        '''Where the tool ended up: on the head (seated or hanging), home in the holder, or neither.'''
        home, offset, tilt = self.tool_pose()
        seated = np.linalg.norm(offset) < 0.4 * MM and tilt < 1.5
        on_head = np.linalg.norm(offset) < 3 * MM and tilt < 10
        in_holder = abs(home[0]) < 2.5 * MM and abs(home[1]) < 2 * MM and abs(home[2]) < 2 * MM
        fallen = home[2] < -15 * MM
        return {'seated': bool(seated), 'on_head': bool(on_head), 'in_holder': bool(in_holder),
                'fallen': bool(fallen), 'key_deg': round(np.degrees(self.key_angle()), 1),
                'tool_home_mm': np.round(home / MM, 2).tolist(), 'tool_head_mm': np.round(offset / MM, 2).tolist(),
                'tilt_deg': round(float(tilt), 2), 'cam_N': round(self.cam.force, 3)}


_REST = {}


def rest_pose(p, features, case):
    '''Where a docked tool rests in its holder (dock frame, m): dropped from 1.2 mm above, 1 mm out, the head
    far away, it settles on the arms' top chamfers (the cradle) and the magnets pull it home. The CAD's pose is
    ~1 mm low there (the th7 body was fitted onto the old one by its envelope), so this, not the CAD, is home.
    Cached per card.'''
    key = (repr(sorted((s, tuple(sorted(v.items()))) for s, v in p.card.items() if isinstance(v, dict))), case.tool_dy,
           case.tool_dz)
    if key in _REST:
        return _REST[key]
    model, info = build(p, features, Case(start='docked', tool_dy=case.tool_dy, tool_dz=case.tool_dz))
    data = mujoco.MjData(model)
    q = model.joint('tool').qposadr[0]
    data.qpos[q:q + 7] = [-1.0 * MM, 0.0, 1.2 * MM, 1, 0, 0, 0]
    data.qpos[model.joint('cx').qposadr[0]] = data.ctrl[0] = -60 * MM
    fr = Frames(model)
    # home is the geometry's (pulled in until something stops it): with the real magnets (cuboid) a repelling pair
    # would push a tool dropped 1 mm out away, so the settling uses the old pull law
    pl = p.but(dock__magnet_model='law') if p.card['dock'].get('magnet_model', 'law') != 'law' else p
    magnets = Magnets(pl, tool_shift=info['tool_shift'])
    magnets.rest = np.array([1.0 * MM, 0.0, 0.0])      # pulled in until something stops it
    for _ in range(int(0.8 / model.opt.timestep)):
        data.qfrc_applied[:] = 0.0
        magnets.apply(model, data, fr)
        mujoco.mj_step(model, data)
    _REST[key] = data.xpos[fr.tool].copy() - [0, 0, 0]
    return _REST[key]
