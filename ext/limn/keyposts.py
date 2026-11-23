# Limn - the key posts: two screws on the gantry ends push the K rack, unlock at Y0, lock at Y177
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The rack's end sticks out of the toolchanger base: on the Y0 side when locked, on the Y177 side when
# unlocked. A BT2 screw head in its lane on each gantry end (cad/key-posts, v2 2026-11-22) pushes it back
# while K steps the same way (K is back-drivable: the post takes over when K stalls). Low the rack passes
# under both screws; high (push_z) its flat end face meets them. From the v105 sweep (model Z, +-0.7):
#   free up to Z8 everywhere (T4's holder at Y176.5 Z7.4 too), clean pushes from Z9.5 (left) / Z10 (right);
#   the locked rack meets the left screw from Y8, the unlocked one the right screw from Y169.3.
# So near the ends (the zones) Z stays at free_z or lower, except in a push; K moves there only low.
# Off unless [limn] key_posts: True. Numbers: the lab note limn/Tool system#Key posts.
from dataclasses import dataclass, fields

LOCK, UNLOCK = 'lock', 'unlock'
# From a first touch (the rack's top on the arm or screw, KEY_POSTS_CHECK) to its end face 0.5 on the
# screw: the stem is flat-topped to its end, 0.7 rounded (v105 slices, 2026-11-22; the 1.7 chamfer of the
# notes is the rack's wider part, not the stem the screws push).
CLEAN_ABOVE = {UNLOCK: 0.7, LOCK: 0.7}
MARGIN = 0.3            # free_z this much under the touch


