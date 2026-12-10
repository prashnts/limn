# Limn plot - the machine and its tools, from TOML profiles
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Profiles are looked up by name in plot/profiles/, or given as a path.
# Heights are G-code z with the tag offsets and the mesh applied.
import importlib.util
import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .tools import Tool, load_plugin, resolve

PROFILES = Path(__file__).parent / 'profiles'
PENS = PROFILES / 'pens.toml'       # the pen library, the web UI edits it (pens.py)
MATERIALS = PROFILES / 'materials.toml'     # what a knife cuts by force (T3@copper-tape)
PEOPLE = ('name', 'status', 'note')         # a material's keys that aren't the knife's

Rect = tuple[float, float, float, float]    # x0, y0, x1, y1


class Zone(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str
    rect: Rect
    z: float | None = None      # its top; None: keep out
    carried: bool = False       # only for a carried tool: the empty head (a camera on the carriage) may go in


class Macro(BaseModel):
    '''A button for a Klipper macro (the useful ones of Fluidd's): only shown when
    Klipper has its command.'''
    model_config = ConfigDict(extra='forbid')
    label: str
    gcode: str
    group: str = 'Printer'
    title: str = ''
    confirm: bool = True            # it moves the machine: ask first


class Play(BaseModel):
    '''The Z axis's play (GEOMETRY.md): a pen pressed past touch lifts the axis,
    and it only lets go of the paper once the axis has come back down. The lift
    after a stroke is the press, then `clear`, then `extra`: per mm of press, a
    little or a lot depending on where on the bed (far from the screw it tilts,
    across it bows). Measured at `spots` by `limn_cam play`, in between the
    nearer spots count more; with none, `per_press` everywhere.'''
    model_config = ConfigDict(extra='forbid')
    clear: float = 0.5                  # mm over the paper once the tip has let go
    per_press: float = 1.0              # extra lift per mm of press where nothing is measured
    spots: list[tuple[float, float, float]] = []    # (x, y, extra lift per mm of press), measured
    max: float = 3.0                    # mm, the most the play can add
    measured: str = ''                  # by what and when (limn_cam play)

    def factor(self, at):
        if not self.spots:
            return self.per_press
        pts = [(x, y, k) for x, y, k in self.spots]
        d = [((x - at[0]) ** 2 + (y - at[1]) ** 2) for x, y, _ in pts]
        if min(d) < 1e-9:
            return pts[d.index(min(d))][2]
        w = [1 / v for v in d]
        return sum(wi * k for wi, (_, _, k) in zip(w, pts)) / sum(w)

    def extra(self, at, press):
        return min(self.max, max(0.0, self.factor(at) * press))

    def worst(self, press):
        '''Where the pen was is not known: as much as anywhere.'''
        k = max([k for _, _, k in self.spots] or [self.per_press])
        return min(self.max, max(0.0, k * press))


class Machine(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: str = 'limn'
    bed: tuple[float, float] = (135, 180)
    bed_art: str | None = None
    travel_area: Rect = (0, 0, 180, 177)
    draw_area: Rect = (0, 35, 110, 174)
    beds: str | None = None
    bed_id: str = ''
    paper_mesh: str = 'lrt_paper'
    draw_limit: Rect = (0, 0, 110, 177)
    tool_max_dxy: float = 5
    z_min: float = -2.5
    z_max: float = 7
    z_travel: float = 2.5
    z_touch: float = 1.2            # G-code z where a pen whose tag is right first touches the paper
    play: Play = Play()
    safe_z: float = 5               # off the paper (draw_area) the tool stays at or over this
    hop_distance: float = 10
    clearance: float = 1
    feed_travel: float = 7800
    feed_z: float = 300
    accel: float = 3000
    accel_z: float = 100
    order_time: float = 0.25
    toolchange_time: float = 30
    swap_time: float = 60           # s for a pen swapped by hand mid-plot, for the estimate
    prime: bool = False             # prime each pen in the bed's wipe area first ({prepare} in tool_begin)
    mesh: str = ''
    park: tuple[float, float, float] = (42, 123, 7)
    moonraker: str = 'http://localhost:7125'
    fluidd: str = ''                # Fluidd (and its cameras) for the browser; '': the printer's host
    holders: tuple[int, ...] = (41, 42, 43, 44, 45)     # T0, T1, .. (limn.cfg: T0 -> DOCK T=41)
    start: str = ''
    tool_begin: str = '{tool.call}'
    tool_end: str = ''
    end: str = ''
    zones: list[Zone] = []
    macros: list[Macro] = []        # buttons in the web UI's Printer panel; T0.. and UNDOCK come from holders


def _path(name, suffix='.toml'):
    p = Path(name)
    return p if p.suffix == suffix or p.exists() else PROFILES / f'{name}{suffix}'


def load_machine(name='limn', overrides=None) -> Machine:
    path = _path(name)
    data = tomllib.loads(path.read_text())
    tuned = path.parent / 'play.toml'           # what limn_cam play measured, over the profile's [play]
    if tuned.exists():
        data['play'] = {**data.get('play', {}), **tomllib.loads(tuned.read_text())}
    for key in ('bed_art', 'beds'):
        if data.get(key):
            data[key] = str((path.parent / data[key]).resolve())
    m = Machine(**{**data, **(overrides or {})})
    if os.environ.get('LIMN_MOONRAKER'):
        m = m.model_copy(update={'moonraker': os.environ['LIMN_MOONRAKER']})
    if os.environ.get('LIMN_FLUIDD'):
        m = m.model_copy(update={'fluidd': os.environ['LIMN_FLUIDD']})
    beds = _beds_module(m)
    if not m.bed_id and getattr(beds, 'DEFAULT_BED', None):     # no id: the basic bed (beds.py)
        m = m.model_copy(update={'bed_id': beds.DEFAULT_BED})
    papers = bed_papers(m)
    if m.bed_id in papers:
        m = m.model_copy(update={'draw_area': papers[m.bed_id], 'mesh': m.paper_mesh,
                                 'zones': m.zones + bed_cutouts(m)})
    return m.model_copy(update={'draw_area': _inside(m.draw_area, reach(m))})


def reach(machine) -> Rect:
    '''Where every tool gets to: the travel area less a tag's dx/dy on each side. Klipper
    refuses a move past its limits, with the tool's offset added (2026-09-29: X2 with a
    Stabilo of dx -2.54 was X-0.54).'''
    x0, y0, x1, y1 = machine.travel_area
    d = machine.tool_max_dxy
    return (x0 + d, y0 + d, x1 - d, y1 - d)


def _inside(a, b):
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def clear_area(machine) -> Rect:
    '''The biggest rect of the draw area no zone cuts into (a poster's sheet: the A5 frame's
    notch would cut the same corner off every sheet).'''
    rects = [tuple(machine.draw_area)]
    for z in machine.zones:
        zx0, zy0, zx1, zy1 = z.rect
        out = []
        for x0, y0, x1, y1 in rects:
            if zx0 >= x1 or zx1 <= x0 or zy0 >= y1 or zy1 <= y0:
                out.append((x0, y0, x1, y1))
                continue
            out += [r for r in ((x0, y0, zx0, y1), (zx1, y0, x1, y1), (x0, y0, x1, zy0), (x0, zy1, x1, y1))
                    if r[2] > r[0] and r[3] > r[1]]
        rects = out
    return max(rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=tuple(machine.draw_area))


def _beds_module(machine):
    '''beds.py, data only: loaded on its own, not through the Klipper extension. None: no file.'''
    if not machine.beds or not Path(machine.beds).exists():
        return None
    spec = importlib.util.spec_from_file_location('limn_plot_beds', machine.beds)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bed_papers(machine) -> dict[str, Rect]:
    '''The paper of each bed in `machine.beds`, inside draw_limit: its `paper` less its `edge`
    (a frame's window), else its paper_mesh.'''
    module = _beds_module(machine)
    lx0, ly0, lx1, ly1 = machine.draw_limit
    out = {}
    for name, bed in getattr(module, 'BEDS', {}).items():
        if bed.get('paper'):
            e = bed.get('edge', 0.0)
            x0, y0, x1, y1 = bed['paper']
            out[name] = (max(x0 + e, lx0), max(y0 + e, ly0), min(x1 - e, lx1), min(y1 - e, ly1))
            continue
        for mesh in bed.get('meshes', []):
            if mesh.get('profile') == machine.paper_mesh:
                (ox, oy), (w, h) = mesh['origin'], mesh['size']
                out[name] = (max(ox, lx0), max(oy, ly0), min(ox + w, lx1), min(oy + h, ly1))
    return out


def bed_cutouts(machine) -> list[Zone]:
    '''The placed bed's `cutouts` (frame inside its paper), grown by its `edge`: zones nothing is
    drawn in, travels go over at their top (z_touch + `top`) and clearance.'''
    module = _beds_module(machine)
    bed = getattr(module, 'BEDS', {}).get(machine.bed_id) or {}
    e = bed.get('edge', 0.0)
    return [Zone(name=c['name'], rect=(c['rect'][0] - e, c['rect'][1] - e, c['rect'][2] + e, c['rect'][3] + e),
                 z=machine.z_touch + c['top'] if c.get('top') is not None else None)
            for c in bed.get('cutouts', [])]


def bed_wipe(machine):
    '''The wipe area of the bed placed (beds.py `wipe`): {rect, enabled, slots}, None: it has none.
    Pens are primed there, and the test marks of pens probed mid-plot go there (ext/limn).'''
    module = _beds_module(machine)
    if module is None or not machine.bed_id:
        return None
    w = (getattr(module, 'BEDS', {}).get(machine.bed_id) or {}).get('wipe')
    if not w:
        return None
    (x, y), (sw, sh) = w['origin'], w['size']
    return {'rect': [x, y, x + sw, y + sh], 'enabled': bool(w.get('enabled')), 'nx': w['nx'], 'ny': w['ny']}


def load_tools(name='tools') -> dict[str, Tool]:
    path = _path(name)
    data = tomllib.loads(path.read_text())
    for plugin in data.pop('plugins', []):
        load_plugin(path.parent / plugin)
    tools = {}
    for tid, spec in data.items():
        cls = resolve(spec.get('kind', 'pen'))
        tools[tid] = cls(id=tid, **spec)
    return tools


def load_pens(name=None) -> dict[str, dict]:
    '''The pen library: key -> {name, colors, and tool keys}.'''
    path = _path(name) if name else PENS
    return tomllib.loads(path.read_text()) if path.exists() else {}


def load_materials(path=None) -> dict[str, dict]:
    '''The knife's materials: key -> {name, status, note, and Knife keys}.'''
    path = Path(path) if path else MATERIALS
    return tomllib.loads(path.read_text()) if path.exists() else {}


def force_cut(tool, spec, materials=None):
    '''A knife cutting by force as a colour asks: '25g' digs at 25 g, a material's key takes its settings.'''
    if spec.endswith('g') and spec[:-1].replace('.', '', 1).isdigit():
        g = float(spec[:-1])
        return {'cut': 'force', 'material': None, 'dig_g': g, 'ride_g': None}
    mats = load_materials() if materials is None else materials
    if spec not in mats:
        raise ValueError(f'{tool.id}@{spec}: no such material (materials.toml: {", ".join(sorted(mats))})')
    return {'cut': 'force', 'material': spec, 'ride_g': None,
            **{k: tuple(v) if isinstance(v, list) else v for k, v in mats[spec].items() if k not in PEOPLE}}


def _redmean(a, b):
    p, q = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    r = (p[0] + q[0]) / 2
    d = [x - y for x, y in zip(p, q)]
    return ((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2) ** 0.5


SAME_INK = 40       # redmean under which a tag's colour is the plan pen's (the library's colours are exact)


def press_of(tool, spec):
    '''The press (mm past touch) a variant asks for: '0.06' mm, or '15g' from the pen's
    force curve (press, grams), straight beyond its ends.'''
    if not spec.endswith('g'):
        return float(spec)
    grams = float(spec[:-1])
    pts = sorted(tool.force, key=lambda pg: pg[1])
    if len(pts) < 2:
        raise ValueError(f'{tool.id}@{spec}: its pen has no force curve (pens.toml force = [[press, grams], ..])')
    i = 1
    while i < len(pts) - 1 and pts[i][1] < grams:
        i += 1
    (p0, g0), (p1, g1) = pts[i - 1], pts[i]
    return max(0.0, p0 + (grams - g0) * (p1 - p0) / (g1 - g0))


def press_variants(tools, ids) -> dict[str, Tool]:
    '''Tools as 'T2@0.06' (mm past touch) or 'T2@15g' (grams): T2 at that press. The plot
    draws them with T2, no tool change; press_max still holds. A knife's: 'T3@25g' cuts by force at
    25 g, 'T3@copper-tape' by a material's settings (materials.toml).'''
    out = dict(tools)
    for vid in ids:
        if vid in out or '@' not in vid:
            continue
        base, spec = vid.split('@', 1)
        if base not in tools:
            raise ValueError(f'{vid}: no tool {base}')
        t = tools[base]
        if t.kind == 'knife' and not spec.replace('.', '', 1).isdigit():
            f = force_cut(t, spec)
            depth = f.get('depth', t.depth)
            press = depth if t.press_max is None else min(depth, t.press_max)      # what a G-code file cuts at
            out[vid] = type(t)(**{**t.model_dump(), **f, 'id': vid, 'of': base, 'press': press})
            continue
        out[vid] = t.model_copy(update={'id': vid, 'of': base, 'press': round(press_of(t, spec), 4)})
    return out


def holder_tools(tools, holders):
    '''The tools in the holders: T0 .. T<n-1>, holder -> tool id.'''
    return {h: f'T{i}' for i, h in enumerate(holders) if f'T{i}' in tools}


def matching(spec, tools, holders):
    '''The tool in a holder that is the plan pen `spec` (job.PlanPen): its tag names the same
    pen of the library in the same colour. A pen moved by hand leaves its tag behind in the old
    holder: one that is there goes before an empty holder, a fresh tag before a stale one.
    None: none is.'''
    if not spec.pen:
        return None
    same = [tid for tid in holder_tools(tools, holders).values()
            if tools[tid].draws and tools[tid].source in ('tag', 'stale', 'declared')
            and tools[tid].pen == spec.pen and _redmean(tools[tid].color, spec.color) < SAME_INK]
    return min(same, key=lambda tid: (tools[tid].here is False, tools[tid].source == 'stale'), default=None)


def plan_pens(tools, pens, plan, holders) -> dict[str, Tool]:
    '''The job's own pens (job.pens, T5 on) as tools. One the user gave a tool to draw it
    (`use`), or that a holder has (same pen, same colour), is that tool as it is (alias).
    The rest are swapped into a holder by hand mid-plot: `holder`, or one emit picks (swap
    None: its pen done first). They draw as their pen of the library, in their colour.'''
    out = dict(tools)
    real = holder_tools(tools, holders)
    for pid, spec in plan.items():
        if pid in real.values():
            raise ValueError(f'{pid} is a holder\'s tool: plan pens go after them (T{len(holders)} on)')
        alias = spec.use if spec.use in real.values() else matching(spec, tools, holders)
        if alias:
            t = tools[alias]
            out[pid] = type(t)(**{**t.model_dump(), 'id': pid, 'alias': alias, 'source': 'plan'})
            continue
        pen = pens.get(spec.pen or '') or {}
        lib = {k: v for k, v in pen.items() if k not in ('name', 'short', 'colors', 'dry')}
        kind = lib.pop('kind', 'pen')
        if spec.width is not None:
            lib['width'] = spec.width
        colours = {v.lower(): k for k, v in (pen.get('colors') or {}).items()}
        name = spec.name or ' '.join(x for x in (pen.get('short') or pen.get('name') or 'Pen',
                                                  colours.get(spec.color.lower(), '').title()) if x)
        swap = spec.holder if spec.holder in real else None
        out[pid] = resolve(kind)(id=pid, kind=kind, **lib, name=name, color=spec.color.lower(), pen=spec.pen,
                                 holder=swap, swap=swap, calibrate=spec.calibrate, source='plan',
                                 macro=tools[real[swap]].call if swap else None)
    return out


def with_tags(tools, pens, tags, holders) -> dict[str, Tool]:
    '''The tools as the holders have them. A tag that names a pen of the library makes
    that tool this pen, in the tag's colour, under the tag's name; a tag without one
    (format 1) only names it; no tag: tools.toml. tags: printer.limn.tools, by holder.'''
    out = dict(tools)
    for i, holder in enumerate(holders):
        tag = (tags or {}).get(str(holder))
        if not tag:
            continue
        tid = f'T{i}'
        base = out.get(tid)
        if tag.get('ignore'):           # the user: leave it alone (rack.py), whatever it holds
            if base is not None:
                out[tid] = base.model_copy(update={'holder': holder, 'here': tag.get('here'), 'source': 'ignored'})
            continue
        source = 'declared' if tag.get('declared') else 'stale' if tag.get('stale') else 'tag'
        pen = pens.get(tag.get('pen') or '')
        if pen:
            spec = {k: v for k, v in pen.items() if k not in ('name', 'short', 'colors', 'dry')}
            # this pen's own pumping (tag format 4) over the library's: a Posca nearly empty pumps more
            spec.update({k: tag[k] for k in ('pump', 'pumps', 'pump_every') if tag.get(k)})
            kind = spec.pop('kind', 'pen')
            keep = {k: getattr(base, k) for k in ('macro', 'begin', 'end')} if base else {}
            if base is not None and base.kind == kind:      # the holder's own: a knife's dx, dy (tools.toml)
                keep.update({k: getattr(base, k) for k in ('dx', 'dy') if k in type(base).model_fields})
            colors = list((pen.get('colors') or {}).values())
            out[tid] = resolve(kind)(id=tid, kind=kind, **keep, **spec, name=tag.get('name') or pen.get('name', ''),
                                     color=tag.get('color') or (colors[0] if colors else '#000000'),
                                     pen=tag['pen'], holder=holder, here=tag.get('here'), source=source)
        elif base is not None:
            out[tid] = type(base)(**{**base.model_dump(), 'name': tag.get('name') or base.name,
                                     'color': tag.get('color') or base.color, 'holder': holder,
                                     'here': tag.get('here'), 'source': source})
    return out
