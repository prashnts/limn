# Christmas cards 2026-12-08: a card run in limn_plot (user: the runs go through the UI). The run's art layers with the
# camera fit baked in (an SVG transform on each layer: the UI's placement has no stretch), its pens by file order on the
# UI's rack (no RFID), the job's purges in the purge band, every detail drawn (as plot_cards), and the sheet of the run
# before as the UI's "same sheet". The UI's job is saved first (.plot-data/saved/) and can be opened again.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/to_ui.py out/A1-vellum.svg --only "#..,#.." \
#   [--sheet out/plot/run-A1-vellum/sheet.json] [--old-fit] [--load]
# Without --load: builds the job, checks the baked SVG against plot_cards' fit (same strokes), loads nothing.
import base64
import json
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import plot_cards as PC  # noqa: E402
import register  # noqa: E402

UI = 'http://localhost:4221'
DATA = PC.P.DATA


def svg_matrix(m):
    '''the fit (template machine mm -> bed mm) as an SVG matrix() in the A5 page's mm (y down, page at SHEET)'''
    (a, b, c), (d, e, f) = m
    s0, s1, h = cards.a5.SHEET[0], cards.a5.SHEET[1], cards.a5.H
    return (a, -d, -b, e, a * s0 + b * (s1 + h) + c - s0, s1 + h - d * s0 - e * (s1 + h) - f)


def baked(art, m, out):
    k = svg_matrix(m)
    t = 'matrix({})'.format(','.join(f'{v:.7f}' for v in k))
    s = Path(art).read_text().replace('<g inkscape:groupmode="layer"', f'<g transform="{t}" inkscape:groupmode="layer"')
    out.write_text(s)
    return out


def job_for(svg, pens):
    base = json.loads((DATA / 'job.json').read_text())
    groups = {f'{p} {c}': {'tool': t} for c, t in pens.items() for p in ('stroke', 'fill')}
    order = list(dict.fromkeys(pens.values()))
    obj = dict(id=svg.stem, svg=f'cards/{svg.name}', groups=groups,
               placement=dict(x=cards.a5.SHEET[0], y=cards.a5.SHEET[1], rotate=0))
    return {**base, 'objects': [obj], 'program': [], 'pens': {}, 'tool_order': order,
            'tool_overrides': {t: {'small': 'draw', 'dense': 'exact'} for t in order},
            'purge': list(PC.PURGE), 'paper_purge': list(PC.PAPER_PURGE)}


