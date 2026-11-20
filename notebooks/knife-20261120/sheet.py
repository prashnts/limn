# Card 001 (A5, 300 gsm on 300 gsm on the 3 mm mat), knife tests 2026-11-20: spots not to cut again, 5 mm
# around where the blade dug in or jammed (x0, y0, x1, y1), machine mm. Scripts check their paths against it.
BAD = [
    (21.5, 155.5, 26.5, 160.5),     # the Z test's touch (TOOL_NEW), X24 Y158
    (29.0, 152.5, 35.0, 157.5),     # ladder square 1: ploughed after its 4th corner, X30.5-32.5 Y155 (156 g)
    (40.0, 154.5, 46.0, 159.5),     # swivel run 1: a line plunged at X42.25 Y157, jammed by X43.9 (160 g)
    (39.0, 156.5, 45.5, 161.5),     # swivel run 2: dug in over its lead-in, X41.5-43.0 Y159 (159 g)
    (58.0, 152.5, 65.0, 157.5),     # score run, pass 2: after the square's 4th corner, X60.6-62.5 Y155 (168 g)
]


def clear(paths):
    '''Whether no point of the paths ([[x, y, ..], ..]) is in a BAD spot.'''
    return not any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1
                   for path in paths for p in path for x0, y0, x1, y1 in BAD)
