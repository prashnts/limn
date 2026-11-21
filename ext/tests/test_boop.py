import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from limn.boop import Boop  # noqa: E402


def taps(starts, rate=100, tap=(-34, -65, -44, -15), ring=(8, 16, 20, 12), end=2.0):
    '''Samples (t, g): a tap at each start, its rebound the other way right after (the moving gantry, 2026-11-21).'''
    shape = list(tap) + list(ring)
    out, t = [], 0.0
    while t < end:
        g = 0.0
        for s in starts:
            k = round((t - s) * rate)
            if 0 <= k < len(shape):
                g = shape[k]
        out.append((t, float(g)))
        t += 1 / rate
    return out


def boops(samples):
    b = Boop()
    return [round(t, 2) for t, g in samples if b.feed(t, g)]


def test_a_double_tap_with_its_rebounds_is_a_boop():
    assert len(boops(taps([0.6, 0.83]))) == 1
    assert len(boops(taps([0.6, 0.83], rate=25))) == 1


def test_a_burst_of_taps_is_a_boop_one_tap_is_none():
    # 2026-11-21: the user boops in bursts of 3-6 taps 0.35-0.55 s apart
    assert len(boops(taps([0.6, 1.05, 1.5, 1.95], end=3.5))) == 1
    assert boops(taps([0.6], end=2.5)) == []
    assert boops(taps([0.6, 1.6], end=3.0)) == []          # two singles, 1 s apart
