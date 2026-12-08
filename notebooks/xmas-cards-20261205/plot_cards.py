# Christmas cards 2026-12-05: a card's lines plotted over its printed half. The card SVG's art layers only (no
# crop ticks, no registration rings: the print carries the registration), the colours in layer order to holders 41,
# 42, .. (no RFID since 2026-12-08; --only picks a run's colours, file order kept), every stroke through the camera's
# fit (register.py) onto the print.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/plot_cards.py A1 [--fit <fit.json>] [--only "#c9a227,..."]
#   [--nudge dx,dy] [--old-fit] [--demo-tags] [--go [--resume | --same] [--demo]]
# 2026-12-05 T1 test (Micron red): the plot sat 0.23 mm -X of the print everywhere (spread 0.04/0.07): --nudge 0.23,0
# Without --go: slices, maps the pens, checks the reach, writes the preview (out/plot) and the estimate.
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'xmas-cards-20261115'))
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import plot_a5 as P  # noqa: E402  (the 11-20 card's helpers: tags, check, preview, estimate)
from plot import live as lv  # noqa: E402
from plot.emit import job_machine, plot  # noqa: E402
from plot.job import Job, Obj, Placement  # noqa: E402

OUT = cards.OUT / 'plot'
KIND = {'Micron': 'mic-01', 'Lumocolor': 'std-perm', 'Stabilo': 'stb-88', 'Posca': 'pc-1mr'}
# the job's purge areas lie on the A5 sheet (2026-12-05: prime lines + figure eights landed inside the card): here
# they go to the purge band over the card (Y150+, the print ends at Y149), left of the strip, under marks 40/41 (Y170.5)
PURGE, PAPER_PURGE = (8.0, 159.0, 78.0, 168.0), (8.0, 151.5, 78.0, 157.5)
FIT_MAX_AGE = 20 * 60          # s: an older fit is most likely another sheet's


def art_only(src, only=None):
    '''the card SVG with its art layers only (the guides, marks and empty layers out); only: these colours'''
    s = Path(src).read_text()
    keep = []
    for m in re.finditer(r'<g inkscape:groupmode="layer"[^>]*inkscape:label="([^"]*)"[^>]*>(.*?)</g>\n', s, re.S):
        hx = m.group(1).split()[-1].lower()
        if hx in cards.PALETTE and m.group(2) and (not only or hx in only):
            keep.append(m.group(0))
    head = s[:s.index('>', s.index('<svg')) + 1]
    out = OUT / f'{Path(src).stem}-art.svg'
    OUT.mkdir(parents=True, exist_ok=True)
    out.write_text(head + '\n' + ''.join(keep) + '</svg>\n')
    return out, [re.search(r'label="[^"]* (#[0-9a-f]{6})"', k).group(1) for k in keep]


def by_order(colours, holders, occupied=None):
    '''No RFID (user 2026-12-08): the file's colours in their layer order go to the holders in order (41, 42, ..),
    each the pen its layer names (Micron -> mic-01, ...). occupied: the holders' switches (None: a dry run, all here)'''
    out = {}
    for h, c in zip(holders, colours):
        brand = cards.PALETTE[c][0].split()[0].split('/')[0]
        out[str(h)] = dict(pen=KIND[brand], color=c, name=cards.PALETTE[c][0], here=occupied is None or h in occupied,
                           stale=False, declared=True)
    return out


def occupied():
    st = P.requests.get(f'{P.URL}/printer/objects/query', params={'limn': 'tool_holder'}, timeout=5).json()
    return set(st['result']['status']['limn']['tool_holder']['occupied'] or ())


def pens_for(colours, tags, holders):
    '''colour -> tool id (T<i> = the i-th holder); what isn't there (a holder empty, or more colours than holders)'''
    tid = {str(h): f'T{i}' for i, h in enumerate(holders)}
    got, missing = {}, []
    for c in colours:
        hit = [h for h, t in tags.items() if (t.get('color') or '').lower() == c and h in tid]
        if hit and tags[hit[0]].get('here'):
            got[c] = tid[hit[0]]
        else:
            missing.append(f'{cards.PALETTE[c][0]} {c}' + (f' (holder {hit[0]} is empty)' if hit else ' (no holder left)'))
    return got, missing


