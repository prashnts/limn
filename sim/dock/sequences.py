# The dock flows, written as the machine runs them, against the Sim's G-code-like interface. Each takes the
# sim and its holder and returns what it did and saw (a dict); outcome.judge() says how it ended.
#
#   old_macro   _DOCK_TOOL as of 709170e (2026-11-05), before the ext: the user's ~100 % flow
#   macro       _DOCK_TOOL_MACRO as of a0f93d3 (2026-12-06): returns at the carried Z, the key open 4.2 mm
#               before the seat
#   ext         docking.py TOOL_PICK / TOOL_RETURN (2026-11-08..12-06): guarded steps, unlock 4.2 mm out
#   proposed    this sim's: smooth moves, the holder's switch leads a return, K's switch checked after every K
#               move, a ladder (back off, lift) when the key stays shut, the sag dropped before backing out
#
# Speeds as the macros write them (mm/min). Holder numbers: sim.h (lock_x, y, z, zc).
TRAVEL_Z = 9.2
FRONT_X = 125.0


def _to_front(sim, z):
    sim.g1(z=TRAVEL_Z, f=600)
    sim.g1(x=FRONT_X, y=sim.h.y, f=5500)
    sim.g1(z=z, f=600)


# -- the old macro (709170e) ------------------------------------------------------------------------------

def old_macro(sim, act):
    h = sim.h
    dx = h.lock_x - FRONT_X
    _to_front(sim, h.z)                     # picks and returns at the pick Z
    if act == 'pick':
        sim.k_unlock()
    sim.g1(x=FRONT_X + dx / 2, f=5500)
    sim.g1(x=h.lock_x, f=2500)
    if act == 'pick':
        # the nudge, then K_LOCK_UNLOCK_LOCK (10 units in, 8 back, 16 in, at 10 units/s)
        x, y, z = sim.cmd
        sim.g1(x=x - 0.5, y=y - 0.5, z=z + 0.5, f=1500)
        sim.g1(x=x, y=y, f=1500)
        sim.g1(z=z, f=1500)
        sim.k_move(+10, speed=10)
        sim.k_move(-8, speed=10)
        sim.k_move(+16, speed=10)
    else:
        sim.k_unlock()
    sim.g1(x=FRONT_X, f=2000)
    if act == 'pick':
        sim.k_lock()                        # out of the holder: tighten only
    return {'k_switch': sim.k_switch()}


# -- today's macro (a0f93d3) ------------------------------------------------------------------------------

def macro(sim, act, push=0.3, unlock_at=4.2):
    h = sim.h
    dx = h.lock_x - FRONT_X
    _to_front(sim, h.z if act == 'pick' else h.zc)
    if act == 'pick':
        sim.k_unlock()
    sim.g1(x=FRONT_X + dx / 2, f=5500)
    if act == 'pick':
        sim.g1(x=h.lock_x, f=2500)
        x, y, z = sim.cmd
        sim.g1(x=x - 0.5, y=y - 0.5, z=z + 0.5, f=1500)
        sim.g1(x=x, y=y, f=1500)
        sim.g1(z=z, f=1500)
        sim.g1(x=h.lock_x + push, f=1500)
        sim.k_lock()
        sim.g1(x=h.lock_x, f=1500)
    else:
        sim.g1(x=h.lock_x - unlock_at, f=2500)
        sim.k_unlock()
        sim.g1(x=h.lock_x, f=2500)
    sim.g1(x=FRONT_X, f=2000)
    if act == 'pick':
        sim.k_lock()
    return {'k_switch': sim.k_switch()}


# -- the ext (docking.py, as configured 2026-12-06) -------------------------------------------------------

def _crawl(sim, x_to, step, guard, until=None):
    '''docking.py's guarded steps: a move, a stop, a read.'''
    rows = []
    x = sim.cmd[0]
    while x < x_to - 1e-6:
        x = round(min(x_to, x + step), 3)
        sim.g1(x=x, f=600)                  # CRAWL 10 mm/s
        sim.dwell(0.09)                     # SETTLE + SAMPLE
        rows.append((x, sim.grams(), sim.holder_switch()))
        if abs(rows[-1][1]) > guard:
            return rows, 'guard'
        if until and until(rows):
            return rows, 'until'
    return rows, 'end'


