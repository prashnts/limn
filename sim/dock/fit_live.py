# Fit the sim to the 2026-12-08 live data (dock.live), in stages, every candidate's passes in one pool:
#   a0   the head's x stiffness (shared; the machine's plate wall rises ~1.7 N/mm, v2's head 8 N/mm) on slot 41
#   a    each slot's truth from its empty approaches: mate X, slot height, pitch (43 sloped ~0.3 mm over 2 mm)
#   b    rides + returns: the shared magnet law (pull in, height alignment, reach), the head's z stiffness and
#        sag, each slot's magnet gap (the magnets are the same 10x5x1 everywhere, user 12-08)
# -> build/fit/live-<stage>.json; the best numbers printed; `python -m dock.live` replays them.
#
#   python -m dock.fit_live a0|a|b
import itertools
import json
import sys
import time
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from .live import SLOTS, error, measured, run_pass

OUT = Path(__file__).resolve().parents[1] / 'build' / 'fit'


def run(jobs):
    with Pool(30) as pool:
        return pool.map(run_pass, jobs, chunksize=1)


def score(results):
    errs = [error(r) for r in results]
    if any(e is None for e in errs):
        return 1e9
    return float(np.sqrt(np.mean(np.square(errs))))


def evaluate(candidates):
    '''candidates: [(key, [jobs])] -> {key: (score, [results])}, all jobs in one pool.'''
    flat, spans = [], []
    for key, jobs in candidates:
        spans.append((key, len(flat), len(flat) + len(jobs)))
        flat += jobs
    t0 = time.time()
    res = run(flat)
    print(f'  {len(flat)} runs in {time.time() - t0:.0f} s')
    return {key: (score(res[a:b]), res[a:b]) for key, a, b in spans}


def approach_jobs(slot, s, card):
    return [('approach', slot, p, card, s) for p in measured(slot)['approach']]


def save(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'live-{name}.json').write_text(json.dumps(data, indent=1, default=str))


def stage_a0():
    cands = []
    for kx, dlx, dz in itertools.product((1.5, 2.5, 4.0, 8.0), (-0.6, -0.4, -0.2, 0.0), (-0.1, 0.0, 0.1)):
        s = replace(SLOTS[41], lock_x=SLOTS[41].lock_x + dlx, z=SLOTS[41].z + dz)
        cands.append(((kx, dlx, dz), approach_jobs(41, s, {'head__x_stiffness_N_per_mm': kx})))
    out = evaluate(cands)
    ranked = sorted((v[0], k) for k, v in out.items())
    for e, k in ranked[:10]:
        print(f'  rms {e:6.1f} g  head x {k[0]} N/mm  mate {SLOTS[41].lock_x + k[1]:.2f}  z {SLOTS[41].z + k[2]:.2f}')
    save('a0', [{'rms': e, 'x_stiffness': k[0], 'dlock': k[1], 'dz': k[2]} for e, k in ranked])
    return ranked[0][1][0]


def stage_a(kx, slots=(41, 42, 43, 44, 45)):
    card = {'head__x_stiffness_N_per_mm': kx}
    best = {}
    for rnd, (lx_step, z_step, pitches) in enumerate(((0.2, 0.1, (-1.0, 0.0, 1.0)), (0.1, 0.05, None))):
        cands = []
        for slot in slots:
            base = best.get(slot, (None, SLOTS[slot].lock_x, SLOTS[slot].z, 0.0))
            ps = pitches if pitches is not None else (base[3] - 0.5, base[3], base[3] + 0.5)
            if slot != 43 and pitches is not None:
                ps = (0.0,)
            for dl, dz, pitch in itertools.product((-2, -1, 0, 1, 2), (-2, -1, 0, 1, 2), ps):
                lx, z = base[1] + dl * lx_step, base[2] + dz * z_step
                s = replace(SLOTS[slot], lock_x=round(lx, 3), z=round(z, 3))
                c = dict(card, errors__holder_pitch_deg=pitch) if pitch else card
                cands.append(((slot, round(lx, 3), round(z, 3), pitch), approach_jobs(slot, s, c)))
        out = evaluate(cands)
        for slot in slots:
            mine = sorted((v[0], k) for k, v in out.items() if k[0] == slot)
            e, k = mine[0]
            best[slot] = (e, k[1], k[2], k[3])
            print(f'  round {rnd}: slot {slot}: rms {e:6.1f} g  mate {k[1]:.2f}  z {k[2]:.2f}  pitch {k[3]}')
    save('a', {'x_stiffness': kx, 'slots': {s: {'rms': v[0], 'lock_x': v[1], 'z': v[2], 'pitch': v[3]}
                                             for s, v in best.items()}})
    return best


