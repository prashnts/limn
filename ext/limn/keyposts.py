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
from dataclasses import dataclass

LOCK, UNLOCK = 'lock', 'unlock'


@dataclass
class Posts:
    left_y: float = 9.0         # zones: Y under left_y, over right_y
    right_y: float = 168.0
    free_z: float = 8.0         # the rack passes under the screws up to here (Z homes to 8)
    push_z: float = 10.0        # the rack's flat face on the screws
    unlock_touch: float = 8.0   # Y where the locked rack meets the left screw
    unlock_end: float = 0.5     #   and the unlocked one (the push ends there)
    lock_touch: float = 169.3   # Y where the unlocked rack meets the right screw
    lock_end: float = 176.9     #   and the locked one
    k_move: float = 16.0        # K_LOCK's stroke (units) and speed (units/s)
    k_speed: float = 5.0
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
        p.free_z = float(get('key_posts_free_z', p.free_z))
        p.push_z = float(get('key_posts_push_z', p.push_z))
        p.unlock_touch, p.unlock_end = pair('key_posts_unlock', p.unlock_touch, p.unlock_end)
        p.lock_touch, p.lock_end = pair('key_posts_lock', p.lock_touch, p.lock_end)
        p.check()
        return p

    def check(self):
        if not (self.unlock_end < self.unlock_touch < self.left_y < self.right_y < self.lock_touch < self.lock_end):
            raise ValueError("key_posts: needs unlock end < touch < left zone < right zone < lock touch < end")
        if not self.free_z < self.push_z:
            raise ValueError("key_posts: free_z must be under push_z")

    def zone(self, y):
        '''LOCK / UNLOCK: the post that end (Y over right_y: the lock one), None: between.'''
        return UNLOCK if y < self.left_y else LOCK if y > self.right_y else None

    def z_max(self, y):
        return self.free_z if self.zone(y) else float('inf')

    def move_error(self, start, end, eps=0.01):
        '''A move from start to end (x, y, z) that is in a zone above free_z on the way, else None.'''
        lim = self.free_z + eps
        if self.zone(end[1]) and end[2] > lim:
            return f"Y{end[1]:.1f} is next to a key post: Z{end[2]:.2f} there, {self.free_z:g} at most"
        for b in (self.left_y, self.right_y):
            (y0, z0), (y1, z1) = start[1:3], end[1:3]
            if (y0 - b) * (y1 - b) < 0:
                z = z0 + (z1 - z0) * (b - y0) / (y1 - y0)
                if z > lim:
                    return f"the move enters a key post's zone (Y{b:g}) at Z{z:.2f}: {self.free_z:g} at most there"
        return None

    def k_error(self, pos, eps=0.01):
        '''K moving with the head in a zone above free_z (the rack would grind on a screw), else None.'''
        if self.zone(pos[1]) and pos[2] > self.free_z + eps:
            return (f"K at Y{pos[1]:.1f} Z{pos[2]:.2f}: the rack is at a key post's height, Z{self.free_z:g} "
                    f"or lower here (or K_PUSH_LOCK / K_PUSH_UNLOCK)")
        return None

    def k_time(self):
        return self.k_move / self.k_speed

    def plan(self, kind, pos):
        '''The push from pos (x, y, z): [('move', x, y, z, speed) | ('k', kind)]. To the stage (out of the
        zone, at most free_z while in one), up to push_z, to `lead` before the touch, K starts and the head
        follows to the end at the rack's own pace (it presses only if K lags), back to the stage, down.'''
        x, y, z = pos
        if x > self.x_max + 1e-6:
            raise ValueError(f"X{x:.1f}: out of the dock first (X{self.x_max:g} or less)")
        if self.zone(y) and z > self.free_z + 0.01:
            raise ValueError(f"Y{y:.1f} Z{z:.2f}: next to a key post above Z{self.free_z:g}")
        if kind == UNLOCK:
            stage, start, end = self.left_y + 1.0, self.unlock_touch + self.lead, self.unlock_end
        elif kind == LOCK:
            stage, start, end = self.right_y - 1.0, self.lock_touch - self.lead, self.lock_end
        else:
            raise ValueError(kind)
        low = min(z, self.free_z)
        steps = []
        if self.zone(y):
            steps.append(('move', x, y, low, self.travel))      # (it is already low there)
        steps.append(('move', x, stage, low if self.zone(y) else z, self.travel * 3))
        steps += [('move', x, stage, self.push_z, 5.0),
                  ('move', x, start, self.push_z, self.travel),
                  ('k', kind),
                  ('move', x, end, self.push_z, abs(end - start) / self.k_time()),
                  ('move', x, stage, self.push_z, self.travel),
                  ('move', x, stage, low, 5.0)]
        return steps


def homing_push(k, carried, all_home):
    '''After G28: which push leaves K known. k: K_UNLOCKs since the last K_LOCK (None: unknown, 0: locked);
    carried: the tool saved as on (0: none); all_home: every holder has its tool (None: unreadable).
    Locking is always safe (a tool on stays on); unlocking only with the head surely empty.'''
    if carried:
        return LOCK if k != 0 else None
    if k is not None and k >= 1:
        return None                 # unlocked: nothing hangs on (the pogos push a tool off)
    if all_home:
        return UNLOCK               # every tool home: the head is empty, open the key
    return LOCK if k is None else None