@dataclass
class Posts:
    # v3 posts (cad/key-posts/key_posts_v3_fc.py, 2026-11-22): stroke 10, numbers from the fit
    left_y: float = 12.0        # zones: Y under left_y, over right_y
    right_y: float = 166.5
    free_left: float = 8.3      # the rack passes under the left / right arm up to here (Z homes to 8, T4 7.4)
    free_right: float = 7.7
    push_z: float = 9.8         # the rack's end face on the screws
    unlock_touch: float = 10.5  # Y where the locked rack meets the left screw
    unlock_end: float = 0.5     #   and the open one (the push ends there)
    lock_touch: float = 168.3   # Y where the open rack meets the right screw
    lock_end: float = 176.9     # the push's end: the base 0.3 from the screw at push_z, the rack ~1.3 short of
                                #   locked (K does the rest)
    low_y_max: float = 176.6    # under low_z the base meets the right screw's head from Y176.78 (T4: 176.5)
    low_z: float = 9.0
    k_move: float = 16.0        # K_LOCK's stroke (units) and speed (units/s): the rack's 10 mm
    k_speed: float = 5.0
    stroke: float = 9.0         # mm: the rack between K's ends (K's 10, 8.9 met on the posts 2026-11-23)
    lead: float = 0.5           # mm short of the touch the head waits before K starts
    travel: float = 20.0        # mm/s to and from the push
    x_max: float = 125.0        # pushes only out of the dock (the holders' approach X)

    @classmethod
    def from_config(cls, get):
        '''get(name, default) -> str: the [limn] options key_posts_*.'''
        def pair(name, a, b):
            v = [float(s) for s in str(get(name, f'{a}, {b}')).split(',')]
            return v[0], v[1]
        p = cls()
        p.left_y, p.right_y = pair('key_posts_zones', p.left_y, p.right_y)
        free = [float(s) for s in str(get('key_posts_free_z', '8.0')).split(',')]
        p.free_left, p.free_right = free[0], free[-1]
        p.push_z = float(get('key_posts_push_z', p.push_z))
        p.unlock_touch, p.unlock_end = pair('key_posts_unlock', p.unlock_touch, p.unlock_end)
        p.lock_touch, p.lock_end = pair('key_posts_lock', p.lock_touch, p.lock_end)
        p.check()
        return p

    def apply(self, values):
        '''Saved numbers (KEY_POSTS_SURVEY SAVE=1) over the config's: the known fields only, then the order.'''
        names = {f.name for f in fields(self)}
        for k, v in (values or {}).items():
            if k in names:
                setattr(self, k, float(v))
        self.check()
        return self

    def check(self):
        if not (self.unlock_end < self.unlock_touch < self.left_y < self.right_y < self.lock_touch < self.lock_end):
            raise ValueError("key_posts: needs unlock end < touch < left zone < right zone < lock touch < end")
        if not max(self.free_left, self.free_right) < self.push_z:
            raise ValueError("key_posts: free_z must be under push_z")

    def zone(self, y):
        '''LOCK / UNLOCK: the post that end (Y over right_y: the lock one), None: between.'''
        return UNLOCK if y < self.left_y else LOCK if y > self.right_y else None

    def free(self, kind):
        return self.free_left if kind == UNLOCK else self.free_right

    def z_max(self, y):
        kind = self.zone(y)
        return self.free(kind) if kind else float('inf')

    def move_error(self, start, end, eps=0.01):
        '''A move from start to end (x, y, z) that is in a zone above its free_z on the way, or past
        low_y_max low (the base on the right screw), else None.'''
        if end[1] > self.low_y_max + eps and end[2] < self.low_z:
            return (f"Y{end[1]:.2f} at Z{end[2]:.2f}: the head's base meets the right key post's screw past "
                    f"Y{self.low_y_max:g} under Z{self.low_z:g}")
        top = self.z_max(end[1])
        if end[2] > top + eps:
            return f"Y{end[1]:.1f} is next to a key post: Z{end[2]:.2f} there, {top:g} at most"
        for b, kind in ((self.left_y, UNLOCK), (self.right_y, LOCK)):
            (y0, z0), (y1, z1) = start[1:3], end[1:3]
            # leaving level or lower goes away from the post (back out after a restart at the push Z);
            # climbing out still lifts the rack into the arm
            leaving_flat = (y1 > b if kind == UNLOCK else y1 < b) and z1 <= z0 + eps
            if (y0 - b) * (y1 - b) < 0 and not leaving_flat:
                z = z0 + (z1 - z0) * (b - y0) / (y1 - y0)
                if z > self.free(kind) + eps:
                    return (f"the move enters a key post's zone (Y{b:g}) at Z{z:.2f}: {self.free(kind):g} "
                            f"at most there")
        return None

    def k_error(self, pos, eps=0.01):
        '''K moving with the head in a zone above its free_z (the rack would grind on a screw), else None.'''
        top = self.z_max(pos[1])
        if pos[2] > top + eps:
            return (f"K at Y{pos[1]:.1f} Z{pos[2]:.2f}: the rack is at a key post's height, Z{top:g} "
                    f"or lower here (or K_PUSH_LOCK / K_PUSH_UNLOCK)")
        return None

    def k_time(self):
        return self.k_move / self.k_speed

    def rack_speed(self):
        return self.stroke / self.k_time()

    def touch_y(self, kind, f):
        '''Head Y where a rack f locked (0 open .. 1 locked) meets the `kind` post.'''
        if kind == UNLOCK:
            return self.unlock_end + f * (self.unlock_touch - self.unlock_end)
        return self.lock_touch + f * self.stroke

    def fraction(self, kind, y):
        '''Where the rack met the `kind` post (head Y) -> how far locked it is, 0 open .. 1 locked.'''
        if kind == UNLOCK:
            return (y - self.unlock_end) / (self.unlock_touch - self.unlock_end)
        return (y - self.lock_touch) / self.stroke

    def k_units(self, kind, f):
        '''K's move (units) from a rack f locked to the `kind` end.'''
        return (1.0 - f) * self.k_move if kind == LOCK else f * self.k_move

    def sense_plan(self, kind, pos):
        '''Feeling where the rack is (KEY_POSTS_SENSE): to the stage, up to push_z, then the feel along Y to
        `end` (the caller's move, LIT stops it), back. -> (before, end, after).'''
        x, y, z = pos
        if x > self.x_max + 1e-6:
            raise ValueError(f"X{x:.1f}: out of the dock first (X{self.x_max:g} or less)")
        if z > self.z_max(y) + 0.01:
            raise ValueError(f"Y{y:.1f} Z{z:.2f}: next to a key post above Z{self.z_max(y):g}")
        stage = self.left_y + 1.0 if kind == UNLOCK else self.right_y - 1.0
        end = self.unlock_end - 0.3 if kind == UNLOCK else self.lock_end
        low = min(z, self.free(self.zone(y)) if self.zone(y) else z, self.free(kind))
        before = ([('move', x, y, low, self.travel)] if self.zone(y) else []) + [
            ('move', x, stage, low if self.zone(y) else z, self.travel * 3), ('move', x, stage, self.push_z, 5.0)]
        after = [('move', x, stage, self.push_z, self.travel), ('move', x, stage, low, 5.0)]
        return before, end, after

    def plan(self, kind, pos, f=None):
        '''The push from pos (x, y, z), the rack f locked (None: the whole stroke): [('move', x, y, z, speed) |
        ('k', kind)]. To the stage (out of the zone, at most free_z while in one), up to push_z, to `lead`
        before where the rack meets the post, K starts and the head follows to the end at the rack's own
        pace (it presses only if K lags), back to the stage, down.'''
        x, y, z = pos
        if x > self.x_max + 1e-6:
            raise ValueError(f"X{x:.1f}: out of the dock first (X{self.x_max:g} or less)")
        if z > self.z_max(y) + 0.01:
            raise ValueError(f"Y{y:.1f} Z{z:.2f}: next to a key post above Z{self.z_max(y):g}")
        if kind not in (LOCK, UNLOCK):
            raise ValueError(kind)
        f = (1.0 if kind == UNLOCK else 0.0) if f is None else min(1.0, max(0.0, f))
        if kind == UNLOCK:
            stage, start, end = self.left_y + 1.0, self.touch_y(UNLOCK, f) + self.lead, self.unlock_end
        else:
            stage, start, end = self.right_y - 1.0, self.touch_y(LOCK, f) - self.lead, self.lock_end
        if (end - start) * (1 if kind == LOCK else -1) <= 0:
            raise ValueError(f"the rack is past the push's end already ({f:.0%} locked)")
        low = min(z, self.free(self.zone(y)) if self.zone(y) else z, self.free(kind))
        steps = []
        if self.zone(y):
            steps.append(('move', x, y, low, self.travel))      # (it is already low there)
        steps.append(('move', x, stage, low if self.zone(y) else z, self.travel * 3))
        steps += [('move', x, stage, self.push_z, 5.0),
                  ('move', x, start, self.push_z, self.travel),
                  ('k', kind),
                  ('move', x, end, self.push_z, self.rack_speed()),
                  ('move', x, stage, self.push_z, self.travel),
                  ('move', x, stage, low, 5.0)]
        return steps