def build(svg, pens, tags):
    base = json.loads((P.DATA / 'job.json').read_text())
    groups = {f'{p} {c}': {'tool': t} for c, t in pens.items() for p in ('stroke', 'fill')}
    order = sorted(pens.values(), key=lambda t: list(pens.values()).index(t))
    obj = Obj(id=svg.stem, svg=str(svg), groups=groups, placement=Placement(x=cards.a5.SHEET[0], y=cards.a5.SHEET[1]))
    keep = {t: {'small': 'draw', 'dense': 'exact'} for t in pens.values()}     # cards: every detail is meant
    job = Job(**{**base, 'objects': [obj.model_dump()], 'program': [], 'tool_order': order, 'tool_overrides': keep,
                 'purge': PURGE, 'paper_purge': PAPER_PURGE})
    job._root = HERE
    r, _ = plot(job, tags=tags)
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:3]}')
    return lv.job_steps(r), r.problems


def through(steps, m, nudge=(0.0, 0.0)):
    '''every point through the fit (template machine mm -> bed mm), then nudged (bed mm)'''
    (a, b, c), (d, e, f) = m
    for s in steps:
        s['paths'] = [[(a * x + b * y + c + nudge[0], d * x + e * y + f + nudge[1]) for x, y in p] for p in s['paths']]
    return steps


def main():
    args = sys.argv[1:]
    name = next(a for a in args if not a.startswith('--') and args[args.index(a) - 1] not in ('--fit', '--only', '--nudge'))
    src = Path(name) if name.endswith('.svg') else cards.OUT / f'{name}.svg'
    only = {c.strip().lower() for c in args[args.index('--only') + 1].split(',')} if '--only' in args else None
    fit = json.loads(Path(args[args.index('--fit') + 1]).read_text()) if '--fit' in args else None
    import register
    if fit is None:
        fit = register.latest()
        age = time.time() - float(fit.get('ended') or fit.get('started') or 0) if fit else None
        if fit and age > FIT_MAX_AGE and '--old-fit' not in args:
            raise SystemExit(f'the camera fit is {age / 60:.0f} min old: run register.py for the sheet on the frame '
                             '(or --old-fit)')
    if not fit or not fit.get('fit'):
        raise SystemExit('no camera fit: run register.py with the printed half on the frame')
    nudge = tuple(float(v) for v in args[args.index('--nudge') + 1].split(',')) if '--nudge' in args else (0.0, 0.0)
    svg, colours = art_only(src, only)
    base = json.loads((P.DATA / 'job.json').read_text())
    job = Job(**base)
    job._root = HERE
    holders = job_machine(job).holders
    tags = by_order(colours, holders, None if '--demo-tags' in args else occupied())
    print('load:', ', '.join(f"{h} {t['name']}" for h, t in tags.items()))
    pens, missing = pens_for(colours, tags, holders)
    if missing:
        raise SystemExit(f'missing: {missing}: put them in, or --only fewer colours')
    steps, problems = build(svg, pens, tags)
    steps = through(steps, fit['fit']['matrix'], nudge)
    P.check(steps)
    est, n = P.seconds(steps)
    P.preview(steps, OUT / f'{src.stem}-preview.png', trim=cards.a5.TRIM)
    print('fit rms', fit['fit']['rms'], 'problems', [p for p in problems if not p.startswith('ink:')][:8])
    for s in steps:
        print(s['call'], s['holder'], s['name'], 'press', s['press'], 'feed', s['feed'], len(s['paths']), 'strokes')
    print(f"{n} strokes, {lv.touch_preview(steps)['touches']} touches, ~{est / 60:.1f} min -> {OUT / (src.stem + '-preview.png')}")
    if '--go' not in args:
        return
    if '--demo-tags' in args:
        raise SystemExit('--demo-tags: a dry run only')
    t0 = time.monotonic()

    def progress(l):
        if l.done % 20 == 0:
            print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total} {l.touches}', flush=True)
    strip = lv.load_strip(P.DATA / 'xy' / 'strip.json')
    run = OUT / f'run-{src.stem}'
    run.mkdir(parents=True, exist_ok=True)
    same = '--resume' in args or '--same' in args
    live, log = lv.plot_job(lv.Moonraker(P.URL), steps, lv.Settings(xy_side=True, demo='--demo' in args), run, new=not same,
                            strip=strip, resume='--resume' in args, progress=progress)
    print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)


if __name__ == '__main__':
    main()
