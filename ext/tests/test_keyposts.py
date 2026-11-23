# uv run python ext/tests/test_keyposts.py
from fakes import run_tests
from limn.keyposts import Posts, homing_action, sensed_state, survey_params, touch_report, LOCK, UNLOCK


def test_zones_and_heights():
    p = Posts()
    assert p.zone(3) == UNLOCK and p.zone(176.5) == LOCK and p.zone(88) is None
    assert p.z_max(176.5) == 7.7 and p.z_max(5) == 8.3 and p.z_max(100) == float('inf')


def test_moves_near_the_posts():
    p = Posts()
    assert p.move_error((125, 100, 9.2), (125, 150, 9.2)) is None          # travel between the zones
    assert p.move_error((125, 100, 9.2), (125, 176.5, 9.2))                # T4 at the old SAFE_Z
    assert p.move_error((125, 100, 7.4), (125, 176.5, 7.4)) is None        # T4 low
    assert p.move_error((125, 100, 8.0), (125, 176.5, 8.0))                # over the right's free 7.7
    assert p.move_error((0, 3, 7.0), (0, 3, 9.2))                          # rising at the tag reader
    assert p.move_error((125, 160, 9.2), (125, 176.5, 7.4))                # dives in: Z8.1 at Y166.5
    assert p.move_error((125, 100, 9.2), (125, 176.5, 7.4)) is None        # long enough: Z7.6 there
    assert p.move_error((125, 176.5, 7.4), (125, 160, 9.2))                # climbs out too early
    assert p.move_error((0, 170.3, 9.8), (0, 165.5, 9.8)) is None         # backs out level at the push Z
    assert p.move_error((0, 3, 9.8), (0, 13, 9.8)) is None                 # same, left post
    assert p.move_error((0, 265.5, 7.3), (0, 0, 7.3)) is None              # G28 Y, Z lowered first
    assert p.move_error((88, 176, -8.5), (88, 176, 7.0)) is None           # Z rising in the zone, low
    assert p.move_error((125, 170, 7.4), (125, 177, 7.4))                  # the base on the right screw
    assert p.move_error((125, 170, 9.8), (125, 176.9, 9.8))                # a push's end, outside a push


def test_k_only_low_next_to_a_post():
    p = Posts()
    assert p.k_error((125, 176.5, 7.4)) is None                           # T4's holder
    assert p.k_error((0, 3, 9.2)) and p.k_error((0, 100, 9.2)) is None


def test_the_unlock_push_from_homing():
    p = Posts()
    steps = p.plan(UNLOCK, (0.0, 0.0, 8.0))                               # where G28 leaves it
    assert steps[0] == ('move', 0.0, 0.0, 8.0, p.travel)
    assert steps[1][2:4] == (13.0, 8.0)                                   # out of the zone, low
    assert steps[2][2:4] == (13.0, 9.8)                                   # up there
    assert steps[3][2] == 11.0 and steps[4] == ('k', UNLOCK)
    end = steps[5]
    assert end[2:4] == (0.5, 9.8) and abs(end[4] - p.stroke / 3.2) < 1e-9       # the rack's pace
    assert steps[-1][2:4] == (13.0, 8.0)
    for a, b in zip(steps, steps[1:]):                                    # never up inside a zone
        if a[0] == b[0] == 'move' and p.zone(b[2]) and b[3] > a[3]:
            raise AssertionError((a, b))


def test_the_lock_push_from_mid_bed():
    p = Posts()
    steps = p.plan(LOCK, (60.0, 90.0, 9.2))
    assert steps[0][2:4] == (165.5, 9.2) and steps[1][2:4] == (165.5, 9.8)
    assert steps[2][2] == 167.8 and steps[3] == ('k', LOCK) and steps[4][2] == 176.9
    assert steps[-1][2:4] == (165.5, 7.7)


def test_pushes_refused_where_they_cannot_start():
    p = Posts()
    for pos in ((172.0, 50.0, 8.0), (0.0, 176.5, 9.2)):                   # in the dock; high in a zone
        try:
            p.plan(LOCK, pos)
        except ValueError:
            continue
        raise AssertionError(pos)


def test_config_and_its_order():
    p = Posts.from_config(lambda name, d: {'key_posts_free_z': '8.4, 7.7', 'key_posts_lock': '170, 176.5'}.get(name, d))
    assert (p.free_left, p.free_right) == (8.4, 7.7) and (p.lock_touch, p.lock_end) == (170.0, 176.5)
    assert p.z_max(5) == 8.4 and p.z_max(176.5) == 7.7
    assert Posts.from_config(lambda name, d: {'key_posts_free_z': '7.9'}.get(name, d)).free_right == 7.9
    try:
        Posts.from_config(lambda name, d: {'key_posts_zones': '9, 171'}.get(name, d))
    except ValueError:
        return
    raise AssertionError('a lock touch inside the free span passed')


