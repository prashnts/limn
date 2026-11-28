# Limn cam - the OVM6946's analog output put together into frames and pictures
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The tool camera (micropython/limn_toolcam.py) samples the sensor's VOUT with
# the RP2350's own ADC, far slower than the pixels but locked to the sensor's
# clock. Here: the samples -> the frame (equivalent time), its colour, the
# fixed pattern (dark/flat), and the registers the sensor echoes at each frame.
import warnings
from functools import lru_cache

import numpy as np

from pathlib import Path
from PIL import Image


def lines(x, line):
    return x[:len(x) // line * line].reshape(-1, line)


def save_img(img, path, lo=0.5, hi=99.5):
    '''Grey PNG, levels stretched between two percentiles. NaN (no sample) is black.'''
    img = np.asarray(img, float)
    a, b = np.nanpercentile(img, [lo, hi])
    img = np.nan_to_num(np.clip((img - a) / max(b - a, 1e-9), 0, 1)) * 255
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img.astype(np.uint8)).save(path)


# Equivalent-time: the MCU's own ADC (`snap`) takes a sample every `step` cycles of its 48 MHz, VCLK
# is `clk` of those cycles, both from one crystal. So sample k is at k * step cycles, exactly, and
# the frames repeat: put every sample in its place in the frame and the frames fill in what one misses.
# OVM6946 (datasheet): a line is 288 clocks, each starting with a 0.3 V marker 6..92 clocks long (92 =
# the frame's first line), black (1.0 V) up to 76 clocks, then 212 clocks of data, 2 pixels a clock.
# Measured (2026-10-03): its clock is 2x VCLK, so a line is 144 VCLKs, a frame 924 lines (30 fps).
# One column a clock here: the chip's ADC can't tell its 2 pixels apart.
LINE_CLK, HEAD_CLK, START_CLK, MIN_MARK_CLK = 288, 76, 92, 6


def fold(x, t, period):
    '''Mean of x at each offset in [0, period) of the times t; NaN where no sample fell.'''
    p = t % period
    s = np.bincount(p, x, period)
    c = np.bincount(p, minlength=period)
    return np.where(c > 0, s / np.maximum(c, 1), np.nan)


def line_start(w, width):
    '''Offset of the darkest `width`-long stretch of the folded line: the marker every line starts with.'''
    n = len(w)
    have = ~np.isnan(w)
    s = np.concatenate([[0], np.cumsum(np.tile(np.where(have, w, 0), 2))])
    c = np.concatenate([[0], np.cumsum(np.tile(have, 2))])
    i = np.arange(n)
    mean = (s[i + width] - s[i]) / np.maximum(c[i + width] - c[i], 1)
    mean[~have] = np.inf                    # start on a real sample
    return int(np.argmin(mean))


def equivalent(x, step, clk=12, frame_lines=0):
    '''Samples taken every `step` ADC cycles, `clk` ADC cycles a VCLK -> dict: the mean line
    (`line`, one value per ADC cycle), the marker and black levels, lines per frame, and the frame
    (`frame`: rows = lines from the frame's first, 2 pixels a VCLK, NaN where no sample fell;
    `data`: only the data part; `picture`: 4 lines a row, one of each marker's kind, square).
    frame_lines=0: found from the long frame-start markers.'''
    x = np.asarray(x, float)
    clk //= 2                               # ADC cycles a sensor clock: 2 a VCLK
    line = LINE_CLK * clk
    t = np.arange(len(x), dtype=np.int64) * step
    w = fold(x, t, line)
    o = clock_grid(w, line_start(w, MIN_MARK_CLK * clk), clk)
    t = t - o + line                        # 0 = the start of a line
    pos, ln = t % line, t // line
    mark = np.nanmedian(np.roll(w, -o)[:MIN_MARK_CLK * clk])
    black = np.nanmedian(np.roll(w, -o)[40 * clk:HEAD_CLK * clk])   # past most lines' markers
    thr = (mark + black) / 2                # not the line's median: white paper took it over black (2026-11-28)
    # the frame's first line: its marker is 92 VCLKs, the others' 6..30: still low at 40..76
    m = (pos >= 40 * clk) & (pos < HEAD_CLK * clk)
    nl = int(ln.max()) + 1
    low = np.bincount(ln[m], x[m] < thr, nl) / np.maximum(np.bincount(ln[m], minlength=nl), 1)
    first = np.flatnonzero((low > 0.7) & (np.bincount(ln[m], minlength=nl) >= 2))
    first = first[np.r_[True, np.diff(first) > 1]] if len(first) else first
    found = int(np.median(np.diff(first))) if len(first) >= 2 else 0
    n = frame_lines or found
    out = dict(line=np.roll(w, -o), mark=mark, black=black, threshold=thr, starts=first, frame_lines=found)
    if not n:
        return out
    row = (ln - (first[0] if len(first) else 0)) % n
    col = pos // clk
    at = row * LINE_CLK + col
    keep = np.ones(len(x), bool)
    off = phase_offsets(w, o, clk)
    if off is not None:                     # the clock's spikes out, the phases' offsets evened
        ph = t % (2 * clk)
        spike = SPIKE_V / 3.3 * (255 if np.nanmax(x) < 256 else 4095)
        keep = ~(np.abs(off) > spike)[ph]
        x = x - off[ph]
    frame = fold(x[keep], at[keep], n * LINE_CLK).reshape(n, LINE_CLK)
    out.update(frame=frame, data=frame[:, HEAD_CLK:], picture=picture(frame), at=at,
               filled=float(np.mean(~np.isnan(frame))), kinds=kinds(frame, thr))
    return out


