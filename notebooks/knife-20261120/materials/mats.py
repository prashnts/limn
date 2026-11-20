# The materials sheet (IMG_7713, 2026-11-20 night): an old test A5 with tapes on it, machine mm from
# rectify.py (fit on plot_three's marks, +-0.5 mm; the strip's squares agree to ~1.5). Polygons are
# what is clean to cut in (tape edges, masking strips and torn ends left out, before any margin).
from shapely.geometry import Point, Polygon, box

REACH_X = 128.0         # limn.toml's draw_limit 130 (short of the holders); user OK'd +5-10 over X118

CLEAN = {
    'copper': box(102.5, 29.0, 128.0, 65.0),                    # foil X101.4-131.4; masking over it to Y28, from Y66
    'yellow': Polygon([(22.5, 17.5), (30.0, 17.5), (80.0, 68.5), (22.5, 68.5)]),   # under the diagonal, right of
                                                                                    # its yellow tape strip (X<22)
    'black': Polygon([(32.0, 23.5), (91.5, 23.5), (91.5, 68.5), (80.0, 68.5)]),    # above it, under the top tissue
    '3m': box(85.5, 79.0, 112.0, 126.0),                        # 9448 with both liners (rounded corners r~4)
    'label': box(18.5, 112.0, 59.0, 138.5),                     # thermal label, bare half (its liner under)
    'label_kapton': box(18.5, 90.0, 59.0, 110.0),               # the half under kapton (kapton to X9-67, Y86-111)
}
PAPER = {               # bare paper near each, for the height survey
    'copper': (95.0, 72.5), 'yellow': (18.0, 76.0), 'black': (68.0, 74.0), '3m': (77.0, 90.0),
    'label': (25.0, 150.0), 'label_kapton': (8.0, 150.0),
}


def inside(name, pts, margin=1.5):
    '''Whether every point is in the material's clean area, at least `margin` from its edge.'''
    poly = CLEAN[name].buffer(-margin)
    return all(poly.contains(Point(p[0], p[1])) for p in pts)