def ext(sim, act, unlock_at=4.2):
    h = sim.h
    _to_front(sim, h.z if act == 'pick' else h.zc)
    if act == 'pick':
        sim.k_unlock()
        sim.g1(x=h.lock_x - 3.0, f=2400)
        sim.tare()
        rows, end = _crawl(sim, h.lock_x - 0.5, 0.5, 90.0)
        if end == 'end':
            rows2, end = _crawl(sim, h.lock_x, 0.5, 160.0)
            rows += rows2
        if end == 'guard':
            sim.g1(x=FRONT_X, f=2400)
            return {'stopped': 'guard', 'rows': rows}
        x, y, z = sim.cmd
        for ddx, ddy, ddz in ((-0.5, -0.5, 0.5), (0.5, 0.5, 0.0), (0.0, 0.0, -0.5)):
            sim.g1(x=sim.cmd[0] + ddx, y=sim.cmd[1] + ddy, z=sim.cmd[2] + ddz, f=1500)
        sim.g1(x=h.lock_x + 0.3, f=1500)
        sim.k_lock()
        sim.g1(x=h.lock_x, f=600)
        sim.g1(x=FRONT_X, f=2400)
        sim.k_lock()                        # lock 2 in the air (a passive tool)
        return {'rows': rows, 'k_switch': sim.k_switch()}
    # put_back: checks at 5 and 4.2 (the unlock) and 1.5 mm out, a crawl to the switch, on to the seat
    sim.dwell(0.2)
    sim.tare()
    sim.g1(x=h.lock_x - 10.0, f=2400)
    rows, unlocked = [], False
    for back in (5.0, unlock_at, 1.5):
        sim.g1(x=h.lock_x - back, f=600)
        sim.dwell(0.09)
        rows.append((sim.cmd[0], sim.grams(), sim.holder_switch()))
        if abs(rows[-1][1]) > 250:
            sim.g1(x=FRONT_X, f=2400)
            return {'stopped': 'check', 'rows': rows}
        if back == unlock_at:
            for _ in range(2):
                sim.k_unlock()
            unlocked = True
        if rows[-1][2]:
            break
    if not rows[-1][2]:
        more, end = _crawl(sim, h.lock_x + 1.0, 0.25, 250.0, until=lambda r: r[-1][2])
        rows += more
    if rows[-1][2]:
        more, _ = _crawl(sim, h.lock_x, 0.5, 250.0, until=lambda r: abs(r[-1][1]) > 150)
        rows += more
    sim.g1(x=FRONT_X, f=2400)
    return {'rows': rows, 'k_switch': sim.k_switch()}


# -- proposed ---------------------------------------------------------------------------------------------

LADDER = (('unlock', 0.0, 0.0), ('back', 0.3, 0.0), ('lift', 0.3, 0.5), ('both', 0.6, 0.8))


def proposed(sim, act, push=0.3, boop=0.2, switch_before_mate=2.2, out_check=3.0, lock2=False):
    '''Pick: smooth in, the plates mated + push, K_LOCK; K's switch must read open (stopped on a tool: a key
    that ran to its end found nothing). Return: at the carried Z, smooth in to the holder's switch (its X known
    per holder) + boop, checked; K_UNLOCK; K's switch says if the key reached its end; if not, the ladder (each
    rung frees the cam of the load the holder puts on it); open: down to the pick Z (the head drops its sag), out
    a few mm slowly, the switch must still read the tool; then out.'''
    h = sim.h
    log = {'rungs': []}
    if act == 'pick':
        _to_front(sim, h.z)
        sim.k_unlock()
        sim.g1(x=h.lock_x - 6.0, f=5500)
        sim.g1(x=h.lock_x + push, f=600)
        sim.k_lock()
        log['locked_on_tool'] = not sim.k_switch()
        sim.g1(x=h.lock_x, f=600)
        sim.g1(x=h.lock_x - 6.0, f=600)
        sim.g1(x=FRONT_X, f=3000)
        if lock2:                       # 2026-12-08: the ext's second K_LOCK in free air (no pogo tools)
            sim.k_lock()
            log['lock2_on_tool'] = not sim.k_switch()
        return log
    _to_front(sim, h.zc)
    switch_x = h.lock_x - switch_before_mate
    sim.g1(x=switch_x - 6.0, f=5500)
    sim.g1(x=switch_x + boop, f=600)
    sim.dwell(0.4)
    x = switch_x + boop
    while not sim.holder_switch() and x < h.lock_x + 0.5:
        x += 0.1
        sim.g1(x=x, f=600)
        sim.dwell(0.4)
    log['switch'] = sim.holder_switch()
    opened = False
    for rung, back, lift in LADDER:
        sim.g1(x=x - back, z=h.zc + lift, f=120)
        sim.k_unlock()
        opened = sim.k_switch()
        log['rungs'].append(rung)
        if opened:
            break
    log['opened'] = opened
    if not opened:
        return log                          # the tool stays in, locked: the head stays (a hand)
    sim.g1(z=h.z, f=120)
    sim.g1(x=sim.cmd[0] - out_check, f=600)
    sim.dwell(0.4)
    log['stayed'] = sim.holder_switch()
    if not log['stayed']:
        sim.g1(x=x, f=600)                  # it came along: back in, the key as it is
        return log
    sim.g1(x=FRONT_X, f=3000)
    return log


