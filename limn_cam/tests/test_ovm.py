# The OVM6946's frames put together (limn_cam/ovm.py), on a sensor made up as the datasheet draws it
import numpy as np
import pytest

from limn_cam import ovm


def sensor(frame_lines=924, step=102, clk=12, extra=1.05, seed=2, lo=1.0, hi=1.8):
    '''The OVM6946 as the datasheet draws it, its clock 2x VCLK (`clk` ADC cycles), read every `step`
    ADC cycles from a random start: -> (8-bit samples, the picture in volts, one value a clock).'''
    rng = np.random.default_rng(seed)
    clk //= 2
    line = ovm.LINE_CLK * clk
    marks = np.array([92] + [30] * 20 + [11, 6, 17, 6] * frame_lines)[:frame_lines]
    pic = rng.uniform(lo, hi, (frame_lines, ovm.LINE_CLK - ovm.HEAD_CLK))
    n = int(frame_lines * line / clk * extra)       # one sample per slot, ~step/6 frames long
    t = np.arange(n, dtype=np.int64) * step + rng.integers(0, frame_lines * line)
    ln, c = t // line % frame_lines, t % line
    v = np.full(n, 1.0)
    data = c // clk >= ovm.HEAD_CLK
    v[data] = pic[ln[data], c[data] // clk - ovm.HEAD_CLK]
    v[c // clk < marks[ln]] = 0.3           # the frame's first line: marker past the data start
    return np.round(v / 3.3 * 255).astype(np.uint8), pic


def test_equivalent():
    x, pic = sensor()
    out = ovm.equivalent(x, 102)
    assert out['frame_lines'] == 924
    assert out['picture'].shape == (231, ovm.LINE_CLK - ovm.HEAD_CLK)
    assert out['filled'] > 0.6
    assert abs(ovm.to_volts(out['mark'], 8) - 0.3) < 0.02
    assert abs(ovm.to_volts(out['black'], 8) - 1.0) < 0.02
    got = ovm.to_volts(out['data'], 8)
    have = ~np.isnan(got)
    ok = have.copy()
    ok[0, :ovm.START_CLK - ovm.HEAD_CLK] = False      # under the long marker
    assert np.max(np.abs(got[ok] - pic[ok])) < 0.01         # 8 bits: 13 mV steps


def test_equivalent_fine_step():
    x, _ = sensor(step=101)
    assert ovm.equivalent(x, 101)['frame_lines'] == 924


def test_equivalent_white_paper():
    '''A bright picture (white paper, LEDs) still finds its frame: the line's median well over black
    took the marker threshold above black once, and every line looked like a frame start.'''
    x, _ = sensor(lo=2.0, hi=2.4)
    assert ovm.equivalent(x, 102)['frame_lines'] == 924


def test_data_png(tmp_path):
    x, _ = sensor(extra=0.2)
    out = ovm.equivalent(x, 102, frame_lines=924)
    ovm.save_img(out['data'], tmp_path / 'd.png')
    assert (tmp_path / 'd.png').exists()


def readback_frame(regs, start=94):
    '''A frame in volts with the read-back stream: 00 A6 REG0..7 from `start` on line 0, on through
    lines 1 and 2; a 1 at 1.77 V for its cell, a 0 at black (as measured 2026-11-27).'''
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    flat = f.reshape(-1)
    bits = '00' + ''.join('{:08b}'.format(v) for v in [0xA6] + regs)
    for k, b in enumerate(bits):
        if b == '1':
            flat[start + 8 * k:start + 8 * k + 8] = 1.77
    return f


@pytest.mark.parametrize('start', [92, 95, 98, 99, 101])
def test_read_regs(start):
    regs = [0x01, 0x80, 0x10, 0x23, 0x89, 0x01, 0x00, 0xFF]
    assert ovm.read_regs(readback_frame(regs, start)) == regs


def test_read_regs_none():
    assert ovm.read_regs(np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)) is None


def test_payload():
    n, words = ovm.payload([1, 2, 3, 4, 5, 6, 7, 8])
    assert n == 72 and len(words) == 3 and n < 32 * len(words)     # the MCU wants a spare word
    assert words[0] == 0xA6010203 and words[1] == 0x04050607 and words[2] == 0x08000000


@pytest.mark.parametrize('begin, scene, pulse', [(1000, 0.8, 0.2), (266112 - 100, 0.8, 0.2), (150000, 2.4, 0.38)])
def test_probe_at(begin, scene, pulse):
    '''The pulse pulls VOUT to 0.17 V on a dark frame, 0.38 V on a bright one (white paper, LEDs).'''
    frame_clk = ovm.FRAME_LINES * ovm.LINE_CLK
    at = (np.arange(30000) * 17 + 5) % frame_clk
    v = np.full(len(at), scene)
    v[(at - begin) % frame_clk < 64 * 8] = pulse
    x = np.round(v / 3.3 * 255)
    assert abs(ovm.probe_at(x, at, 64) - begin) < 9


def test_probe_at_none():
    assert ovm.probe_at(np.full(1000, 60.0), np.arange(1000) * 17, 64) is None


def test_color():
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    for k, v in enumerate((0.1, 0.4, 0.4, 0.2)):        # B, Gb, Gr, R above black, in the sensor's window
        f[12 + k:ovm.WRITE_LINE:4, 72:276] += v
    rgb = ovm.color(f, gains=(1, 1, 1))
    assert rgb.shape == (202, 204, 3)
    assert np.allclose(rgb[10, 50], (0.2, 0.4, 0.1))
    assert np.allclose(np.nanmedian(ovm.color(f)[:150].reshape(-1, 3), 0), 0.4)   # grey-world


def test_vivid():
    rgb = np.zeros((20, 20, 3)) + (0.3, 0.2, 0.1)
    rgb[5, 5] = np.nan
    out = ovm.vivid(rgb, 2)
    y = np.nanmean(out, -1)
    assert np.isnan(y[5, 5]) and np.allclose(y[~np.isnan(y)], 0.2) and np.allclose(out[10, 10], (0.4, 0.2, 0.0))
    assert not np.isnan(ovm.smooth(rgb)[5, 5]).any()


def test_calibration():
    rng = np.random.default_rng(3)
    off = rng.normal(0, 0.03, (4, ovm.LINE_CLK))           # each kind's columns: offset and gain
    gain = 1 + rng.normal(0, 0.1, (4, ovm.LINE_CLK))
    k = np.arange(ovm.FRAME_LINES) % 4
    def shoot(light):                                       # light: lines x columns, V above black
        return 0.8 + off[k] + light * gain[k]
    dark, flat = shoot(np.zeros((ovm.FRAME_LINES, ovm.LINE_CLK))), shoot(np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.4))
    cal = ovm.calibration(dark, flat)
    scene = np.tile(np.linspace(0.1, 0.6, ovm.LINE_CLK), (ovm.FRAME_LINES, 1))
    got = ovm.calibrate(shoot(scene), cal)
    assert ovm.stripes(shoot(scene)) > 0.02
    assert ovm.stripes(got) < 0.003
    # each kind keeps its mean (white balance apart): the data part's mean over columns
    assert abs(np.mean(got[100, ovm.HEAD_CLK:] - cal['black']) - np.mean(scene[100, ovm.HEAD_CLK:] * gain[0, ovm.HEAD_CLK:])) < 0.02