def test_homing_leaves_k_known():
    assert homing_action(None, 0, True) == ('sense', UNLOCK)    # restart, every tool home: feel, then open
    assert homing_action(0, 0, True) == ('push', UNLOCK)        # locked empty head: open
    assert homing_action(1, 0, False) is None                   # open already
    assert homing_action(None, 0, False) == ('sense', LOCK)     # a tool may be on: feel on the lock post
    assert homing_action(None, 0, None) == ('sense', LOCK)      # holders unreadable: same
    assert homing_action(0, 0, False) is None                   # locked, maybe a tool: leave it
    assert homing_action(None, 43, True) == ('sense', LOCK)     # carried: the lock side only
    assert homing_action(0, 43, False) is None


def test_the_posts_say_where_the_rack_is():
    p = Posts()
    assert p.fraction(UNLOCK, 0.5) == 0 and p.fraction(UNLOCK, 10.5) == 1 and p.fraction(UNLOCK, 5.5) == 0.5
    assert p.fraction(LOCK, 168.3) == 0 and abs(p.fraction(LOCK, 168.3 + p.stroke / 2) - 0.5) < 1e-9
    assert p.k_units(UNLOCK, 0.25) == 4 and p.k_units(LOCK, 0.25) == 12
    assert sensed_state(UNLOCK, 0.02) == 1 and sensed_state(UNLOCK, 0.97) == 0 and sensed_state(UNLOCK, 0.4) == -1
    assert sensed_state(LOCK, None) == 0 and sensed_state(UNLOCK, None) == 1
    before, end, after = p.sense_plan(UNLOCK, (0.0, 0.0, 6.7))
    assert before[-1][2:4] == (13.0, 9.8) and end == 0.2 and after[-1][3] == 6.7
    before, end, after = p.sense_plan(LOCK, (60.0, 90.0, 9.2))
    assert before[-1][2:4] == (165.5, 9.8) and end == 176.9


def test_a_push_from_partway():
    p = Posts()
    steps = p.plan(UNLOCK, (0.0, 20.0, 7.0), f=0.4)                      # sensed 40% locked
    assert steps[2][2] == p.touch_y(UNLOCK, 0.4) + p.lead == 5.0
    assert steps[4][2] == 0.5 and abs(steps[4][4] - p.stroke / 3.2) < 1e-9
    try:
        Posts(stroke=10.0).plan(LOCK, (0.0, 90.0, 7.0), f=0.99)          # nothing left to push on this post
    except ValueError:
        pass
    else:
        raise AssertionError('a push past its end')


def test_the_check_says_the_config():
    free, push, lines = touch_report(UNLOCK, 8.6, 9.3, 10.0)
    assert (free, push) == (8.3, 9.3) and len(lines) == 1
    free, push, lines = touch_report(LOCK, 9.5, 9.3, 10.0, dock_z=7.4)
    assert push == 10.2 and 'over Z10' in lines[1]
    free, push, lines = touch_report(LOCK, 7.5, 9.3, 10.0, dock_z=7.4)
    assert 'raise the post 0.2' in lines[1]                                  # T4 would hit it
    assert touch_report(LOCK, None, 8.9, 10.0)[0] is None

def test_the_survey_says_the_numbers():
    # the 2026-11-23 survey of left v4 / right v3 (the open rack reached the left screw at Y0.05)
    m = {'clear_left': 7.2, 'clear_right': 7.0, 'push_z': 9.8, 'unlock_touch': 8.95, 'unlock_end': 0.05,
         'lock_touch': 170.0, 'lock_locked': None, 'base': None, 'flat_left': 8.4, 'flat_right': 9.2}
    v, lines = survey_params(m, Posts(), 177.0, (176.5, 7.4))
    assert v['stroke'] == 8.9 and v['left_y'] == 10.45 and v['right_y'] == 168.5
    assert v['free_left'] == 7.0 and v['free_right'] == 6.8 and v['lock_end'] == 176.9
    assert any('T4' in l for l in lines) and not any('lower the post' in l for l in lines)
    v, lines = survey_params(dict(m, unlock_end=None, flat_right=9.6), Posts(), 177.0, (176.5, 6.4))
    assert v['unlock_end'] == 0.3 and any('screw the left pusher out' in l for l in lines)
    assert any('right: the end face' in l for l in lines) and not any('T4 docks' in l for l in lines)
    p = Posts().apply({k: v[k] for k in v} | {'bogus': 1})
    assert p.free_right == 6.8 and p.stroke == 9.0


if __name__ == '__main__':
    run_tests(globals())