# -- the bench's switch-led unlock trials (notebooks/dock-sim-20261207/bench.py unlock) -------------------

def bench_unlock(sim, act, back=0.0, boop=0.2, after_z=None):
    '''Trial A-D: carried at the carried Z to the switch (+boop), back off, K_UNLOCK, down to the pick Z, out
    2.5 mm: did the tool stay?'''
    h = sim.h
    _to_front(sim, h.zc)
    switch_x = h.lock_x - 2.2
    sim.g1(x=switch_x - 6.0, f=5500)
    sim.g1(x=switch_x + boop, f=600)
    if back:
        sim.g1(x=switch_x + boop - back, f=120)
    sim.dwell(0.3)
    before_g = round(sim.grams(), 1)
    sim.k_unlock()
    opened = sim.k_switch()
    sim.g1(z=h.z if after_z is None else after_z, f=120)
    sim.g1(x=sim.cmd[0] - 2.5, f=60)
    stayed = sim.holder_switch()
    if stayed:
        sim.g1(x=FRONT_X, f=3000)
    return {'opened': opened, 'stayed': stayed, 'before_g': before_g}


# -- probes for the atlas ----------------------------------------------------------------------------------

def unlock_probe(sim, act, at=0.2, dz=0.0, settle=0.4):
    '''A carried tool in at the carried Z + dz to `at` mm past where the switch closes (negative: before it), one
    K_UNLOCK there, down to the pick Z, out 2.5 mm: K's effort, where the key went, did the tool stay.'''
    h = sim.h
    _to_front(sim, h.zc + dz)
    switch_x = h.lock_x - 2.2
    sim.g1(x=switch_x - 6.0, f=5500)
    sim.g1(x=switch_x + at, f=600)
    sim.dwell(settle)
    sim.k_unlock()
    effort = sim.k_log[-1]
    sim.g1(z=h.z, f=120)
    sim.g1(x=sim.cmd[0] - 2.5, f=60)
    return {'load_Nmm': effort['load_Nmm'], 'key_to': effort['to_deg'], 'stayed': sim.holder_switch()}


def carry_probe(sim, act, moves=6, f=12000):
    '''A pick (today's macro), then fast moves over the bed at max_accel: does the tool stay seated?'''
    macro(sim, 'pick')
    lock = sim.k_log[-2] if len(sim.k_log) >= 2 else {}
    sim.g1(z=9.2, f=600)
    for i in range(moves):
        sim.g1(x=60.0 + (30 if i % 2 else 0), y=90.0 + (40 if i % 2 else -40), f=f)
    return {'lock_load_Nmm': lock.get('load_Nmm'), 'key_after_lock': lock.get('to_deg')}


def relock(sim, act, moves=2, f=12000):
    '''The user's observation (2026-12-07): a short pick leaves the tool hanging tilted on a part-turned key; back
    at the holder, K locks it after all, most of the time. A short pick (today's macro), a carry, then in again
    to the saved lock X at the pick Z and K_LOCK: did the key reach its detent, is the tool square?'''
    h = sim.h
    macro(sim, 'pick')
    first = sim.k_log[-2] if len(sim.k_log) >= 2 else {}
    sim.g1(z=TRAVEL_Z, f=600)
    for i in range(moves):
        sim.g1(x=60.0 + (30 if i % 2 else 0), y=90.0 + (40 if i % 2 else -40), f=f)
    _, _, tilt_out = sim.tool_pose()
    _to_front(sim, h.z)
    sim.g1(x=FRONT_X + (h.lock_x - FRONT_X) / 2, f=5500)
    sim.g1(x=h.lock_x, f=2500)
    sim.k_lock()
    again = sim.k_log[-1]
    sim.g1(x=FRONT_X, f=2000)
    return {'key_after_pick': first.get('to_deg'), 'tilt_carried_deg': round(float(tilt_out), 2),
            'key_after_relock': again.get('to_deg'), 'k_switch_after_relock': again.get('k_switch'),
            'relock_peak_Nmm': again.get('peak_Nmm')}


def open_first(sim, act, guarded=True):
    '''The ext's return with return_open 'approach' (12-06): the key opened at the approach point, the tool held
    only by the head's magnets, then in through the guarded steps (move, stop, read) to the switch.'''
    h = sim.h
    _to_front(sim, h.zc)
    sim.k_unlock()
    sim.g1(x=h.lock_x - 10.0, f=2400)
    x = sim.cmd[0]
    while x < h.lock_x - 2.0:
        x = round(x + (0.5 if guarded else 8.0), 3)
        sim.g1(x=x, f=600 if guarded else 2400)
        if guarded:
            sim.dwell(0.09)
    sim.g1(x=h.lock_x, f=600)
    sim.g1(x=FRONT_X, f=2400)
    return {}