def stage_a3():
    '''Round 2: each slot's truth again with stage b's card (the stiff head, the magnets), the head's z stiffness
    shared across the slots' approaches.'''
    a = json.loads((OUT / 'live-a2.json').read_text())
    bb = json.loads((OUT / 'live-b.json').read_text())
    kx, clear = a['x_stiffness'], a['pin_clearance']
    kzs = (3.0, 4.5, 6.0)
    cands = []
    for kz in kzs:
        for k, v in a['slots'].items():
            slot = int(k)
            ps = (v['pitch'] - 0.25, v['pitch'], v['pitch'] + 0.25) if slot == 43 else (v['pitch'],)
            gap = bb['gaps'].get(k, bb['gaps'].get(slot, 0.0))
            for dl, dz, pitch in itertools.product((-0.1, 0.0, 0.1), (-0.1, -0.05, 0.0, 0.05, 0.1), ps):
                s = replace(SLOTS[slot], lock_x=round(v['lock_x'] + dl, 3), z=round(v['z'] + dz, 3))
                card = {**FIXED_B, **bb['shared'], 'head__x_stiffness_N_per_mm': kx, 'key__pin_clearance_mm': clear,
                        'head__z_stiffness_N_per_mm': kz, 'dock__magnet_gap_mm': gap}
                if pitch:
                    card['errors__holder_pitch_deg'] = pitch
                cands.append(((kz, slot, s.lock_x, s.z, pitch), approach_jobs(slot, s, card)))
    out = evaluate(cands)
    per = {}
    for kz in kzs:
        best = {}
        for key, (e, _) in out.items():
            if key[0] == kz and (key[1] not in best or e < best[key[1]][0]):
                best[key[1]] = (e, key[2], key[3], key[4])
        per[kz] = (float(np.sqrt(np.mean([b[0] ** 2 for b in best.values()]))), best)
        print(f'  head z {kz}: rms {per[kz][0]:.1f} g  ' + '  '.join(f'{s}:{b[0]:.0f}' for s, b in sorted(best.items())))
    kz = min(per, key=lambda k: per[k][0])
    best = per[kz][1]
    for s, b in sorted(best.items()):
        print(f'  slot {s}: rms {b[0]:.1f} g  mate {b[1]:.2f}  z {b[2]:.2f}  pitch {b[3]}')
    save('a2', {'x_stiffness': kx, 'pin_clearance': clear, 'z_stiffness': kz,
                'slots': {s: {'rms': b[0], 'lock_x': b[1], 'z': b[2], 'pitch': b[3]} for s, b in best.items()}})


def stage_a2():
    '''v3 model (the K-Pin block on the key, the plate's relief): the pin's clearance (one tool, one pin: shared)
    with each slot's truth refined around stage a.'''
    a = json.loads((OUT / 'live-a.json').read_text())
    kx = a['x_stiffness']
    clears = (0.05, 0.15, 0.25, 0.35)
    cands = []
    for c in clears:
        for k, v in a['slots'].items():
            slot = int(k)
            ps = (v['pitch'] - 0.25, v['pitch'], v['pitch'] + 0.25) if slot == 43 else (v['pitch'],)
            for dl, dz, pitch in itertools.product((-0.1, 0.0, 0.1), (-0.05, 0.0, 0.05), ps):
                s = replace(SLOTS[slot], lock_x=round(v['lock_x'] + dl, 3), z=round(v['z'] + dz, 3))
                card = {'head__x_stiffness_N_per_mm': kx, 'key__pin_clearance_mm': c}
                if pitch:
                    card['errors__holder_pitch_deg'] = pitch
                cands.append(((c, slot, s.lock_x, s.z, pitch), approach_jobs(slot, s, card)))
    out = evaluate(cands)
    per_c = {}
    for c in clears:
        best = {}
        for key, (e, _) in out.items():
            if key[0] != c:
                continue
            if key[1] not in best or e < best[key[1]][0]:
                best[key[1]] = (e, key[2], key[3], key[4])
        per_c[c] = (float(np.sqrt(np.mean([b[0] ** 2 for b in best.values()]))), best)
        print(f'  clearance {c}: rms {per_c[c][0]:.1f} g  ' + '  '.join(f'{s}:{b[0]:.0f}' for s, b in sorted(best.items())))
    c = min(per_c, key=lambda k: per_c[k][0])
    best = per_c[c][1]
    for s, b in sorted(best.items()):
        print(f'  slot {s}: rms {b[0]:.1f} g  mate {b[1]:.2f}  z {b[2]:.2f}  pitch {b[3]}')
    save('a2', {'x_stiffness': kx, 'pin_clearance': c, 'slots': {s: {'rms': b[0], 'lock_x': b[1], 'z': b[2], 'pitch': b[3]}
                                                                   for s, b in best.items()}})