# A phase off by more than this in the black part is on a VCLK edge's spike: ~0.1 V at 48 MHz. At 72
# MHz none stands out (2026-11-28: all within 2.7 counts = 35 mV, the old limit: one phase was dropped
# now and then, a capture 89 % filled, not 100 %). The offsets are subtracted either way.
SPIKE_V = 0.05


def phase_offsets(w, o, clk):
    '''Each ADC cycle of a VCLK (from o, the lower clock's start): its level in the black part
    (clocks 40..76) less their median, in counts; None if not every phase was sampled (step 102).
    XVCLK's edges couple into VOUT as ~0.1 V spikes one ADC cycle wide (cycles 5 and 11 here):
    a sample there is off by that much, whatever the pixel. The rest differ by a few mV.'''
    v = 2 * clk
    k = np.arange(40 * clk, HEAD_CLK * clk)
    p = (o + k) % len(w)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        g = np.array([np.nanmean(w[p[k % v == j]]) for j in range(v)])
    if np.isnan(g).any():
        return None
    return g - np.median(g)


def clock_grid(w, o, clk):
    '''The line start `o` snapped to the sensor's clocks, so column 0 is the same half of VCLK in
    every capture. w: the folded line, an ADC cycle a value. Its black part (clocks 40..76) steps
    between the 2 clocks of a VCLK (a fixed offset each: the 2-column stripes); folded over a VCLK
    (2 clk cycles) it is a square wave, whose edges are the clocks' edges. Needs every ADC cycle
    sampled (step 101); with 102 o is kept.'''
    v = 2 * clk
    p = (o + np.arange(40 * clk, HEAD_CLK * clk)) % len(w)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        g = np.array([np.nanmean(w[p[p % v == j]]) for j in range(v)])
    if np.isnan(g).any():
        return o
    halves = [np.mean(np.roll(g, -s)[:clk]) - np.mean(np.roll(g, -s)[clk:]) for s in range(v)]
    s = int(np.argmin(halves))              # [s, s + clk): the lower clock, column 0
    return o + (s - o + clk) % v - clk     # the nearest such start, within half a VCLK


# The picture's window in a frame: rows (lines), columns (clocks), and where black is read.
# Measured (2026-10): active lines 12..819 (404 pixel rows) and clocks 72..275 (408 pixels), as the
# datasheet's 408 x 404; lines 4..11 are optical black (+0.02 V over the heads: black from the heads
# made a grey pedestal); clocks 276..283 dark, 284.. the next marker (to -0.24 V: it set the stretch's
# black, so real black showed grey). (WIN: below, after WRITE_LINE)


def black_level(frame, win=None):
    (r0, r1), (c0, c1) = (win or WIN)['black']
    return float(np.nanmedian(frame[r0:r1, c0:c1]))


def active(frame, win=None):
    '''The picture's part of the frame, above black.'''
    win = win or WIN
    (r0, r1), (c0, c1) = win['rows'], win['cols']
    return frame[r0:r1, c0:c1] - black_level(frame, win)


