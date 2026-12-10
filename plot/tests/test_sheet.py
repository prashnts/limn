import pytest
import re

import numpy as np
from shapely import affinity
from shapely.geometry import box

from plot import profile
from plot import sheet as S


def frame():
    return S.Frame(profile.load_machine('limn'))


def test_half_to_bed_and_back():
    f = frame()
    pts = box(10, 20, 60, 50)
    for turned in (False, True):
        bed = affinity.affine_transform(pts, f.to_bed(turned))
        back = affinity.affine_transform(bed, f.to_half(turned))
        assert back.equals_exact(pts, 1e-9) or back.symmetric_difference(pts).area < 1e-9
    # pass A: the half's top edge (v = 0) on the frame's low X side, its left edge (u = 0) on low Y
    a = affinity.affine_transform(box(0, 0, 1, 1), f.to_bed(False))
    assert np.allclose(a.bounds[:2], f.corner)
    # a quarter turn, not a mirror: the half is printed face up and lies face up
    m = f.to_bed(False)
    assert m[0] * m[3] - m[1] * m[2] == -1      # y down on the page, y up on the bed: -1 is a rotation here


def test_regions_and_marks():
    f = frame()
    a, b = f.region(False), f.region(True)
    assert a.area > 15000 and b.area > 15000
    spots = S.mark_spots(f)
    assert len(spots) == 4
    seen = [affinity.affine_transform(f.camera, f.to_half(t)) for t in (False, True)]
    for u, v in spots:
        mark = box(u - S.MARK / 2, v - S.MARK / 2, u + S.MARK / 2, v + S.MARK / 2)
        assert all(s.contains(mark) for s in seen)      # the camera sees each mark in both passes


def test_nested_prefixes_names():
    text = ('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10">'
            '<style>.a, #b { fill: red }</style><defs><linearGradient id="g"/></defs>'
            '<rect id="b" class="a" fill="url(#g)" width="5" height="5"/><use href="#b"/></svg>')
    out = S.nested(text, 10, 10, 'p0-')
    assert 'id="p0-root"' in out and 'id="p0-g"' in out and 'url(#p0-g)' in out and 'href="#p0-b"' in out
    assert 'class="p0-a"' in out and '#p0-root .p0-a' in out and '#p0-root #p0-b' in out
    assert 'width="10.0000"' in out and not re.search(r'<\?xml', out)


def test_a_similarity_fit_finds_the_shift_turn_and_scale():
    '''Camera marks (2026-12-10): 4 marks found where a turned, shifted, stretched sheet put them.'''
    import math
    import numpy as np
    from plot import sheet_bed as B
    th, s, t = math.radians(0.6), 1.0038, np.array([1.4, -2.1])
    R = s * np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    page = np.array([[14, 173], [70, 173], [118, 140], [118, 16]], float)
    rng = np.random.default_rng(3)
    marks = [dict(id=40 + i, page=p.tolist(), found=(R @ p + t + rng.normal(0, 0.02, 2)).tolist()) for i, p in enumerate(page)]
    f = B.similar(marks)
    assert f['rot'] == pytest.approx(0.6, abs=0.02) and f['scale'] == pytest.approx(s, abs=3e-4) and f['rms'] < 0.04
    assert np.allclose(np.array(f['matrix'])[:, 2], t, atol=0.1)
    assert B.similar(marks[:1]) is None and B.similar(marks[:2])['n'] == 2