SHARED_B = {      # start, candidates (the old push-back law off: the magnets' height alignment replaces it)
    'dock__magnet_pull_N': (0.5, (0.5, 1.0, 2.0, 3.0)),
    'dock__magnet_reach_mm': (3.0, (2.0, 3.0, 5.0)),
    'dock__magnet_z_N_per_mm': (2.0, (0.5, 0.75, 1.0, 1.5, 2.0)),
    'dock__magnet_z_onset_mm': (5.2, (4.0, 5.2, 6.5)),
    'head__carried_sag_mm': (0.15, (0.05, 0.1, 0.15, 0.3)),
    'head__z_stiffness_N_per_mm': (3.0, (2.0, 3.0, 4.5, 6.0)),
}
FIXED_B = {'dock__cradle_N_per_mm': 0.0, 'dock__cradle_per_mm_height': 0.0}
STAYED_PENALTY = 150.0


def slots_after_a():
    f = OUT / 'live-a2.json'
    a = json.loads((f if f.exists() else OUT / 'live-a.json').read_text())
    out = {}
    for k, v in a['slots'].items():
        out[int(k)] = (replace(SLOTS[int(k)], lock_x=v['lock_x'], z=v['z']), v['pitch'])
    return a['x_stiffness'], out, a.get('pin_clearance')


def b_jobs(slot, s, pitch, card):
    m = measured(slot)
    c = dict(card)
    if pitch:
        c['errors__holder_pitch_deg'] = pitch
    jobs = []
    if m['ride']:
        jobs.append(('ride', slot, {'z': m['ride']['z'], 'rows': m['ride']['rows'], 'switch_x': m['ride'].get('switch_x')}, c, s))
    jobs += [('return', slot, r, c, s) for r in m['returns']]
    return jobs


def b_score(results):
    e = []
    for r in results:
        x = error(r)
        if x is None:
            return 1e9
        if r['kind'] == 'return' and bool(r['sim'].get('stayed')) != bool(r['machine'].get('stayed')):
            x += STAYED_PENALTY
        e.append(x)
    return float(np.sqrt(np.mean(np.square(e))))


def stage_b(sweeps=2):
    kx, slots, clear = slots_after_a()
    shared = {k: v[0] for k, v in SHARED_B.items()}
    gaps = {s: 0.0 for s in slots}
    fb = OUT / 'live-b.json'
    if fb.exists():                     # round 2: from round 1's numbers
        prev = json.loads(fb.read_text())
        shared.update(prev['shared'])
        gaps.update({int(k): v for k, v in prev['gaps'].items()})
        a2 = json.loads((OUT / 'live-a2.json').read_text())
        if a2.get('z_stiffness'):
            shared['head__z_stiffness_N_per_mm'] = a2['z_stiffness']

    def card_for(sh, slot, gap):
        c = {**FIXED_B, **sh, 'head__x_stiffness_N_per_mm': kx, 'dock__magnet_gap_mm': gap}
        if clear is not None:
            c['key__pin_clearance_mm'] = clear
        return c

    def total(sh, gp):
        cands = [((slot,), b_jobs(slot, s, pitch, card_for(sh, slot, gp[slot]))) for slot, (s, pitch) in slots.items()]
        return cands
    history = []
    for sweep in range(sweeps):
        # the gaps, per slot, all in one batch
        cands = []
        for slot, (s, pitch) in slots.items():
            for g in (-1.0, -0.5, 0.0, 0.5, 1.0, 2.0):
                cands.append(((slot, g), b_jobs(slot, s, pitch, card_for(shared, slot, g))))
        flat = {}
        for key, jobs in cands:
            flat[key] = jobs
        out = evaluate(cands)
        for slot in slots:
            ranked = sorted((b_score(out[(slot, g)][1]), g) for g in (-1.0, -0.5, 0.0, 0.5, 1.0, 2.0))
            gaps[slot] = ranked[0][1]
            print(f'  sweep {sweep}: slot {slot} gap {gaps[slot]:+.1f} mm  rms {ranked[0][0]:.1f} g')
        # each shared number in turn, the others held
        for name, (_, values) in SHARED_B.items():
            cands = []
            for v in values:
                sh = dict(shared, **{name: v})
                jobs = []
                for slot, (s, pitch) in slots.items():
                    jobs += b_jobs(slot, s, pitch, card_for(sh, slot, gaps[slot]))
                cands.append(((name, v), jobs))
            out = evaluate(cands)
            ranked = sorted((b_score(out[(name, v)][1]), v) for v in values)
            shared[name] = ranked[0][1]
            history.append({'sweep': sweep, 'name': name, 'ranked': ranked})
            print(f'  sweep {sweep}: {name} = {shared[name]}  rms {ranked[0][0]:.1f} g   ({", ".join(f"{v}:{e:.0f}" for e, v in ranked)})')
        save('b', {'x_stiffness': kx, 'shared': shared, 'gaps': gaps, 'history': history})
    return shared, gaps


