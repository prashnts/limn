# The atlas as pictures and tables for the lab notes: build/atlas/atlas.json -> /models/outbox/sim/
#   atlas-calibration.png   every flow, pick and return, over the holder's X and Z off its saved calibration
#   atlas.md                the other questions as tables (overlap, pogo, mass, carry, open at the approach)
# python -m dock.report
import json
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt   # noqa: E402
from matplotlib.colors import ListedColormap   # noqa: E402

from .atlas import FLOW_NAMES, OUT as ATLAS   # noqa: E402

OUT = Path('/models/outbox/sim')
VERDICTS = ['ok', 'hung', 'left', 'came_along', 'stuck', 'dropped', 'unstable']
COLOURS = ['#4c9a5a', '#e0b040', '#d07a3a', '#c0504d', '#8e44ad', '#222222', '#999999']
DX = (-1.0, -0.5, 0.0, 0.5, 1.0, 1.8)
DZ = (-0.3, 0.0, 0.3)


def calibration_figure(rows, path):
    grid = defaultdict(dict)
    for r in rows:
        if r['tag'] == 'calibration':
            grid[(r['flow'], r['act'])][(r['dz'], r['dx'])] = r['verdict']
    fig, axs = plt.subplots(2, len(FLOW_NAMES), figsize=(4.2 * len(FLOW_NAMES), 6.2), sharex=True, sharey=True)
    cmap = ListedColormap(COLOURS)
    for j, flow in enumerate(FLOW_NAMES):
        for i, act in enumerate(('pick', 'return')):
            ax = axs[i, j]
            cells = [[VERDICTS.index(grid[(flow, act)].get((dz, dx), 'unstable')) for dx in DX] for dz in DZ]
            ax.imshow(cells, cmap=cmap, vmin=-0.5, vmax=len(VERDICTS) - 0.5, origin='lower', aspect='auto')
            for a, dz in enumerate(DZ):
                for b, dx in enumerate(DX):
                    v = grid[(flow, act)].get((dz, dx), '?')
                    ax.text(b, a, v.replace('_', ' '), ha='center', va='center', fontsize=7, color='white')
            ax.set_title(f'{flow}: {act}', fontsize=10)
            ax.set_xticks(range(len(DX)), [f'{v:+g}' for v in DX])
            ax.set_yticks(range(len(DZ)), [f'{v:+g}' for v in DZ])
            if i == 1:
                ax.set_xlabel('holder X off its calibration (mm, + deeper)')
            if j == 0:
                ax.set_ylabel('holder Z off (mm)')
    fig.suptitle('limn dock sim 2026-12-07: how each flow ends with the holder off its saved numbers '
                 '(holder 41, th7 tool, fitted card)', fontsize=11)
    fig.tight_layout()
    tmp = path.with_name('.' + path.name + '.part')
    fig.savefig(tmp, dpi=100, format='png')
    tmp.replace(path)
    plt.close(fig)


def tables(rows):
    out = []
    for tag, label, key in (('overlap', 'Key overlap on the flat (mm): a tool whose key closes partly', 'cam__overlap_flat_mm'),
                            ('pogo', 'Pogo pins: on pads (they push) or in slots', 'pogo__mode'),
                            ('mass', 'Tool mass (g): th7 empty 32, with a pen ~47, the knife holder ~67', 'tool__mass_g')):
        values = sorted({dict(r['card'])[key] for r in rows if r['tag'] == tag}, key=str)
        out += [f'**{label}**', '', '| flow | act | ' + ' | '.join(str(v) for v in values) + ' |',
                '|---|---|' + '---|' * len(values)]
        for flow in FLOW_NAMES:
            for act in ('pick', 'return'):
                cells = []
                for v in values:
                    r = next(r for r in rows if r['tag'] == tag and r['flow'] == flow and r['act'] == act
                             and dict(r['card'])[key] == v)
                    key_deg = r.get('key_deg')
                    cells.append(r['verdict'].replace('_', ' ') + (f' ({key_deg:.0f}°)' if key_deg is not None else ''))
                out.append(f'| {flow} | {act} | ' + ' | '.join(cells) + ' |')
        out.append('')
    out += ['**Carry: a pick (today\'s macro) off by dx, then fast moves at max_accel**', '',
            '| dx (mm) | overlap (mm) | verdict | key after the lock | worst tilt |', '|---|---|---|---|---|']
    for r in rows:
        if r['tag'] == 'carry':
            log = r.get('log') or {}
            out.append(f"| {r['dx']:+g} | {dict(r['card'])['cam__overlap_flat_mm']} | {r['verdict']} | "
                       f"{log.get('key_after_lock')}° | {r.get('max_tilt_deg')}° |")
    out += ['', '**Open at the approach (12-06 ext setting), then in**', '',
            '| mass (g) | steps | verdict | worst tilt |', '|---|---|---|---|']
    for r in rows:
        if r['tag'] == 'open_first':
            out.append(f"| {dict(r['card'])['tool__mass_g']:g} | {'guarded' if dict(r['args'])['guarded'] else 'smooth'} | "
                       f"{r['verdict']} | {r.get('max_tilt_deg')}° |")
    return '\n'.join(out)


def main():
    rows = json.loads((ATLAS / 'atlas.json').read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    calibration_figure(rows, OUT / 'atlas-calibration.png')
    text = tables(rows)
    (OUT / 'atlas.md').write_text(text)
    print(text)


if __name__ == '__main__':
    main()