def picture(frame, win=None):
    '''The data part, 4 lines a row (one of each marker's kind): square, grey. win: the frame's window
    (above black); without, `frame` is already the lines wanted and every clock past the head is kept.'''
    data = active(frame, win) if win else frame[:, HEAD_CLK:]
    k = len(data) // 4 * 4
    with np.errstate(invalid='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)     # all-NaN groups stay NaN
        return np.nanmean(data[:k].reshape(k // 4, 4, -1), 1)


# Colour (measured 2026-10-03, Lee 164 / 505 / 161 filters): a line carries one colour, in turn
# from the frame's start: B, Gb, Gr, R (the datasheet's markers 11, 6, 17, 6). 4 lines = a row pair.
KIND_COLOR = ('B', 'G', 'G', 'R')


def color(frame, gains=None, win=None):
    '''The frame -> rows x columns x RGB above black (4 lines a row: R = kind 3, G = kinds 1 and 2,
    B = kind 0). gains: per-channel factors (white balance), default grey-world.'''
    data = active(frame, win)                         # the read-back on lines 0-2, vblank from 820
    k = len(data) // 4 * 4
    q = data[:k].reshape(k // 4, 4, -1)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        rgb = np.stack([q[:, 3], np.nanmean(q[:, 1:3], 1), q[:, 0]], -1)
        for k in (3, 5):                    # a channel without a sample there: from its neighbours
            rgb = np.where(np.isnan(rgb), smooth(rgb, k), rgb)
        if gains is None:
            gains = grey_world(np.nanmedian(rgb[:200].reshape(-1, 3), 0))
    return rgb * np.asarray(gains)


def box_sum(a, k):
    '''k x k sums over the first two axes, zero-padded to the same size. Small k: shifted slices added (exact in
    float32 too); large: an integral image (O(1) a pixel).'''
    h = k // 2
    if k <= 7:
        p = np.pad(a, ((h, h), (h, h)) + ((0, 0),) * (a.ndim - 2))
        r = sum(p[i:i + len(a)] for i in range(k))
        return sum(r[:, i:i + a.shape[1]] for i in range(k))
    p = np.pad(a, ((h + 1, h), (h + 1, h)) + ((0, 0),) * (a.ndim - 2)).cumsum(0).cumsum(1)
    return p[k:, k:] - p[:-k, k:] - p[k:, :-k] + p[:-k, :-k]


@lru_cache(maxsize=16)
def box_count(h, w, k, bayer=-1):
    '''How many pixels each k x k window holds (fewer at the edges); bayer c: only channel c's sites.'''
    have = np.ones((h, w), np.float32) if bayer < 0 else (bayer_channels(h, w) == bayer).astype(np.float32)
    return box_sum(have, k)


def smooth(img, k=3):
    '''k x k box mean of each channel, NaN left out.'''
    if not np.isnan(img).any():         # whole frames: no masks
        n = box_count(*img.shape[:2], k)
        return box_sum(img, k) / (n if img.ndim == 2 else n[..., None])
    have = ~np.isnan(img)
    s = box_sum(np.where(have, img, 0), k)
    n = box_sum(have.astype(float), k)
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(n > 0.5, s / np.maximum(n, 1), np.nan)


def mosaic(frame, win=None):
    '''The frame -> the sensor's Bayer mosaic, above black: 2 rows x 2 columns a group of 4 lines.
    Measured (2026-10-03, neighbours' correlations): BGGR, the B line = B G B G.. (B first), the R
    line = G R G R.. (G first). ~404 x 424.'''
    data = active(frame, win)
    k = len(data) // 4 * 4
    q = data[:k].reshape(k // 4, 4, -1)
    m = np.full((q.shape[0] * 2, q.shape[2] * 2), np.nan)
    m[0::2, 0::2], m[0::2, 1::2] = q[:, 0], q[:, 1]        # B, Gb
    m[1::2, 0::2], m[1::2, 1::2] = q[:, 2], q[:, 3]        # Gr, R
    return m


BAYER = np.array([[2, 1], [1, 0]])     # BGGR: the channel (R 0, G 1, B 2) at (row % 2, col % 2)


@lru_cache(maxsize=4)
def bayer_channels(h, w):
    return BAYER[np.arange(h)[:, None] % 2, np.arange(w)[None, :] % 2]


def demosaic(m, gains=None):
    '''Bayer mosaic -> rows x cols x RGB, bilinear: each channel's samples, the gaps filled by the
    mean of its neighbours (NaN-aware, so a missing sample is filled too). gains: white balance,
    default grey-world.'''
    h, w = m.shape
    ch = bayer_channels(h, w)
    if not np.isnan(m).any():           # whole frames: the same means, the counts known (~10x faster)
        m = m.astype(np.float32)
        out = np.stack([np.where(ch == c, m, box_sum(np.where(ch == c, m, 0), 3) / box_count(h, w, 3, c))
                        for c in range(3)], -1)
        med = np.median(out[: h * 9 // 10: 2, ::2].reshape(-1, 3), 0) if gains is None else None
    else:
        rgb = np.stack([np.where(ch == c, m, np.nan) for c in range(3)], -1)
        out = np.where(np.isnan(rgb), smooth(rgb, 3), rgb)
        out = np.where(np.isnan(out), smooth(rgb, 5), out)
        if gains is None:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)
                med = np.nanmedian(out[: h * 9 // 10].reshape(-1, 3), 0)
    if gains is None:
        gains = grey_world(med)
    return out * np.asarray(gains, out.dtype)


def luma(m, gains=None):
    '''Full-res brightness straight from the BGGR mosaic: each pixel its own sample, its channel scaled to
    green (gains R, G, B: white balance, default grey-world). Sharper than the demosaic's mean of three
    interpolated channels; on neutral targets (black marks on white paper) the Bayer pattern cancels.'''
    h, w = m.shape
    ch = bayer_channels(h, w)
    if gains is None:
        part = slice(0, h * 9 // 10)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            gains = grey_world([np.nanmedian(m[part][ch[part] == c]) for c in range(3)])
    y = m * np.asarray(gains, float)[ch]
    for k in (3, 5):                    # a pixel without a sample: from its neighbours
        if np.isnan(y).any():
            y = np.where(np.isnan(y), smooth(y, k), y)
    return y


def sharpen(img, amount=1.0):
    '''Unsharp mask on the brightness (3 x 3): fine edges (marks, lines) stand out, and the noise.'''
    if amount <= 0:
        return img
    y = img if img.ndim == 2 else np.mean(img, -1)
    d = amount * (y - smooth(y, 3))
    return img + (d if img.ndim == 2 else d[..., None])


def grey_world(med, floor=0.005):
    '''Per-channel gains that make the channels' medians (V above black) grey; 1, 1, 1 for a scene too dark
    to judge (a black frame with one lit spot: its medians are 0).'''
    med = np.asarray(med, float)
    if not np.all(med > floor):
        return np.ones(3)
    return med[1] / med


def vivid(rgb, saturation=1.5, k=3):
    '''Brightness as it is, colour (each channel minus their mean) smoothed k x k and scaled: the
    channels come from different lines and samples, so their noise doesn't agree pixel to pixel.'''
    y = (np.nanmean if np.isnan(rgb).any() else np.mean)(rgb, -1, keepdims=True)
    return y + saturation * smooth(rgb - y, k)


def srgb(v):
    '''Linear 0..1 -> the sRGB curve (the sensor is linear; screens expect this).'''
    v = np.clip(np.nan_to_num(v), 0, 1)
    return np.where(v <= 0.0031308, 12.92 * v, 1.055 * v ** (1 / 2.4) - 0.055)


def save_rgb(rgb, path, lo=0.5, hi=99.5, gamma=1 / 2.2):
    '''RGB PNG: one stretch for all channels (keeps the balance), then gamma. NaN is black.'''
    a, b = np.nanpercentile(rgb, [lo, hi])
    img = np.nan_to_num(np.clip((rgb - a) / max(b - a, 1e-9), 0, 1)) ** gamma * 255
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img.astype(np.uint8), 'RGB').save(path)


def save_srgb(img, path, hi=99.5):
    '''Grey or RGB above true black -> PNG: black at 0, white at the brightness's `hi` percentile, the sRGB curve.'''
    b = np.nanpercentile(img if img.ndim == 2 else np.nanmean(img, -1), hi)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((srgb(img / max(b, 1e-9)) * 255).astype(np.uint8)).save(path)


def average(frames):
    '''Frames of several captures (each from its frame's start) -> their mean: fills the gaps.'''
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return np.nanmean(np.stack(frames), 0)


def newest(frames):
    '''The newest frame, its gaps (~9 % of a capture) filled from the ones before: a live view one capture
    behind the scene, where the average of n is n behind.'''
    out = frames[-1].copy()
    for f in reversed(frames[:-1]):
        gap = np.isnan(out)
        if not gap.any():
            break
        out[gap] = f[gap]
    return out


# Fixed pattern (the vertical stripes): each column has its own offset and gain, per line kind (B,
# Gb, Gr, R). From two averaged frames: dark (the lens covered) and flat (an even light). The gain
# keeps each kind's mean, so it evens the columns out and leaves the white balance alone.

def kind_columns(frame):
    '''Per line kind, the median of each column over the active lines: 4 x 288.'''
    rows = np.arange(4, WRITE_LINE)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return np.stack([np.nanmedian(frame[rows[rows % 4 == k]], 0) for k in range(4)])


def calibration(dark, flat, lo=0.5, hi=2.0, deg=6):
    '''Dark and flat frames (volts) -> dict(dark=4 x 288 offsets, gain=4 x 288, black). A column's
    gain = its kind's level x the light's shape (one polynomial of degree `deg` for all kinds: no colour
    cast) / the column: the stripes out, the light's own slow shape kept, so the flat needs no even
    light (the LEDs on paper, 2026-11-28: their hotspot would otherwise be flattened along the columns
    only). Gains held to lo..hi: a column the light doesn't reach (the picture's edge) isn't blown up.'''
    d = kind_columns(dark)
    span = kind_columns(flat) - d
    gain = np.ones_like(d)
    data = np.where(span[:, HEAD_CLK:] > 0.01, span[:, HEAD_CLK:], np.nan)
    x = np.linspace(-1, 1, data.shape[1])
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        level = np.nanmedian(data, 1, keepdims=True)          # each kind's (colour's) own level
        mean = np.nanmean(data / level, 0)                      # the light's shape: one for all kinds
        have = ~np.isnan(mean)
        shape = np.polyval(np.polyfit(x[have], mean[have], deg), x) if have.sum() > 3 * deg else 1.0
        gain[:, HEAD_CLK:] = np.clip(np.nan_to_num(level * shape / data, nan=1.0), lo, hi)
    return dict(dark=np.nan_to_num(d, nan=float(np.nanmedian(d))), gain=gain, black=float(np.nanmedian(d[:, 40:70])))


def calibrate(frame, cal, shifts=(-2, 0, 2)):
    '''The frame with the columns' offsets and gains taken out. The line start is found anew in each
    capture, on the clock grid (clock_grid), but can land a VCLK (2 columns) off: the shift that
    leaves the least stripes is taken.'''
    k = np.arange(len(frame)) % 4
    best = None
    for s in shifts:
        got = cal['black'] + (frame - np.roll(cal['dark'], s, 1)[k]) * np.roll(cal['gain'], s, 1)[k]
        if len(shifts) == 1:
            return got
        score = stripes(got)
        if best is None or score < best[0]:
            best = (score, got)
    return best[1]


def stripes(frame):
    '''How stripy: the column-to-column spread of each kind's profile (V), its slow trend left out.'''
    c = kind_columns(frame)[:, HEAD_CLK + 10:LINE_CLK - 10]
    return float(np.nanmean(np.nanstd(c - smooth(c[..., None], 9)[..., 0], 1)))


# Registers (found 2026-10-03, no datasheet section for it): the host drives A6 + REG0..7 onto VOUT
# from clock 92 of line 820 (vblank's start), MSB first, a bit = 8 clocks (1 us). The sensor echoes
# them at each frame start: from clock ~92 of line 0, one bit stream through lines 0..2 (over their
# markers too): 00, A6, REG0..7, a 1 driven to ~1.85 V. Exposure = (REG0 & 1) << 8 | REG1, power-up
# 0 (nearly black); gain REG2 = 2^bit4 x (16 + low nibble) / 16. A write moves the frame against
# the MCU's own frame tick, so every write is placed anew.
BIT_CLK, HEADER = 8, 0xA6
READ_CLK, WRITE_LINE, WRITE_CLK = 92, 820, 92
WIN = dict(rows=(12, WRITE_LINE), cols=(72, 276), black=((4, 12), (72, 276)))
FRAME_LINES = 924


def cell_levels(frame_v, start, n):
    '''The middle of each of n read-back cells from frame clock `start`, volts (NaN: not sampled).'''
    flat = frame_v[:3].reshape(-1)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return np.array([np.nanmedian(flat[start + BIT_CLK * k + 2:start + BIT_CLK * k + 6]) for k in range(n)])


def bits_at(frame_v, start, n, thr=1.3):
    '''n bits of the read-back stream from frame clock `start`: the middle of each cell over `thr` volts.'''
    return [int(v > thr) for v in cell_levels(frame_v, start, n)]


def read_regs(frame_v, thr=1.3):
    '''REG0..7 from a frame in volts, or None if no 00 A6 header is found near clock 92. Of the starts
    whose header matches, the one with every cell furthest from `thr`: a start a few clocks off can
    match the header too and then straddles later cells. Measured 2026-11-27: a 1 is 1.76-1.77 V, a 0
    0.75-0.79 V (also right after a 1); thr midway.'''
    head = [0, 0] + [HEADER >> (7 - i) & 1 for i in range(8)]
    best = None
    for s in range(READ_CLK - 8, READ_CLK + 12):
        v = cell_levels(frame_v, s, 10 + 64)
        if [int(x > thr) for x in v[:10]] != head:
            continue
        margin = 0.0 if np.isnan(v).any() else float(np.min(np.abs(v - thr)))
        if best is None or margin > best[0]:
            best = (margin, v)
    if best is None:
        return None
    b = [int(x > thr) for x in best[1][10:]]
    return [int(''.join(map(str, b[8 * i:8 * i + 8])), 2) for i in range(8)]


def payload(regs):
    '''A6 + REG0..7 -> (bits, 32-bit words) for the MCU's `arm`: one word more than needed.'''
    b = ''.join('{:08b}'.format(v) for v in [HEADER] + list(regs))
    padded = b + '0' * (32 - len(b) % 32)
    return len(b), [int(padded[i:i + 32], 2) for i in range(0, len(padded), 32)]


def probe_at(x, at, bits, frame_clk=FRAME_LINES * LINE_CLK, per=17, low=0.55):
    '''Where a LOW pulse of `bits` bits written onto VOUT began, in frame clocks, or None. Found as
    the longest run under `low` V, 20 samples or more: no marker is that long (~5-7). `per`: clocks a
    sample. Start and end both say where it began: their mean, across the frame's wrap. The pin pulls
    VOUT through its resistor: 0.17 V on a dark frame, 0.38 V on a bright one (white paper, LEDs;
    2026-11-28: under the old 0.35 never found, every write rebooted the board); black is 0.75 V up.'''
    k = np.flatnonzero(to_volts(x, 8) < low)
    if not len(k):
        return None
    run = max(np.split(k, np.flatnonzero(np.diff(k) > 1) + 1), key=len)
    if len(run) < 20:
        return None
    s = at[run[0]] - per / 2
    e = at[run[-1]] - bits * BIT_CLK + per / 2
    d = (e - s + frame_clk / 2) % frame_clk - frame_clk / 2
    return float((s + d / 2) % frame_clk)


def kinds(frame, thr):
    '''The lines in 4 kinds (row % 4 from the frame's start): per kind its marker length in clocks
    and the median of its data, blanking lines left out. The datasheet's markers: B 11, Gb 6, Gr 17, R 6.'''
    head = frame[:, :60]
    have = np.maximum((~np.isnan(head)).sum(1), 1)
    mark = (head < thr).sum(1) / have * 60
    active = mark < 25                      # VBLANK 30, frame start 92
    out = []
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)     # a register write can leave none
        for i in range(4):
            rows = active & (np.arange(len(frame)) % 4 == i)
            out.append((float(np.median(mark[rows])), float(np.nanmedian(frame[rows, HEAD_CLK:]))))
    return out


def to_volts(x, bits):
    return np.asarray(x, float) * 3.3 / (255 if bits == 8 else 4095)