def homing_action(k, carried, all_home):
    '''After G28: what leaves K known. k: K_UNLOCKs since the last K_LOCK (None: unknown, 0: locked);
    carried: the tool saved as on (0: none); all_home: every holder has its tool (None: unreadable).
    -> None | ('push', kind) | ('sense', kind): feel where the rack is on that post first (an unknown K
    never strokes in full: into its end it stalls). The left post opens: only with the head surely empty;
    the right one locks: safe with a tool on.'''
    if carried:
        return None if k == 0 else ('sense', LOCK)
    if k is not None and k >= 1:
        return None                 # open: nothing hangs on (the pogos push a tool off)
    if all_home:
        return ('push', UNLOCK) if k == 0 else ('sense', UNLOCK)
    return None if k == 0 else ('sense', LOCK)


def sensed_state(kind, f, f_max=None):
    '''KEY_POSTS_SENSE's reading -> _K_STATE.unlocks: 1 open, 0 locked, -1 between. f: the rack's fraction
    locked; None: no touch up to the feel's end (the right post: f_max or more).'''
    if f is None:
        return 0 if kind == LOCK else 1     # right: locked as far as this post can tell; left: open
    if f <= 0.05:
        return 1
    if f >= 0.95:
        return 0
    return -1


# KEY_POSTS_CHECK: the rack's first touch on a screw, going up -> what it means for the config.
CHECK_Y = {UNLOCK: (20.0, 5.0), LOCK: (160.0, 172.0)}   # (out of the zone, in it: the rack under the screw)
CHECK_LOW = 7.0                                         # the way in, under both screws


def touch_report(kind, z, top, z_limit, dock_z=None):
    """The check's verdict: (free_z, push_z, [lines]). z: the touch's Z, None: none up to top."""
    side = 'left (unlock)' if kind == UNLOCK else 'right (lock)'
    if z is None:
        return None, None, [f"{side}: no touch up to Z{top:g}: the post sits high (lower it on its slots), "
                            f"or the cell didn't feel it (look while it rises)"]
    free, push = round(z - MARGIN, 2), round(z + CLEAN_ABOVE[kind], 2)
    lines = [f"{side}: touched at Z{z:.2f}: key_posts_free_z {free:g} here, a clean push from ~Z{push:g} "
             f"(model: +{CLEAN_ABOVE[kind]:g} to the flat face)"]
    if push > z_limit:
        lines.append(f"  the push needs Z{push:g}, over Z{z_limit:g}: lower the post {push - z_limit:.1f} "
                     f"(the free height drops with it)")
    if kind == LOCK and dock_z is not None and free < dock_z:
        lines.append(f"  free Z{free:g} is under T4's dock Z{dock_z:g}: raise the post {dock_z - free:.1f}")
    if kind == UNLOCK and free < 8.0:
        lines.append(f"  free Z{free:g} is under Z8 (where Z homes): G28 lowers Z before X/Y, fine; Z homes "
                     f"in place, so never park next to this post")
    return free, push, lines


