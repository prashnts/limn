# Devanagari for the cards (2026-12-10): text shaped by HarfBuzz (conjuncts, reph, matras placed by the font),
# glyph outlines by fontTools, in card mm. Hershey has no Devanagari.
# Plotted as single lines: the centre line (medial axis) of IBM Plex Sans Devanagari Thin, the pen gives the weight.
# .venv/bin/python notebooks/xmas-cards-20261205/deva.py proof  -> out/deva-proof.svg + .png (spellings x fonts x forms)
# .venv/bin/python notebooks/xmas-cards-20261205/deva.py lines   -> out/deva-lines.png (the centre lines over the glyphs)
import subprocess
import textwrap
import sys
from pathlib import Path

import shapely
import uharfbuzz as hb
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont
from shapely.geometry import LineString, MultiLineString, MultiPoint, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
OUT = HERE / 'out'
FONTS = {
    'Noto Sans': '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf',
    'Noto Serif': '/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Regular.ttf',
    'Plex Sans Light': '/usr/share/fonts/truetype/ibm-plex/IBMPlexSansDevanagari-Light.ttf',
    'FreeSerif': '/usr/share/fonts/truetype/freefont/FreeSerif.ttf',
}
PLEX_THIN = '/usr/share/fonts/truetype/ibm-plex/IBMPlexSansDevanagari-Thin.ttf'
ZWJ, ZWNJ = '‍', '‌'


class Face:
    def __init__(self, path):
        self.path = path
        blob = hb.Blob.from_file_path(path)
        self.hb = hb.Font(hb.Face(blob))
        self.tt = TTFont(path)
        self.gs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.upem = self.tt['head'].unitsPerEm

    def shape(self, s, lang='hi'):
        '''-> [(glyph name, x, y)] in font units, total advance'''
        buf = hb.Buffer()
        buf.add_str(s)
        buf.guess_segment_properties()
        buf.language = lang
        hb.shape(self.hb, buf, {})
        out, x = [], 0
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            out.append((self.order[info.codepoint], x + pos.x_offset, pos.y_offset))
            x += pos.x_advance
        return out, x

    def contours(self, s, size, x=0.0, y=0.0, lang='hi', center=False):
        '''-> closed contours (lists of points, y up) for s at em size `size` (mm), baseline at y; curves flattened'''
        glyphs, adv = self.shape(s, lang)
        k = size / self.upem
        dx = x - (adv * k / 2 if center else 0)
        out = []
        for name, gx, gy in glyphs:
            pen = DecomposingRecordingPen(self.gs)
            self.gs[name].draw(pen)
            out += flatten(pen.value, lambda p: (dx + (gx + p[0]) * k, y + (gy + p[1]) * k))
        return out, adv * k


    def area(self, s, lang='hi'):
        '''s as one shape in em units (em = 1), y up, pen at 0: each glyph's outer contours less its holes (the
        largest contour's turn says which is outer), glyphs unioned (the headline joins them)'''
        glyphs, adv = self.shape(s, lang)
        k = 1 / self.upem
        parts = []
        for name, gx, gy in glyphs:
            pen = DecomposingRecordingPen(self.gs)
            self.gs[name].draw(pen)
            cs = [c for c in flatten(pen.value, lambda p: ((gx + p[0]) * k, (gy + p[1]) * k), 12) if len(c) > 3]
            if not cs:
                continue
            sa = [signed(c) for c in cs]
            outer = 1 if sa[max(range(len(cs)), key=lambda i: abs(sa[i]))] > 0 else -1
            fill = unary_union([Polygon(c).buffer(0) for c, a in zip(cs, sa) if a * outer > 0])
            holes = unary_union([Polygon(c).buffer(0) for c, a in zip(cs, sa) if a * outer < 0])
            parts.append(fill.difference(holes))
        return unary_union(parts), adv * k