def stage_show(out_dir=None):
    '''Every pass replayed with the fitted truths and card -> live.json + live.png (dock.live.plot).'''
    from .live import OUT as LIVE_OUT, plot
    kx, slots, clear = slots_after_a()
    fb = OUT / 'live-b.json'
    b = json.loads(fb.read_text()) if fb.exists() else {'shared': {}, 'gaps': {}}
    jobs = []
    for slot, (s, pitch) in slots.items():
        card = {**FIXED_B, **b['shared'], 'head__x_stiffness_N_per_mm': kx,
                'dock__magnet_gap_mm': b['gaps'].get(str(slot), b['gaps'].get(slot, 0.0))}
        if clear is not None:
            card['key__pin_clearance_mm'] = clear
        if pitch:
            card['errors__holder_pitch_deg'] = pitch
        jobs += approach_jobs(slot, s, card) + b_jobs(slot, s, 0.0, card)
    res = run(jobs)
    out = Path(out_dir) if out_dir else LIVE_OUT / 'fit'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'live.json').write_text(json.dumps(res, default=float))
    for r in res:
        e = error(r)
        print(r['kind'], r['slot'], f"Z{r['z']:.2f}" if r.get('z') else '', 'ERR' if e is None else f'rms {e:.1f} g',
              '' if r['kind'] != 'return' else f"in {r['machine']['in_g']:+.0f}/{r['sim'].get('in_g', float('nan')):+.0f} "
              f"out {r['machine']['out_g']:+.0f}/{r['sim'].get('out_g', float('nan')):+.0f} stayed {r['sim'].get('stayed')}")
    print(plot(res, out))


# 2026-12-08: the user's build: S faces the centre on the rack's and the tool's magnets -> across each gap S|N: attract (+1)
GRID_M = list(itertools.product((1.0,), (0.6, 0.8, 1.0, 1.3), (0.0, 1.0, 2.0, 3.0), (-1.5, -1.0, -0.5, 0.0), (0.3, 0.8)))


def stage_m(slots=(41,)):
    '''v3b: the real magnets. Polarity, Br, the holder magnets' offsets (x, z) and the head's groove pull, on the
    rides and returns (stays scored).'''
    kx, sl, clear = slots_after_a()
    base = {'head__x_stiffness_N_per_mm': kx, 'key__pin_clearance_mm': clear, 'head__z_stiffness_N_per_mm': 3.0,
            'head__carried_sag_mm': 0.1, 'dock__cradle_N_per_mm': 0.0, 'dock__cradle_per_mm_height': 0.0,
            'dock__magnet_model': 'cuboid', 'head_magnets__model': 'groove'}
    grid = GRID_M
    cands = []
    for pol, br, dx, dz, hp in grid:
        card = dict(base, dock__magnet_polarity=pol, dock__magnet_Br_T=br, dock__magnet_dx_mm=dx, dock__magnet_dz_mm=dz,
                    head_magnets__pull_N=hp)
        jobs = []
        for slot in slots:
            s, pitch = sl[slot]
            jobs += b_jobs(slot, s, pitch, card)
        cands.append(((pol, br, dx, dz, hp), jobs))
    out = evaluate(cands)
    ranked = sorted((b_score(v[1]), k) for k, v in out.items())
    for e, k in ranked[:12]:
        print(f'  rms {e:6.1f}  pol {k[0]:+.0f} Br {k[1]} dx {k[2]:+.1f} dz {k[3]:+.1f} head pull {k[4]}')
    for pol in sorted({k[0] for _, k in ranked}):
        best = min((x for x in ranked if x[1][0] == pol), key=lambda x: x[0])
        r = out[best[1]][1]
        print(f'  best with polarity {pol:+.0f}: rms {best[0]:.1f}', [(x['kind'], round(error(x) or -1, 1),
              x['sim'].get('stayed') if x['kind'] == 'return' else '') for x in r])
    save('m', [{'rms': e, 'polarity': k[0], 'Br': k[1], 'dx': k[2], 'dz': k[3], 'head_pull': k[4]} for e, k in ranked])


def main(stage):
    if stage == 'a0':
        stage_a0()
    elif stage == 'a':
        a0 = json.loads((OUT / 'live-a0.json').read_text())[0]
        stage_a(a0['x_stiffness'])
    elif stage == 'a3':
        stage_a3()
    elif stage == 'a2':
        stage_a2()
    elif stage == 'b':
        stage_b()
    elif stage == 'm':
        stage_m()
    elif stage == 'show':
        stage_show(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        raise SystemExit(f'unknown stage {stage}')


if __name__ == '__main__':
    main(sys.argv[1])
