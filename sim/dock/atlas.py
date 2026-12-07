# Many cases, run in parallel: each a flow (pick or return) on a holder, with the holder's calibration off by
# (dx, dy, dz), the tool started docked or carried, and any card numbers changed. -> one row per case: the
# verdict and the margins (outcome.judge), with the case's own fields.
#
#   rows = run_cases([Case(flow='macro', act='return'), ...])      # all cores
#   python -m dock.atlas <grid name> [--out build/atlas/<name>.json]
import json
import os
import sys
import time
from dataclasses import dataclass, field, asdict, replace
from multiprocessing import Pool
from pathlib import Path

from .frames import HOLDERS
from .outcome import judge
from .params import load
from .run import Sim, SimError
from .sequences import FLOWS

OUT = Path(__file__).resolve().parents[1] / 'build' / 'atlas'


@dataclass(frozen=True)
class Case:
    flow: str = 'proposed'
    act: str = 'return'
    holder: int = 41
    dx: float = 0.0             # mm: the holder really sits this far off its saved calibration
    dy: float = 0.0
    dz: float = 0.0
    zc: float = None            # the carried Z the flow uses (None: the saved one)
    z: float = None             # the pick Z the flow uses
    card: tuple = ()            # (('cam__overlap_flat_mm', 0.25), ...): numbers changed on the card
    args: tuple = ()            # the flow's own arguments ((name, value), ...)
    tag: str = ''


def _holders(case):
    saved = HOLDERS[case.holder]
    if case.zc is not None or case.z is not None:
        saved = replace(saved, zc=saved.zc if case.zc is None else case.zc, z=saved.z if case.z is None else case.z)
    base = HOLDERS[case.holder]
    truth = replace(base, lock_x=base.lock_x + case.dx, y=base.y + case.dy, z=base.z + case.dz,
                    zc=base.zc + case.dz)
    return saved, truth


def run_case(case: Case):
    p = load().but(**dict(case.card)) if case.card else load()
    saved, truth = _holders(case)
    start = 'docked' if case.act == 'pick' else 'carried'
    t0 = time.time()
    try:
        sim = Sim(params=p, holder=saved, truth=truth, start=start)
        if case.flow == 'bench_unlock' and case.tag.startswith('b') and not case.args:
            log = FLOWS[case.flow](sim, case.act, back=float(case.tag[1:]))
        else:
            log = FLOWS[case.flow](sim, case.act, **dict(case.args))
        verdict = judge(sim, case.act, log)
        verdict['slips'] = sim.drive.slips
        verdict['k_log'] = sim.k_log
    except SimError as e:
        verdict = {'verdict': 'unstable', 'error': str(e)}
    verdict['wall_s'] = round(time.time() - t0, 2)
    return {**asdict(case), **{k: v for k, v in verdict.items() if k != 'end'}, 'end': verdict.get('end')}


def run_cases(cases, workers=None):
    workers = workers or max(1, (os.cpu_count() or 2) - 2)
    with Pool(workers) as pool:
        return pool.map(run_case, cases, chunksize=1)


def save(rows, name):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'{name}.json'
    tmp = path.with_suffix('.json.part')
    tmp.write_text(json.dumps(rows, default=str))
    tmp.replace(path)
    return path


# -- the atlas: the grids -------------------------------------------------------------------------------------

FLOW_NAMES = ('old_macro', 'macro', 'ext', 'proposed')


def grid():
    '''The cases the atlas runs (2026-12-07), each a question the user asked:
    calibration   the holder off its saved numbers along X (dx) and Z (dz), every flow, pick and return
    overlap       the tool's key overlap (a K that closes partly: 0.45 like the knife holder), every flow
    pogo          the plate's pins on pads (they push) or in slots
    mass          heavier tools (a pen in th7: +15 g; the knife holder: +35 g)
    carry         after a pick off by dx, fast moves at max_accel: does the tool stay seated or drop?'''
    cases = []
    for flow in FLOW_NAMES:
        for act in ('pick', 'return'):
            for dx in (-1.0, -0.5, 0.0, 0.5, 1.0, 1.8):
                for dz in (-0.3, 0.0, 0.3):
                    cases.append(Case(flow=flow, act=act, dx=dx, dz=dz, tag='calibration'))
            for overlap in (0.15, 0.25, 0.35, 0.45):
                cases.append(Case(flow=flow, act=act, card=(('cam__overlap_flat_mm', overlap),), tag='overlap'))
            for mode in ('pad', 'slot'):
                cases.append(Case(flow=flow, act=act, card=(('pogo__mode', mode),), tag='pogo'))
            for mass in (32.0, 47.0, 67.0):
                cases.append(Case(flow=flow, act=act, card=(('tool__mass_g', mass),), tag='mass'))
    for dx in (0.0, 0.5, 1.0):
        for overlap in (0.15, 0.25, 0.35):
            cases.append(Case(flow='carry_probe', act='pick', dx=dx, card=(('cam__overlap_flat_mm', overlap),),
                              tag='carry'))
    # open at the approach (12-06: top-heavy th7 tools fell): the head's magnets alone, tools of three weights
    for mass in (32.0, 47.0, 67.0):
        for guarded in (True, False):
            cases.append(Case(flow='open_first', act='return', card=(('tool__mass_g', mass),),
                              args=(('guarded', guarded),), tag='open_first'))
    return cases


def main():
    cases = grid()
    t0 = time.time()
    rows = run_cases(cases)
    path = save(rows, 'atlas')
    print(f'{len(rows)} cases in {time.time() - t0:.0f} s -> {path}')


if __name__ == '__main__':
    main()