def flatten(rec, tr, n=8):
    '''RecordingPen ops -> polylines; quadratic (TrueType) and cubic curves sampled n per segment'''
    out, cur, start = [], [], None
    for op, args in rec:
        if op == 'moveTo':
            cur, start = [tr(args[0])], args[0]
            last = args[0]
        elif op == 'lineTo':
            cur.append(tr(args[0]))
            last = args[0]
        elif op == 'qCurveTo':
            pts = list(args)
            if pts[-1] is None:          # all off-curve contour: not in these fonts
                raise ValueError('implied on-curve contour')
            p0 = last
            for i in range(len(pts) - 1):           # implied on-curve points between off-curve ones
                c = pts[i]
                p1 = pts[i + 1] if i == len(pts) - 2 else ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
                for j in range(1, n + 1):
                    t = j / n
                    cur.append(tr(((1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * c[0] + t ** 2 * p1[0],
                                   (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * c[1] + t ** 2 * p1[1])))
                p0 = p1
            last = pts[-1]
        elif op == 'curveTo':
            c1, c2, p1 = args
            p0 = last
            for j in range(1, n + 1):
                t = j / n
                a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t ** 2 * (1 - t), t ** 3
                cur.append(tr((a * p0[0] + b * c1[0] + c * c2[0] + d * p1[0], a * p0[1] + b * c1[1] + c * c2[1] + d * p1[1])))
            last = p1
        elif op in ('closePath', 'endPath'):
            if cur:
                if op == 'closePath' and cur[0] != cur[-1]:
                    cur.append(cur[0])
                out.append(cur)
            cur = []
    return out


def signed(c):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(c, c[1:])) / 2


def stroke_width(area):
    '''mean stroke width of a monoline shape: area / half its perimeter'''
    return 2 * area.area / area.length


def centreline(area, w=None):
    '''the shape's medial axis as polylines (same units): Voronoi edges of the densified outline that lie inside,
    merged; the forks at stroke ends (spurs under ~1.2 widths off a junction) pruned; blobs (dots) -> a dash'''
    w = w or stroke_width(area)
    step = w / 4
    out = []
    for part in getattr(area, 'geoms', [area]):
        x0, y0, x1, y1 = part.bounds
        d = max(x1 - x0, y1 - y0)
        if d < 8 * w and part.area > 0.6 * d * d:              # a dot (bindu, anusvara, nukta): round and solid
            c = part.centroid
            out.append([(c.x - d * 0.25, c.y - d * 0.1), (c.x + d * 0.25, c.y + d * 0.1)])
            continue
        ring = shapely.segmentize(part.boundary, step)
        pts = MultiPoint(shapely.get_coordinates(ring))
        edges = shapely.get_parts(shapely.voronoi_polygons(pts, only_edges=True))
        inner = part.buffer(-w * 0.05)
        shapely.prepare(inner)
        edges = edges[shapely.contains(inner, edges)]
        lines = list(shapely.get_parts(shapely.line_merge(MultiLineString(list(edges)))))
        lines = prune(lines, 1.2 * w)
        merged = shapely.line_merge(MultiLineString(lines)) if lines else None
        for l in (shapely.get_parts(merged) if merged is not None else []):
            l = l.simplify(w * 0.08)
            if l.length > w * 0.5:
                out.append(list(l.coords))
    return out


def prune(lines, spur, rounds=4):
    '''drop dead-end lines shorter than `spur` that hang off a junction (degree >= 3), re-merge, repeat'''
    for _ in range(rounds):
        deg = {}
        key = lambda p: (round(p[0], 9), round(p[1], 9))
        for l in lines:
            for p in (l.coords[0], l.coords[-1]):
                deg[key(p)] = deg.get(key(p), 0) + 1
        keep, dropped = [], False
        for l in lines:
            a, b = deg[key(l.coords[0])], deg[key(l.coords[-1])]
            if l.length < spur and ((a == 1 and b >= 3) or (b == 1 and a >= 3)):
                dropped = True
                continue
            keep.append(l)
        if not dropped:
            break
        lines = list(shapely.get_parts(shapely.line_merge(MultiLineString(keep))))
    return lines


_THIN = {}


def plex(s, size, x=0.0, y=0.0, center=True, lang='hi'):
    '''s in Plex Sans Devanagari as single lines: em size `size` (mm), baseline y, centred on x (or from x) ->
    strokes (lists of points, y up), (u0, v0, u1, v1)'''
    if 'f' not in _THIN:
        _THIN['f'] = Face(PLEX_THIN)
    f = _THIN['f']
    key = (s, lang)
    if key not in _THIN:
        area, adv = f.area(s, lang)
        _THIN[key] = (centreline(area), adv)
    lines, adv = _THIN[key]
    dx = x - (adv * size / 2 if center else 0)
    st = [[(dx + px * size, y + py * size) for px, py in l] for l in lines]
    xs = [p[0] for q in st for p in q]
    ys = [p[1] for q in st for p in q]
    return st, (min(xs), min(ys), max(xs), max(ys))


# ---- proof sheet ----

SPELLINGS = [            # suggestions: Hindi, romanised, meaning
    ('1', 'नव वर्ष की शुभकामनाएँ', 'nav varsh kī shubhkāmnāeñ: best wishes for the New Year'),
    ('2', 'नए साल की शुभकामनाएँ', 'naye sāl kī shubhkāmnāeñ: the same, everyday words'),
    ('3', 'शुभ नव वर्ष', 'shubh nav varsh: Happy New Year (short, big on a card)'),
    ('4', 'नया साल मुबारक', 'nayā sāl mubārak: Happy New Year (casual, Urdu-flavoured)'),
    ('5', 'नव वर्ष मंगलमय हो', 'nav varsh mangalmay ho: may the New Year be auspicious'),
    ('6', 'खुशियों भरा नया साल', 'khushiyoñ bharā nayā sāl: a New Year full of joy'),
    ('7', 'बड़ा दिन मुबारक', 'baṛā din mubārak: Merry Christmas ("the Big Day", old North Indian name)'),
    ('8', 'क्रिसमस की शुभकामनाएँ', 'krismas kī shubhkāmnāeñ: Christmas greetings'),
]
FORMS = [
    ('a', 'वर्ष', 'hi', 'reph: र as the hook over ष (standard)'),
    ('b', 'वर्' + ZWJ + 'ष', 'hi', 'eyelash ra (र्‍, ZWJ): the Marathi-style half ra before ष'),
    ('c', 'वर्' + ZWNJ + 'ष', 'hi', 'visible halant र् + ष (no ligature)'),
    ('d', 'शुभ', 'hi', 'शु as the font draws it (compare fonts)'),
    ('e', 'एँ  एं', 'hi', 'chandrabindu vs anusvara'),
]


def path(contours, f):
    return ''.join('M' + ' L'.join('{:.3f},{:.3f}'.format(*f(p)) for p in c) + 'Z' for c in contours)


def proof():
    faces = {k: Face(v) for k, v in FONTS.items()}
    W, row, col0 = 430, 16.0, 42.0
    colw = (W - col0 - 4) / len(faces)
    body, y = [], 12.0
    t = lambda x, yy, s, sz=3.2, c='#444', a='start': body.append(
        f'<text x="{x:.1f}" y="{yy:.1f}" font-size="{sz}" fill="{c}" font-family="sans-serif" text-anchor="{a}">{s}</text>')
    t(4, y, 'Hindi greetings (rows) x fonts (columns). Pick a row, a font, and the forms below. Add हार्दिक (hārdik, heartfelt) before शुभकामनाएँ in 1, 2, 8 for warmer.', 4.2, '#000')
    y += 9
    for i, name in enumerate(faces):
        t(col0 + colw * i + colw / 2, y, name, 3.6, '#000', 'middle')
    y += 4
    for key, s, note in SPELLINGS:
        y += row
        t(4, y - 4, key, 6, '#c8102e')
        for j, ln in enumerate(textwrap.wrap(note, 36)):
            t(4, y + 1.2 + 2.5 * j, ln, 2.0)
        for i, (name, fc) in enumerate(faces.items()):
            size = 9.0
            cs, w = fc.contours(s, size)
            size = min(size, size * (colw - 6) / w)
            cs, w = fc.contours(s, size, center=True)
            cx = col0 + colw * i + colw / 2
            body.append(f'<path d="{path(cs, lambda p: (cx + p[0], y - p[1]))}" fill="#111" fill-rule="nonzero"/>')
        body.append(f'<line x1="4" x2="{W - 4}" y1="{y + 6:.1f}" y2="{y + 6:.1f}" stroke="#ddd" stroke-width="0.2"/>')
    y += 16
    t(4, y, 'Forms (ligature choices), large:', 4.2, '#000')
    y += 4
    for key, s, lang, note in FORMS:
        y += 20
        t(4, y - 6, key, 6, '#1f5fbf')
        for j, ln in enumerate(textwrap.wrap(note, 36)):
            t(4, y + 1.2 + 2.5 * j, ln, 2.0)
        for i, (name, fc) in enumerate(faces.items()):
            cs, w = fc.contours(s, 15.0, lang=lang)
            cx = col0 + colw * i + colw / 2
            body.append(f'<path d="{path(cs, lambda p: (cx - w / 2 + p[0], y - p[1]))}" fill="#111"/>')
        body.append(f'<line x1="4" x2="{W - 4}" y1="{y + 8:.1f}" y2="{y + 8:.1f}" stroke="#ddd" stroke-width="0.2"/>')
    H = y + 14
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H:.0f}mm" viewBox="0 0 {W} {H:.0f}">'
           f'<rect width="100%" height="100%" fill="#fff"/>' + ''.join(body) + '</svg>\n')
    OUT.mkdir(exist_ok=True)
    (OUT / 'deva-proof.svg').write_text(svg)
    subprocess.run(['rsvg-convert', '-d', '200', '-p', '200', '-o', str(OUT / 'deva-proof.png'), str(OUT / 'deva-proof.svg')], check=True)
    print(OUT / 'deva-proof.png')