def free_air(sim, act):
    '''2026-12-07 kfree (holder 42, th7): a carried, locked tool in free air (X125, over the bed): K_UNLOCK, then
    K_LOCK. Machine: the key opened (K's switch triggered), the tool stayed on the head (magnets + slots), and
    K_LOCK took it again, stopping on it (switch open), twice.'''
    sim.g1(z=TRAVEL_Z, f=600)
    sim.dwell(0.3)
    sim.k_unlock()
    sim.dwell(1.0)
    st = sim.state()
    log = {'opened': sim.k_switch(), 'on_head': st['on_head'], 'fallen': st['fallen'],
           'open_gap_mm': st['tool_head_mm'][0], 'key_open': st['key_deg']}
    sim.k_lock()
    sim.dwell(1.0)
    st = sim.state()
    log.update(relocked_mid=not sim.k_switch(), seated=st['seated'], key_relock=st['key_deg'])
    return log


def force_led(sim, act, g=-90.0, boop_max=2.4, step=0.1):
    '''Return led by the cell (this sim, 2026-12-07 kfree: K opened where the push-back read -66..-92 g, stayed
    shut at -44): carried at the carried Z, in to the switch, then on in steps until the cell reads `g` (or
    boop_max past the switch), K_UNLOCK there; K's switch checked; down to the pick Z, out.'''
    h = sim.h
    _to_front(sim, h.zc)
    sim.g1(z=h.zc, f=600)
    sim.g1(x=FRONT_X, f=3000)
    sim.dwell(0.2)
    sim.tare()
    switch_x = h.lock_x - 2.2
    sim.g1(x=switch_x - 6.0, f=5500)
    sim.g1(x=switch_x - 1.0, f=600)
    x = switch_x - 1.0
    while x < switch_x + boop_max and not (sim.holder_switch() and sim.grams() <= g):
        x = round(x + step, 3)
        sim.g1(x=x, f=120)
        sim.dwell(0.1)
    log = {'unlock_x_past_switch': round(x - switch_x, 2), 'unlock_g': round(sim.grams(), 1),
           'switch': sim.holder_switch()}
    sim.k_unlock()
    log['opened'] = sim.k_switch()
    if not log['opened']:
        return log
    sim.g1(z=h.z, f=120)
    sim.g1(x=sim.cmd[0] - 3.0, f=600)
    sim.dwell(0.4)
    log['stayed'] = sim.holder_switch()
    log['out_g'] = round(sim.grams(), 1)
    if log['stayed']:
        sim.g1(x=FRONT_X, f=3000)
    return log


def open_near(sim, act, before=14.0, into='switch', boop=0.2, z='zc', drop_z=True):
    '''The user's motion (2026-12-07): open the key in free air just in front of the holder, where a fall is
    short (`before` mm before the mate: the lip meets the arms ~12.7 before it), then in with the open tool held
    by the head's magnets and slots, to the switch (+boop) or the mate; the holder's magnets take it; down to the
    pick Z; out. drop_z=False: straight out at the carried Z (the user's flow, 2026-12-08 live: "as I imagine it").'''
    h = sim.h
    zz = h.zc if z == 'zc' else h.z
    _to_front(sim, zz)
    sim.g1(x=h.lock_x - before - 6.0, f=5500)
    sim.g1(x=h.lock_x - before, f=1200)
    sim.dwell(0.2)
    sim.tare()
    sim.k_unlock()
    st = sim.state()
    log = {'opened': sim.k_switch(), 'open_gap_mm': st['tool_head_mm'][0], 'fallen_at_open': st['fallen']}
    if st['fallen']:
        return log
    target = h.lock_x - 2.2 + boop if into == 'switch' else h.lock_x
    sim.g1(x=target - 2.0, f=1200)
    sim.g1(x=target, f=600)
    sim.dwell(0.4)
    log['switch'] = sim.holder_switch()
    log['in_g'] = round(sim.grams(), 1)
    if drop_z:
        sim.g1(z=h.z, f=120)
    sim.g1(x=sim.cmd[0] - 3.0, f=600 if drop_z else 120)
    sim.dwell(0.4)
    log['stayed'] = sim.holder_switch()
    log['out_g'] = round(sim.grams(), 1)
    sim.g1(x=FRONT_X, f=3000)
    return log


FLOWS = {'old_macro': old_macro, 'macro': macro, 'ext': ext, 'proposed': proposed, 'bench_unlock': bench_unlock,
         'unlock_probe': unlock_probe, 'carry_probe': carry_probe, 'relock': relock,
         'open_first': open_first, 'free_air': free_air, 'force_led': force_led, 'open_near': open_near}