# KEY_POSTS_SURVEY (2026-11-23): both posts felt, the numbers derived and (SAVE=1) saved over the config's.
SURVEY_KEYS = ('left_y', 'right_y', 'free_left', 'free_right', 'push_z', 'unlock_touch', 'unlock_end',
               'lock_touch', 'lock_end', 'low_y_max', 'stroke')
FREE_MARGIN = 0.2       # free_z under the highest Z the rack passed at (0.1 steps; homing repeats to 0.1)
ZONE_PAST = 1.5         # a zone starts this far past where the rack meets the screw
BITE_MIN = 0.3          # push_z at least this far over where the end face meets the screw flat
LOCK_SHORT = 0.3        # the lock push stops this far before what it met with K locked (the base or the rack)
BASE_MARGIN = 0.2       # low_y_max under where the base met the right screw


def survey_params(m, cfg, y_max, t4=None):
    """Measurements -> ({field: value}, [lines]). m: clear_left / clear_right (highest Z passed, K locked /
    open), unlock_touch (the locked rack at push_z), unlock_end (the open rack there, None: passed to Y0),
    lock_touch (the open rack on the right at push_z), lock_locked (K locked there toward the end: the base
    or the rack, None: clear), base (the base at T4's Z, None: clear), flat_left / flat_right (lowest Z of the
    flat end face), push_z. t4: (y, z) of holder 45."""
    lines = []
    stroke = cfg.stroke
    if m.get('unlock_end') is not None:
        stroke = round(m['unlock_touch'] - m['unlock_end'], 2)
        unlock_end = m['unlock_end']
    else:
        unlock_end = round(m['unlock_touch'] - stroke, 2)
        lines.append(f"left: the open rack passed to Y0 (stroke {stroke:g} from the config)")
        if unlock_end < 0.25:
            lines.append(f"  !! the unlock push would end at Y{unlock_end:g}: screw the left pusher out "
                         f"{0.3 - unlock_end:.1f} mm")
            unlock_end = 0.3
    lock_end = min(y_max - 0.1, m['lock_touch'] + stroke)
    if m.get('lock_locked') is not None:
        lock_end = min(lock_end, m['lock_locked'] - LOCK_SHORT)
    v = {'free_left': round(m['clear_left'] - FREE_MARGIN, 2), 'free_right': round(m['clear_right'] - FREE_MARGIN, 2),
         'push_z': m['push_z'], 'unlock_touch': m['unlock_touch'], 'unlock_end': unlock_end,
         'left_y': round(m['unlock_touch'] + ZONE_PAST, 2), 'lock_touch': m['lock_touch'],
         'right_y': round(m['lock_touch'] - ZONE_PAST, 2), 'lock_end': round(lock_end, 2),
         'low_y_max': round(m['base'] - BASE_MARGIN, 2) if m.get('base') is not None else y_max,
         'stroke': stroke}
    for side, flat in (('left', m.get('flat_left')), ('right', m.get('flat_right'))):
        if flat is not None and m['push_z'] - flat < BITE_MIN:
            lines.append(f"  !! {side}: the end face meets the screw flat only from Z{flat:g}: "
                         f"{m['push_z'] - flat:.1f} under push_z {m['push_z']:g}, lower the post")
    if t4 is not None:
        if v['free_right'] < t4[1]:
            lines.append(f"  !! T4 docks at Z{t4[1]:g}, over free_right {v['free_right']:g}: raise the right post "
                         f"or lower T4")
        if v['low_y_max'] < t4[0] + BASE_MARGIN:
            lines.append(f"  !! the base meets the right screw at Y{m['base']:g}, T4 docks at Y{t4[0]:g}: "
                         f"screw the right pusher in")
    if v['free_left'] < 8.0:
        lines.append(f"  free_left {v['free_left']:g} under Z8 (Z homes in place): never park next to the left post")
    p = Posts(**{k: getattr(cfg, k) for k in (f.name for f in fields(cfg))})
    try:
        p.apply(v)
    except ValueError as e:
        lines.append(f"  !! {e}")
    return v, lines