def lines_proof():
    '''the centre lines (red) over the Thin and Light glyphs (grey), big, to check joins and stroke ends'''
    tests = ['नए साल की हार्दिक शुभकामनाएँ', 'Happy New Year 2027', 'वर्ष ड़ ं ँ']
    f, light = Face(PLEX_THIN), Face(FONTS['Plex Sans Light'])
    body, y, size = [], 0.0, 22.0
    for s in tests:
        y += size * 1.35
        cs, _ = light.contours(s, size, 5, 0)
        body.append(f'<path d="{path(cs, lambda p: (p[0], y - p[1]))}" fill="#ddd"/>')
        st, _ = plex(s, size, 5, 0, center=False)
        body += [f'<polyline points="{" ".join(f"{px:.3f},{y - py:.3f}" for px, py in q)}" stroke="#c8102e" '
                 f'stroke-width="0.25" fill="none" stroke-linecap="round"/>' for q in st]
        body += [f'<circle cx="{q[0][0]:.3f}" cy="{y - q[0][1]:.3f}" r="0.25" fill="#1f4aa8"/>' for q in st]
    W, H = 330, y + 12
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H:.0f}mm" viewBox="0 0 {W} {H:.0f}">'
           f'<rect width="100%" height="100%" fill="#fff"/>' + ''.join(body) + '</svg>\n')
    (OUT / 'deva-lines.svg').write_text(svg)
    subprocess.run(['rsvg-convert', '-d', '150', '-p', '150', '-o', str(OUT / 'deva-lines.png'), str(OUT / 'deva-lines.svg')], check=True)
    print(OUT / 'deva-lines.png', sum(len(plex(t, 1)[0]) for t in tests), 'strokes')


if __name__ == '__main__':
    if sys.argv[1:2] == ['proof']:
        proof()
    elif sys.argv[1:2] == ['lines']:
        lines_proof()