def test_calibration_uneven_flat():
    '''A flat under a hotspot (the LEDs on paper): the stripes go, the hotspot stays in the picture.'''
    rng = np.random.default_rng(4)
    gain = 1 + rng.normal(0, 0.1, (4, ovm.LINE_CLK))
    k = np.arange(ovm.FRAME_LINES) % 4
    r, c = np.mgrid[:ovm.FRAME_LINES, :ovm.LINE_CLK]
    spot = 0.2 + 0.5 * np.exp(-(((r - 460) / 300) ** 2 + ((c - 180) / 60) ** 2))
    flat = 0.8 + spot * gain[k]
    cal = ovm.calibration(np.full_like(flat, 0.8), flat)
    got = ovm.calibrate(flat, cal, shifts=(0,)) - cal['black']
    assert ovm.stripes(flat) > 0.01 and ovm.stripes(got + 0.8) < 0.002
    mid = slice(ovm.HEAD_CLK + 15, ovm.LINE_CLK - 15)
    assert np.max(np.abs(got[400:520, mid] / spot[400:520, mid] - 1)) < 0.05      # the shape kept


def test_calibrate_shift():
    rng = np.random.default_rng(4)
    off = rng.normal(0, 0.03, (4, ovm.LINE_CLK))
    k = np.arange(ovm.FRAME_LINES) % 4
    dark = 0.8 + off[k]
    flat = dark + 0.4
    cal = ovm.calibration(dark, flat)
    shifted = 0.8 + np.roll(off, 2, 1)[k] + 0.3            # this capture's columns land a VCLK off
    assert ovm.stripes(ovm.calibrate(shifted, cal, (0,))) > 0.02
    assert ovm.stripes(ovm.calibrate(shifted, cal)) < 0.003


