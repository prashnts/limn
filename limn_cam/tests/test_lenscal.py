import numpy as np
import pytest

from limn_cam import lenscal as L

cv2 = pytest.importorskip('cv2')

TRUE = dict(cx=208.0, cy=191.0, k1=0.04, k2=0.12, k3=0.0, a=0.004, b=0.046, c=0.0456, d=-0.0037,
            g1=-0.01, g2=-0.11)


def board():
    return L.Board(name='t', dictionary='DICT_4X4_50', squares=(7, 7), square=3.0, marker=2.1, z=3.0,
                   head_x=(139.0, 157.0), head_y=(160.0, 177.0), grid=(7, 7))


def synthetic(noise_px=0.1, seed=1):
    '''Shots of a board seen through TRUE from the board's sweep: corners inside the picture only.'''
    rng = np.random.default_rng(seed)
    b = board()
    lens = L.Lens(params=TRUE)
    pose = np.array([np.pi, 155.7, 161.1, 0.795, 0.795])
    obj = b.corners()
    bed = L._pose(pose, obj, 1)
    shots = []
    for head in b.sweep():
        px = lens.to_px(bed, head)
        ok = np.isfinite(px).all(1) & (np.nan_to_num(px) > 5).all(1) & (px[:, 0] < 399) & (px[:, 1] < 403)
        shots.append(L.Shot(f'{head}', head, px[ok] + rng.normal(0, noise_px, (ok.sum(), 2)), np.flatnonzero(ok)))
    return b, lens, shots


def test_round_trip():
    lens = L.Lens(params=TRUE)
    px = np.array([[10.0, 20.0], [204, 202], [390, 400]])
    assert np.allclose(lens.to_px(lens.to_bed(px, (100, 50)), (100, 50)), px, atol=1e-4)


def test_fit_recovers_the_lens():
    b, true, shots = synthetic()
    lens, pose, rep = L.fit(shots, b)
    assert rep['rms_mm'] < 0.01
    assert pose['sx'] == pytest.approx(0.795, abs=1e-3)
    grid = np.stack(np.meshgrid(np.linspace(20, 384, 9), np.linspace(20, 388, 9)), -1).reshape(-1, 2)
    err = np.hypot(*(lens.rel(grid) - true.rel(grid)).T)
    assert err.max() < 0.02                  # mm, over the whole picture


def test_fit_refuses_too_few_shots():
    b, _, shots = synthetic()
    with pytest.raises(ValueError):
        L.fit(shots[:5], b)


def test_offset_and_height():
    lens = L.Lens(params=TRUE)
    rng = np.random.default_rng(2)
    marks = []
    for k in range(6):                       # crosses of known place, the paper 1.26x further than the fit's plane
        head = np.array([60.0 + 3 * k, 90.0 - 2 * k])
        bed = np.array([31.0 + k, 95.0])
        px = lens.to_px((bed - head - (-28.9, 4.7)) / 1.26, (0, 0)) + rng.normal(0, 0.1, 2)
        marks.append((px[0], head, bed))
    off, h, rms, _ = L.fit_offset(lens, marks, height=True)
    assert off == pytest.approx((-28.9, 4.7), abs=0.02)
    assert h == pytest.approx(1.26, abs=0.01)


def test_detect_on_a_drawn_board():
    b = board()
    img = b.cv().generateImage((420, 420), marginSize=20, borderBits=1)
    img = cv2.GaussianBlur(img, (0, 0), 1.0)
    px, ids, markers = L.detect(img, b)
    assert markers == 24 and len(ids) == 36
    obj = b.corners()[ids]
    s = (420 - 40) / 21.0                    # px per mm in the drawing
    assert np.abs(px - (obj * s + 20 - 0.5)).max() < 0.6


def test_a_label_is_printed_as_opencv_draws_the_board():
    '''2026-12-10 (user): the camera's lens board printed on the B1 from the plot UI, put down on the bed: the SVG
    is the board's own picture (detected as itself), centred on its page, on the 0.5 mm cell grid.'''
    import re
    b = L.boards()['b1-label']
    svg = L.label_svg(b)
    assert 'width="50mm" height="80mm"' in svg and 'b1-label' in svg
    px = np.zeros((160, 100), np.uint8) + 255                  # the page at 0.5 mm a pixel
    for x, y, w, h in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', svg):
        x, y, w, h = (float(v) / 0.5 for v in (x, y, w, h))
        assert all(abs(v - round(v)) < 1e-9 for v in (x, y, w, h))      # on the grid: whole dots
        px[round(y):round(y + h), round(x):round(x + w)] = 0
    own = b.cv().generateImage((80, 144), marginSize=0, borderBits=1)
    assert (px[8:152, 10:90] == own).all() and (px[:8] == 255).all()   # centred: 4 mm over, 5 mm aside
    big = cv2.resize(px, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
    _, ids, _ = L.detect(cv2.GaussianBlur(big, (0, 0), 1.0), b)
    assert len(ids) == 9 * 17


def test_a_placed_board_is_swept_round_where_it_is():
    from limn_cam import toolcam_cal
    b = L.boards()['b1-label']
    lens = L.Lens(params=TRUE)
    lens.offset = (-29.6, 5.05)
    p = toolcam_cal.placed(b, (60, 80), lens)
    xs, ys = zip(*p.sweep())
    assert (min(xs) + max(xs)) / 2 == pytest.approx(89.6) and (min(ys) + max(ys)) / 2 == pytest.approx(74.95)
    assert max(xs) - min(xs) == pytest.approx(2 * b.span) and len(xs) == 49
    with pytest.raises(ValueError, match='reach'):
        toolcam_cal.placed(b, (125, 80), lens)                 # the head into the dock's zone