def main():
    args = sys.argv[1:]
    src = Path(args[0]) if args[0].endswith('.svg') else cards.OUT / f'{args[0]}.svg'
    if not src.is_absolute() and not src.exists():
        src = HERE / src
    only = {c.strip().lower() for c in args[args.index('--only') + 1].split(',')} if '--only' in args else None
    said = {}       # --pens "41=mic-01@c8102e,42=std-perm@1e7b45": these holders, these pens (over the file order)
    if '--pens' in args:
        for item in args[args.index('--pens') + 1].split(','):
            h, rest = item.strip().split('=')
            pen, c = rest.split('@')
            said[h] = (pen, '#' + c.lstrip('#').lower())
        only = {c for _, c in said.values()}
    fit = register.latest()
    age = time.time() - float(fit.get('ended') or fit.get('started') or 0)
    if age > PC.FIT_MAX_AGE and '--old-fit' not in args:
        raise SystemExit(f'the camera fit is {age / 60:.0f} min old: --old-fit if the sheet has not moved since')
    m = fit['fit']['matrix']
    art, colours = PC.art_only(src, only)
    holders = PC.job_machine(PC.Job(**json.loads((DATA / 'job.json').read_text()))).holders
    if said:
        here = PC.occupied()
        tags = {h: dict(pen=p, color=c, name=f"{p} {cards.PALETTE[c][0].split()[-1]}", here=True, stale=False,
                        declared=True) for h, (p, c) in sorted(said.items())}
        missing = [f'{t["name"]} (holder {h} is empty)' for h, t in tags.items() if int(h) not in here]
        colours = [c for c in colours if c in {t['color'] for t in tags.values()}]
        pens, _ = PC.pens_for(colours, tags, holders)
        pens = dict(sorted(pens.items(), key=lambda kv: kv[1]))           # plotted in holder order
    else:
        _, missing = PC.pens_for(colours, PC.by_order(colours, holders, PC.occupied()), holders)
        tags = PC.by_order(colours, holders)
        pens, _ = PC.pens_for(colours, tags, holders)
    print('load:', ', '.join(f"{h} {t['name']}" for h, t in tags.items()), '| fit', round(age / 60), 'min old')
    if missing:
        if '--load' in args:
            raise SystemExit(f'missing: {missing}')
        print('not in yet:', missing)
    out = PC.OUT / f'{src.stem}-{"-".join(c[1:] for c in colours)}-ui.svg'
    baked(art, m, out)
    # the check: the baked SVG, plotted with no fit, against the art through the fit (plot_cards' way)
    a, _ = PC.build(art, pens, tags)
    a = PC.through(a, m)
    b, _ = PC.build(out, pens, tags)

    def strokes(steps):
        '''each path, the end with the lower coordinates first, sorted: the order and direction the planner picks
        may differ between the two (2026-12-09: crosses' arms, equal either way, came out reversed: "5 mm off");
        a closed path from its lowest corner, the way round with the lower second point (where it enters it too)'''
        got = []
        for s in steps:
            for path in s['paths']:
                q = [tuple(p[:2]) for p in path]
                if len(q) > 2 and np.allclose(q[0], q[-1], atol=1e-3):
                    ring = q[:-1]
                    i = min(range(len(ring)), key=lambda k: np.round(ring[k], 2).tolist())
                    ring = ring[i:] + ring[:i]
                    back = [ring[0]] + ring[1:][::-1]
                    ring = min(ring, back, key=lambda r: np.round(r[1], 2).tolist())
                    q = ring + [ring[0]]
                got.append(q if q[0] <= q[-1] else q[::-1])
        return sorted(got, key=lambda q: (len(q), np.round(q, 2).ravel().tolist()))
    sa, sb = strokes(a), strokes(b)
    if [len(q) for q in sa] != [len(q) for q in sb]:
        raise SystemExit(f'the baked SVG slices differently: {len(sa)} vs {len(sb)} paths')
    pa = np.array([p for q in sa for p in q])
    pb = np.array([p for q in sb for p in q])
    # order-free: each point's distance to the other side's nearest (2026-12-10, B1 run 2: the sort above rounds to
    # 0.01 mm, the fit's 0.003 noise flipped two near-equal spiral/needle strokes -> "8.9 mm off" for one geometry)
    near = lambda u, v: max(float(np.sqrt(((v - p) ** 2).sum(axis=1)).min()) for p in u)
    err = max(near(pa, pb), near(pb, pa))
    print(f'baked vs fit: {len(pa)} points, max {err:.4f} mm')
    if err > 0.01:
        raise SystemExit('the baked SVG is off the fit')
    job = job_for(out, pens)
    sheet = Path(args[args.index('--sheet') + 1]) if '--sheet' in args else None
    if '--load' not in args:
        print('ok: --load to put it in limn_plot', '(and the sheet)' if sheet else '')
        return
    saved = DATA / 'saved'
    saved.mkdir(exist_ok=True)
    r = requests.get(f'{UI}/api/job/file', timeout=30)
    r.raise_for_status()
    keep = saved / f"ui-job-{time.strftime('%Y%m%d-%H%M%S')}.limnplot.json"
    keep.write_bytes(r.content)
    body = json.dumps({'format': 'limn-plot-job', 'version': 1, 'saved': time.strftime('%Y-%m-%dT%H:%M:%S'), 'job': job,
                       'files': {job['objects'][0]['svg']: base64.b64encode(out.read_bytes()).decode()}, 'fonts': {}})
    r = requests.post(f'{UI}/api/job/file', files={'file': ('card.limnplot.json', body, 'application/json')}, timeout=60)
    if r.status_code != 200:
        raise SystemExit(f'limn_plot refused the job: {r.status_code} {r.text[:300]}')
    for h, t in tags.items():
        r = requests.put(f'{UI}/api/rack/{h}', json={'pen': t['pen'], 'color': t['color'], 'name': t['name'][:20]}, timeout=10)
        r.raise_for_status()
    if sheet:
        live = DATA / 'live' / 'sheet.json'
        if live.exists():
            shutil.copy2(live, live.with_name(f"sheet-{time.strftime('%Y%m%d-%H%M%S')}.json"))
        shutil.copy2(sheet, live)
    print(f'loaded in limn_plot (old job saved: {keep}); rack {", ".join(tags)}; same sheet from {sheet}')


if __name__ == '__main__':
    main()