@pytest.mark.parametrize('shift', [0, 2, 5, 7, 11])
def test_clock_grid(shift):
    '''A black region whose 2 clocks a VCLK differ: the start lands on the lower one, near o.'''
    clk = 6
    w = np.full(ovm.LINE_CLK * clk, 0.8)
    a = np.arange(len(w))
    w[((a - shift) % 12) < 6] -= 0.03                      # the lower clock starts at `shift` (mod 12)
    o = 600 + 3                                            # roughly found, off by a few cycles
    got = ovm.clock_grid(w, o, clk)
    assert (got - shift) % 12 == 0 and abs(got - o) <= 6


def test_phase_offsets():
    clk = 6
    w = np.full(ovm.LINE_CLK * clk, 63.0)                   # black, 8-bit counts
    a = np.arange(len(w))
    o = 600
    w[(a - o) % 12 == 5] -= 8                               # the spikes: ~0.1 V
    w[(a - o) % 12 == 11] += 6
    w[((a - o) % 12) >= 6] += 1                             # the other clock, a bit higher
    off = ovm.phase_offsets(w, o, clk)
    assert off[5] < -7 and off[11] > 5 and abs(off[0]) < 1.1 and abs(off[7]) < 1.1
    spike = ovm.SPIKE_V / 3.3 * 255
    assert list(np.flatnonzero(np.abs(off) > spike)) == [5, 11]


def test_phase_offsets_72mhz_none_dropped():
    '''At 72 MHz (9 cycles a pixel) no phase stands out: offsets within 2.7 counts (measured 2026-11-28)
    are evened, none dropped (at 35 mV one was, now and then: 89 % filled).'''
    clk = 9
    w = np.full(ovm.LINE_CLK * clk, 63.0)
    a = np.arange(len(w))
    o = 900
    seen = [-0.8, -2.0, -2.7, -1.1, 0.3, -0.9, 0.1, -0.9, 0.5, 1.1, 0.3, -0.1, -0.7, -0.7, 1.3, 1.3, 2.3, 1.1]
    for j, v in enumerate(seen):
        w[(a - o) % 18 == j] += v
    off = ovm.phase_offsets(w, o, clk)
    assert not (np.abs(off) > ovm.SPIKE_V / 3.3 * 255).any()


def test_color_fills_gaps():
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    for k, v in enumerate((0.1, 0.4, 0.4, 0.2)):
        f[12 + k:ovm.WRITE_LINE:4, 72:276] += v
    f[12 + 3 + 4 * 49, 72 + 30] = np.nan                    # one R sample missing
    rgb = ovm.color(f, gains=(1, 1, 1))
    assert not np.isnan(rgb[49, 30]).any() and np.allclose(rgb[49, 30], (0.2, 0.4, 0.1))


def test_mosaic_demosaic():
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    for k, v in enumerate((0.1, 0.4, 0.4, 0.2)):           # B, Gb, Gr, R lines above black
        f[12 + k:ovm.WRITE_LINE:4, 72:276] += v
    m = ovm.mosaic(f)
    assert m.shape == (2 * 202, 2 * 204)
    assert np.allclose(m[:4, :4], [[0.1, 0.4, 0.1, 0.4], [0.4, 0.2, 0.4, 0.2]] * 2)
    rgb = ovm.demosaic(m, gains=(1, 1, 1))
    assert np.allclose(rgb[10:-10, 10:-10], (0.2, 0.4, 0.1))
