# Limn plot - the web UI's server
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# One workspace, kept in a folder (LIMN_PLOT_DATA, default plot-data/): the
# job, the SVGs dropped on the bed (uploads/) and the fonts (fonts/). Every
# change is saved; the UI slices after each one, from the cache when only a
# placement changed. Plots go to Klipper through Moonraker.
#
#   uv run python -m plot serve [--port 4220] [--data plot-data]
import base64
import dataclasses
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import requests
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import pens as pen_library
from . import cuts, kicad, poster, profile, sheet_api, svg
from .emit import ink_boxes, job_machine, load, plot
from .fonts import HERSHEY, FontStore
from .job import CameraFit, Group, Job, Mark, Obj, Pcb, PlanPen, Placement, Poster, ProgramStep, ShapePaint
from .preview import parse
from .profile import bed_papers, bed_wipe, holder_tools, load_materials, load_pens, reach
from .raster import spec_of
from .rack import Rack, pen_label
from .run import Run
from .slicer import Cache, colour_distance, default_groups, fillable, image_keys, image_shapes, text_shapes
from .tools import DRAW, Tool

STATIC = Path(__file__).parent / 'static'
DEFAULT_DATA = Path(__file__).resolve().parent.parent / 'plot-data'
MANUAL_HOLDER = 90      # printer.limn.tools' key of the tool docked by hand (MANUAL_TOOL in ext/limn)
OBJ_KEYS = {'placement', 'scale', 'occlude', 'tolerance', 'groups', 'shapes', 'sets', 'group', 'text', 'texts', 'surface',
            'masks', 'raster', 'images', 'locked', 'pcb'}
CLAD = '#3a4fb8'                    # a clad's outline: a blue (a pen of its own, away from the copper's)
MOVES = {'placement', 'scale'}      # what a lock (the drawing's, the poster's) keeps as it is
SETTINGS = {'printer_url': '',      # the web UI's own (settings.json): printer_url, where Fluidd and its cameras are;
            'endoscope_url': '',
            'label_printer': '',    # Printher's printd (pi-thermal), eg. http://localhost:8631: calibration labels
            'live': {}}             # live plots: plot.live.Settings set apart from their defaults    # the endoscope's snapshot URL (limn_endoscope, /snapshot.jpg?flip=1): a camera too


def _d(p, closed):
    s = 'M' + ' L'.join(f'{x:.3f},{y:.3f}' for x, y in np.round(p[:, :2], 3))
    return s + ('Z' if closed else '')


def _area_d(geom, local):
    '''An area (shapely, page mm) as an SVG path, through local().'''
    polys = getattr(geom, 'geoms', [geom])
    out = []
    for g in polys:
        if g.geom_type == 'Polygon' and not g.is_empty:
            for ring in [g.exterior, *g.interiors]:
                out.append(_d(local(np.asarray(ring.coords)), True))
        elif hasattr(g, 'geoms'):
            out.append(_area_d(g, local))
    return ' '.join(x for x in out if x)


PICTURE_PX = 320    # a picture shown on the canvas, pixels across at most


def _png(im):
    '''A picture (an <image>, a gradient) as a small PNG data URL -> (url, its pixels per the picture's).'''
    if 'png' not in im.cache:
        from io import BytesIO
        from PIL import Image
        h, w = im.rgb.shape[:2]
        k = max(1.0, max(w, h) / PICTURE_PX)
        px = im.rgb if im.alpha is None else np.dstack([im.rgb, np.clip(im.alpha * 255 + 0.5, 0, 255).astype(np.uint8)])
        pic = Image.fromarray(px).resize((max(1, round(w / k)), max(1, round(h / k))), Image.BOX)
        buf = BytesIO()
        pic.save(buf, 'PNG', optimize=True)
        im.cache['png'] = ('data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode(), w / pic.width)
    return im.cache['png']


class Workspace:
    def __init__(self, data):
        self.data = Path(data)
        self.uploads = self.data / 'uploads'
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.fonts = FontStore(self.data / 'fonts')
        self.job_path = self.data / 'job.json'
        self.job = Job.load(self.job_path) if self.job_path.exists() else Job()
        self.job._root = self.data
        self.cache = Cache()
        self.lock = threading.RLock()
        self.gcode, self.name = None, None
        self.result = None          # emit.Result of self.gcode: its steps for a live plot
        self.sliced_for = None      # the job and tags (slice_key) self.gcode was sliced from
        self.slice_lock = threading.Lock()      # never taken inside self.lock: slice() takes that
        self.unsafe = []            # the sliced G-code breaks safe_z: it isn't sent
        self.undos, self.redos = [], []
        self.raw_tags = None        # printer.limn.tools: what the tools' tags say, None: not asked yet
        self.present = None         # the holders with their pen there or on the head, None: not known
        self.tags_on = True         # printer.limn.tags_on (TOOL_TAG_USE): off, the pens are the rack's alone
        self.jog_lock = threading.Lock()
        self.rack = Rack(self.data / 'rack.json')       # what the user says is in the holders: over the tags
        self.run = Run(self.data / 'live')              # the live plot, running or to go on with
        self.printer_job = None     # a scan or a tag write running on the printer, see run_on_printer()
        self.camera_job = None      # limn_cam.scan.Job: the camera tool focusing, looking or scanning
        self.nas_uploads = {}       # scan id -> limn_cam.nas.Upload
        self.hugin_jobs = {}        # scan id -> {ppm, done, error, log}: stitching with Hugin
        self.scan_path = self.data / 'scan.json'
        self.settings_path = self.data / 'settings.json'
        self.gcode_help = None      # Klipper's commands (Moonraker's gcode/help), None: not asked yet

    @property
    def tags(self):
        if self.raw_tags is None:
            return None
        tags = self.rack.apply(self.raw_tags if self.tags_on else {})     # tags off: what was set by hand only
        if self.present is None:
            return tags
        return {h: {**t, 'here': int(h) in self.present} for h, t in tags.items()}

    @tags.setter
    def tags(self, value):
        self.raw_tags = value

    def see_holders(self, tags, occupied, carried, tags_on=True):
        '''What Klipper says of the tools -> whether the plan may change. A run's own picks don't
        count: it keeps its steps, the plan follows when it is over.'''
        present = None if occupied is None else {*occupied, *([carried] if carried else [])}
        if self.run.live:
            present = self.present
        tags_on = tags_on is not False
        changed = tags != self.raw_tags or present != self.present or tags_on != self.tags_on
        if present is not None and self.present is not None:
            for h in self.present - present:            # a pen taken out: what was said of it goes too (2026-12-09)
                if str(h) in self.rack.pens:
                    self.rack.clear(h)
                    changed = True
        self.raw_tags, self.present, self.tags_on = tags, present, tags_on
        return changed

    def slice_key(self):
        '''What a slice depends on: the job, and what the holders have.'''
        return self.job.model_dump_json() + json.dumps(self.tags, sort_keys=True)

    def settings(self):
        try:
            got = json.loads(self.settings_path.read_text())
        except (OSError, ValueError):
            got = {}
        return {**SETTINGS, **{k: v for k, v in got.items() if k in SETTINGS}}

    def save(self):
        self.job.save(self.job_path)

    def remember(self):
        '''Before a change: the job as it is, for undo.'''
        self.undos = self.undos[-199:] + [self.job.model_dump_json()]
        self.redos = []

    def step(self, back=True):
        '''Undo (back) or redo: whether there was anything to.'''
        src, dst = (self.undos, self.redos) if back else (self.redos, self.undos)
        if not src:
            return False
        dst.append(self.job.model_dump_json())
        job = Job.model_validate_json(src.pop())
        job._root = self.data
        self.job = job
        self.save()
        return True

    def obj(self, oid) -> Obj:
        for o in self.job.objects:
            if o.id == oid:
                return o
        raise HTTPException(404, f'no object {oid}')

    def drawing(self, o):
        return svg.load_cached(self.data / o.svg, o.tolerance)

    def fetch_tags(self, timeout=2):
        '''The tags from Klipper, when it can be reached -> whether they changed.'''
        machine = job_machine(self.job)
        try:
            r = requests.get(f'{machine.moonraker.rstrip("/")}/printer/objects/query', params={'limn': 'tools,tool_holder,tags_on', 'save_variables': 'variables'},
                             timeout=timeout)
            r.raise_for_status()
            st = r.json()['result']['status']
        except Exception:
            if self.tags is None:
                self.tags = {}
            return False
        limn = st.get('limn') or {}
        carried = int(((st.get('save_variables') or {}).get('variables') or {}).get('currently_docked_tool') or 0)
        return self.see_holders(limn.get('tools') or {}, (limn.get('tool_holder') or {}).get('occupied'), carried,
                                limn.get('tags_on', True))

    def state(self):
        if self.tags is None:
            self.fetch_tags()
        machine, tools = load(self.job, self.tags)
        objects = {}
        for o in self.job.objects:
            d = self.drawing(o)
            defaults = default_groups(d, tools, o)
            stats = d.groups()
            for k in image_keys(d, o, tools):      # the images' inks: a layer each, even with nothing drawn
                stats.setdefault(k, {'shapes': 0, 'length': 0.0, 'widths': set()}).setdefault('images', 0)
            for sh in image_shapes(d, o, tools):
                g = stats[f'stroke {sh.stroke}']
                g['shapes'] += 1
                g['images'] += 1
                g['length'] += sum(float(np.hypot(*np.diff(p, axis=0).T).sum()) for p in sh.paths)
            groups = [{'key': k, 'shapes': g['shapes'], 'texts': g.get('texts', 0), 'images': g.get('images'),
                       'length': g['length'] * o.scale, 'widths': sorted(w * o.scale for w in g['widths']),
                       'default': defaults[k].model_dump()}
                      for k, g in sorted(stats.items(), key=lambda kv: -kv[1]['length'])]
            images = [{'index': im.index, 'id': im.id, 'px': list(im.rgb.shape[1::-1]), 'gradient': im.gradient,
                       'size': (np.ptp(im.corners(), axis=0) * o.scale).round(1).tolist()} for im in d.images]
            texts = []
            for t in d.texts:
                spec = o.texts.get(str(t.index), o.text)
                found = self.fonts.match(t.family, t.weight, t.style)
                texts.append({'index': t.index, 'text': t.text, 'family': t.family, 'weight': t.weight,
                              'style': t.style, 'colour': t.fill or t.stroke,
                              'size': t.size * abs(t.matrix[0] * t.matrix[3] - t.matrix[1] * t.matrix[2]) ** 0.5 * o.scale,
                              'found': found.file if found else None, 'spec': spec.model_dump()})
            objects[o.id] = {'size': [d.size[0] * o.scale, d.size[1] * o.scale], 'groups': groups,
                             'texts': texts, 'shapes': len(d.shapes), 'skipped': d.skipped, 'images': images}
        m = machine.model_dump()
        pens = load_pens()
        holders = [{'t': f'T{i}', 'holder': h, 'tag': (self.tags or {}).get(str(h))}
                   for i, h in enumerate(machine.holders)]
        draw = {k: Tool.model_fields[k].default for k in DRAW if k in Tool.model_fields}
        draw['plunge_feed'] = None
        lay = self.poster_layout(machine)
        return {'job': self.job.model_dump(), 'machine': m, 'beds': bed_papers(machine), 'draw': draw,
                'poster': lay.dump() if lay else None,
                'wipe': bed_wipe(machine),
                'tools': {k: {**t.model_dump(), 'spacing': t.spacing, 'draws': t.draws} for k, t in tools.items()},
                'pens': pens, 'kinds': pen_library.kinds(), 'holders': holders,
                'materials': {k: {'name': v.get('name', k), 'status': v.get('status', 'draft'), 'note': v.get('note', '')}
                              for k, v in load_materials().items()},
                'fonts': [f.__dict__ for f in self.fonts.fonts()],
                'line_fonts': HERSHEY + [f.file for f in self.fonts.fonts() if f.kind == 'line'],
                'objects': objects}

    def poster_layout(self, machine=None):
        '''The poster's sheets as the job is now (poster.layout), None: not a poster.'''
        if not self.job.poster:
            return None
        machine = machine or load(self.job, self.tags)[0]
        return poster.layout(self.job.poster, machine, self.job.objects, ink_boxes(self.job_rooted()))

    def job_rooted(self):
        job = self.job.model_copy()
        job._root = self.data
        return job

    def shapes(self, o):
        '''What the drawing looks like, for the UI: its shapes, object mm (y up). The clip-paths and
        masks they show through (`clips`, a shape's `c`), its pictures and gradients (`pictures`,
        each also a shape `pic` to pick it by).'''
        d = self.drawing(o)
        h, s = d.size[1], o.scale
        local = lambda p: np.column_stack([p[:, 0] * s, (h - p[:, 1]) * s])
        clips, clip_n = [], {}

        def clip(geom):
            if geom is None:
                return None
            if id(geom) not in clip_n:
                clip_n[id(geom)] = len(clips)
                clips.append(_area_d(geom, local))
            return clip_n[id(geom)]
        out = []
        _, tools = load(self.job, self.tags)
        for sh in sorted(d.shapes + text_shapes(d, o, self.fonts, [], tools) + image_shapes(d, o, tools),
                         key=lambda sh: sh.index):
            out.append({'i': sh.index, 'stroke': sh.stroke, 'fill': sh.fill, 'w': sh.width * s,
                        'so': sh.stroke_opaque, 'fo': sh.fill_opaque, 'line': sh.line, 'fillable': fillable(sh),
                        'bg': sh.background, 'c': clip(sh.clip),
                        'text': sh.line or any(t.index == sh.index for t in d.texts), 'rule': sh.rule, 'raster': sh.raster,
                        'd': ' '.join(_d(local(p), c) for p, c in zip(sh.paths, sh.closed))})
        pictures = []
        for im in d.images:
            area = im.area()
            href, k = _png(im)
            a, b, c, dd, e, f = im.matrix
            ph, pw = im.rgb.shape[:2]
            pictures.append({'i': im.index, 'id': im.id, 'gradient': im.gradient, 'href': href, 'c': clip(im.clip),
                             'wh': [round(pw / k), round(ph / k)],
                             'm': [s * a * k, -s * b * k, s * c * k, -s * dd * k, s * e, s * (h - f)],
                             'drawn': spec_of(o, im).mode != 'skip'})
            out.append({'i': im.index, 'pic': True, 'stroke': None, 'fill': None, 'w': 0, 'so': False, 'fo': False,
                        'line': False, 'fillable': False, 'bg': False, 'c': None, 'text': False, 'rule': 'nonzero',
                        'raster': False, 'd': _area_d(area, local)})
        out.sort(key=lambda x: (x['i'], not x.get('pic')))
        return {'size': [d.size[0] * s, d.size[1] * s], 'shapes': out, 'clips': clips, 'pictures': pictures}

    def slice(self):
        '''Slices the job as it is now. Outside self.lock (a big drawing takes seconds; the
        changes, deleting, the shapes for the canvas don't wait for it), one at a time.'''
        with self.slice_lock:
            with self.lock:
                job = self.job.model_copy(deep=True)
                job._root = self.data
                tags, made_of = self.tags, self.slice_key()
            t0 = time.monotonic()
            result, sliced = plot(job, self.cache, self.fonts, tags)
            sim = result.sim or parse(result.gcode)
            back = self.to_poster(job, result)
            runs = [[k, t, n, np.round(back(n, pts[:, :2]), 3).ravel().tolist()] for k, t, pts, n in sim.runs()]
            bounds = {}
            for o in job.objects:
                b = sliced[o.id].bounds
                if b:
                    c = o.placement.apply([[b[0], b[1], 0], [b[2], b[1], 0], [b[2], b[3], 0], [b[0], b[3], 0]])
                    bounds[o.id] = [*c[:, :2].min(axis=0).tolist(), *c[:, :2].max(axis=0).tolist()]
            with self.lock:
                self.gcode, self.result = result.gcode, result
                self.name = 'limn-' + '-'.join(o.id for o in job.objects)[:60] + '.gcode'
                self.unsafe = result.unsafe
                self.sliced_for = made_of
            return {'tools': sim.tools, 'runs': runs, 'lines': result.gcode.count('\n'), 'stats': result.stats,
                    'plan': result.plan, 'sheets': result.sheets,
                    'problems': result.problems, 'unsafe': bool(result.unsafe), 'bounds': bounds,
                    'small': {o.id: sliced[o.id].small for o in job.objects if sliced[o.id].small},
                    'dense': {o.id: sliced[o.id].dense for o in job.objects if sliced[o.id].dense},
                    'ms': round((time.monotonic() - t0) * 1000)}

    @staticmethod
    def to_poster(job, result):
        '''(G-code line, bed mm) -> where it is drawn: on the bed, or for a poster, on the poster
        by the sheet that line is in (its travels between sheets: where the sheet before left off).'''
        if not job.poster or not result.layout:
            return lambda n, pts: pts
        machine = job_machine(job)
        by_n = {s.n: s for s in result.layout.sheets}
        spans = [(x['first'], x['last'], by_n[x['n']]) for x in result.sheets]
        turned = job.poster.sheet == 'landscape'

        def back(n, pts):
            sh = next((s for a, b, s in spans if n <= b), spans[-1][2])
            return poster.to_poster(sh, machine, turned, pts)
        return back

    def sliced(self):
        '''(gcode, name, unsafe) of the job as it is now: sliced again if it changed since.'''
        with self.lock:
            if self.gcode is not None and self.sliced_for == self.slice_key():
                return self.gcode, self.name, self.unsafe
        self.slice()
        with self.lock:
            return self.gcode, self.name, self.unsafe


def _unique(names, stem):
    stem = re.sub(r'[^\w\-]', '_', stem)[:40] or 'drawing'
    name, n = stem, 1
    while name in names:
        n += 1
        name = f'{stem}-{n}'
    return name


def create_app(data=None):
    ws = Workspace(data or os.environ.get('LIMN_PLOT_DATA') or DEFAULT_DATA)
    app = FastAPI(title='limn plot')
    app.state.ws = ws
    app.mount('/static', StaticFiles(directory=STATIC), name='static')
    toolcam = os.environ.get('LIMN_TOOLCAM')
    if toolcam and re.match(r'https?://', toolcam):    # plugged into the plot server there (the Pi): passed through
        from limn_cam.toolcam_web import proxy
        app.state.toolcam = toolcam
        app.include_router(proxy(toolcam))
    elif toolcam:                           # the tool camera's port, where it is plugged in (the Pi)
        from limn_cam.toolcam import Camera
        from limn_cam.toolcam_web import router as toolcam_router
        cam = Camera(toolcam, ws.data / 'toolcam')
        app.state.toolcam = cam
        app.include_router(toolcam_router(cam, moonraker=lambda: moonraker()))
        cam.thread.start()                  # a daemon: it ends with the server

    def page(file, names):
        # Each script and stylesheet by its version: a browser never runs an old one with a new page
        html = (STATIC / file).read_text()
        for name in names:
            html = html.replace(f'/static/{name}"', f'/static/{name}?v={int((STATIC / name).stat().st_mtime)}"')
        return HTMLResponse(html, headers={'Cache-Control': 'no-cache'})

    @app.get('/', response_class=HTMLResponse)
    def index():
        return page('index.html', ('app.js', 'zoom.js', 'scan.js', 'cams.js', 'head.js', 'leds.js', 'shell.js',
                                   'pens.js', 'runs.js', 'machine.js', 'sheet.js', 'app.css', 'shell.css'))

    @app.get('/toolcam', response_class=HTMLResponse)
    def toolcam_page():
        return page('toolcam.html', ('toolcam.js', 'app.css'))

    @app.get('/api/state')
    def state():
        with ws.lock:
            return ws.state()

    @app.get('/api/bed-art')
    def bed_art():
        machine = job_machine(ws.job)
        if not machine.bed_art or not Path(machine.bed_art).exists():
            raise HTTPException(404)
        return FileResponse(machine.bed_art)

    @app.post('/api/objects')
    async def add_object(file: UploadFile = File(...), layers: str = Form(''), mirror: int = Form(0), frame: int = Form(0),
                         pcb: int = Form(0)):
        '''An SVG, or a KiCad schematic, board or project .zip (kicad.py): layers (a board's, comma
        separated), mirror (a board seen from below), frame (a schematic's drawing sheet),
        pcb (a board as copper, at its size: Obj.pcb).'''
        data = await file.read()          # its <image>s stay: left out, or made into lines (Obj.raster)
        name = file.filename or 'drawing'
        if kicad.kind(name):
            return add_kicad(name, data, [x for x in layers.split(',') if x.strip()], bool(mirror), bool(frame), bool(pcb))
        with ws.lock:
            oid = _unique({o.id for o in ws.job.objects}, Path(name).stem)
            # its own file: a deleted drawing's stays, for undo
            path = ws.uploads / f'{_unique({p.stem for p in ws.uploads.glob("*.svg")}, oid)}.svg'
            path.write_bytes(data)
            try:
                d = svg.load_cached(path)
            except Exception as e:
                path.unlink()
                raise HTTPException(400, f'{name}: not an SVG I can read ({e})')
            obj = place_new(oid, path, d)
            ws.remember()
            ws.job.objects.append(obj)
            ws.save()
            return {'id': oid, 'images': len(d.images), 'gradients': sum(im.gradient for im in d.images), 'unreadable': d.skipped.get('image (not embedded)', 0),
                    'state': ws.state()}

    def add_kicad(name, data, layers, mirror, frame, pcb=False):
        '''A KiCad file through kicad-cli: a drawing for each of its SVGs (a schematic's sheets),
        side by side, each with its colours' first say (kicad.groups).'''
        stem = _unique({p.name for p in (ws.uploads / 'kicad').glob('*')} if (ws.uploads / 'kicad').exists() else set(),
                       re.sub(r'[^\w.-]+', '_', Path(name).stem) or 'kicad')
        work = ws.uploads / 'kicad' / stem
        (work / 'src').mkdir(parents=True)
        src = work / 'src' / Path(name).name
        src.write_bytes(data)
        try:
            if kicad.kind(name) == 'project':
                src = kicad.unpack(src, work / 'src')
            svgs = kicad.to_svgs(src, work / 'svg', layers=layers, mirror=mirror, frame=frame)
        except (kicad.KicadError, zipfile.BadZipFile, subprocess.TimeoutExpired) as e:
            shutil.rmtree(work, ignore_errors=True)
            raise HTTPException(400, f'{name}: {e}')
        what = 'board' if src.suffix == '.kicad_pcb' else 'schematic'
        with ws.lock:
            ws.remember()
            # a schematic's sheets in rows, about as many as across: the first where a new drawing goes
            ids, after, per_row = [], None, max(1, math.ceil(math.sqrt(len(svgs))))
            row = []                                    # the placed boxes of this row
            for i, f in enumerate(svgs):
                d = svg.load_cached(f)
                oid = _unique({o.id for o in ws.job.objects}, f.stem)
                if row and i % per_row == 0:            # a new row, under the last
                    after = (row[0][0], min(b[1] for b in row) - 10)
                    row = []
                obj = place_new(oid, f, d, ink=True, after=after).model_copy(update={'groups': kicad.groups(what, d)})
                if pcb and what == 'board':      # copper keeps its size
                    obj = obj.model_copy(update={'pcb': Pcb(), 'scale': 1.0})
                b = poster.placed_box(obj, poster.ink_box(d, obj.scale) or (0, 0, 0, 0))
                row.append(b)
                after = (b[2] + 10, row[0][3])
                ws.job.objects.append(obj)
                ids.append(oid)
            ws.save()
            return {'id': ids[0], 'ids': ids, 'kicad': what, 'images': 0, 'gradients': 0, 'unreadable': 0, 'state': ws.state()}

    def place_new(oid, path, d, ink=False, after=None):
        '''A new drawing of the file at `path`: fitted onto the paper, in its middle (ink: by what is
        drawn, not its page: a KiCad page is mostly empty); on a poster as big as it is, beside what
        is on it already. after: (x, top) where it goes, its top left (a schematic's next sheet).'''
        machine = job_machine(ws.job)
        x0, y0, x1, y1 = machine.draw_area
        bx0, by0, bx1, by1 = (poster.ink_box(d, 1.0) if ink else None) or (0.0, 0.0, *d.size)
        w, h = bx1 - bx0, by1 - by0
        scale = min(1.0, 0.95 * (x1 - x0) / w, 0.95 * (y1 - y0) / h) if w and h else 1.0
        at = Placement(x=(x0 + x1 - w * scale) / 2 - bx0 * scale, y=(y0 + y1 - h * scale) / 2 - by0 * scale)
        if ws.job.poster:                   # a poster: as big as it is, beside what is on it already
            scale, lay = 1.0, ws.poster_layout(machine)
            at = (Placement(x=lay.content[2] + 10 - bx0, y=lay.content[1] - by0) if lay and lay.content
                  else Placement(x=-bx0, y=-by0))
        if after:
            at = Placement(x=after[0] - bx0 * scale, y=after[1] - by1 * scale)
        return Obj(id=oid, svg=str(path.relative_to(ws.data)), scale=round(scale, 4), placement=at)

    def check_lock(o, changes):
        '''A locked drawing (or every one, on a locked poster) stays where it is and its size.'''
        def same(k):
            cur, v = getattr(o, k), changes[k]
            return Placement(**{**cur.model_dump(), **v}) == cur if k == 'placement' else float(v) == cur
        if all(same(k) for k in MOVES & set(changes)):
            return
        if o.locked and changes.get('locked') is not False:
            raise HTTPException(409, f'{o.id} is locked: unlock it to move or scale it')
        if ws.job.poster and ws.job.poster.locked:
            raise HTTPException(409, 'the poster is locked: unlock it to move or scale its drawings')

    @app.patch('/api/objects/{oid}')
    def patch_object(oid: str, body: dict = Body(...)):
        with ws.lock:
            o = ws.obj(oid)
            bad = set(body) - OBJ_KEYS
            if bad:
                raise HTTPException(400, f'not changeable: {", ".join(sorted(bad))}')
            check_lock(o, body)
            try:
                new = Obj(**{**o.model_dump(), **body})
            except ValueError as e:
                raise HTTPException(400, f'{oid}: {e}')
            ws.remember()
            ws.job.objects[ws.job.objects.index(o)] = new
            ws.save()
            return ws.state()

    @app.patch('/api/objects')
    def patch_objects(body: dict = Body(...)):
        '''{id: changes, ..}: several drawings at once, one step for undo (a group moved).'''
        with ws.lock:
            news = {}
            for oid, changes in body.items():
                o = ws.obj(oid)
                bad = set(changes) - OBJ_KEYS
                if bad:
                    raise HTTPException(400, f'not changeable: {", ".join(sorted(bad))}')
                check_lock(o, changes)
                try:
                    news[oid] = Obj(**{**o.model_dump(), **changes})
                except ValueError as e:
                    raise HTTPException(400, f'{oid}: {e}')
            ws.remember()
            ws.job.objects = [news.get(o.id, o) for o in ws.job.objects]
            ws.save()
            return ws.state()

    @app.post('/api/objects/{oid}/svg')
    async def replace_svg(oid: str, file: UploadFile = File(...)):
        '''Its SVG replaced, the rest kept (where it is, its scale, pens): an editor (vellum) keeping it
        in sync. The old file stays in uploads/, for undo.'''
        data = await file.read()
        with ws.lock:
            o = ws.obj(oid)
            path = ws.uploads / f'{_unique({p.stem for p in ws.uploads.glob("*.svg")}, oid)}.svg'
            path.write_bytes(data)
            try:
                svg.load_cached(path)
            except Exception as e:
                path.unlink()
                raise HTTPException(400, f'{file.filename}: not an SVG I can read ({e})')
            ws.remember()
            o.svg = str(path.relative_to(ws.data))
            ws.save()
            return {'id': oid, 'state': ws.state()}

    @app.post('/api/objects/{oid}/order')
    def order(oid: str, body: dict = Body(...)):
        '''{to: front|back|forward|backward}: later in the job is on top (it hides what
        is under it, emit.hidden), as the canvas draws them.'''
        with ws.lock:
            o = ws.obj(oid)
            objs = list(ws.job.objects)
            i = objs.index(o)
            j = {'front': len(objs) - 1, 'back': 0, 'forward': i + 1, 'backward': i - 1}.get(body.get('to'))
            if j is None:
                raise HTTPException(400, 'to: front, back, forward or backward')
            j = min(max(j, 0), len(objs) - 1)
            if j != i:
                ws.remember()
                objs.insert(j, objs.pop(i))
                ws.job.objects = objs
                ws.save()
            return ws.state()

    @app.post('/api/objects/{oid}/duplicate')
    def duplicate(oid: str):
        with ws.lock:
            o = ws.obj(oid)
            nid = _unique({x.id for x in ws.job.objects}, o.id)
            p = o.placement
            ws.remember()
            ws.job.objects.append(o.model_copy(deep=True, update={
                'id': nid, 'placement': Placement(x=p.x + 5, y=p.y - 5, rotate=p.rotate)}))
            ws.save()
            return {'id': nid, 'state': ws.state()}

    def clad_box(clad):
        return poster.placed_box(clad, poster.ink_box(svg.load_cached(ws.data / clad.svg), clad.scale))

    def fit_in_clad(o, clad, n=1):
        '''n copies of the board in a row in its clad less the tape (Pcb.tape: mm over the clad from its
        low-X, high-X, low-Y, high-Y sides), the gaps between them and to the tape all the same, as it
        is turned or 90 more, the row along X or Y: the one with more room.
        -> (placements, room: mm to spare on its tightest side)'''
        cx0, cy0, cx1, cy1 = clad_box(clad)
        t = o.pcb.tape if o.pcb else (0, 0, 0, 0)
        ux0, ux1, uy0, uy1 = cx0 + t[0], cx1 - t[1], cy0 + t[2], cy1 - t[3]
        box = poster.ink_box(svg.load_cached(ws.data / o.svg, o.tolerance), o.scale)
        best = None
        for turn in (o.placement.rotate, (o.placement.rotate + 90) % 360):
            bx0, by0, bx1, by1 = poster.placed_box(o.model_copy(update={'placement': Placement(rotate=turn)}), box)
            w, h = bx1 - bx0, by1 - by0
            for along_x in (True, False):
                if along_x:
                    gap, side = ((ux1 - ux0) - n * w) / (n + 1), ((uy1 - uy0) - h) / 2
                    at = [(ux0 + gap + k * (w + gap), uy0 + side) for k in range(n)]
                else:
                    gap, side = ((uy1 - uy0) - n * h) / (n + 1), ((ux1 - ux0) - w) / 2
                    at = [(ux0 + side, uy0 + gap + k * (h + gap)) for k in range(n)]
                room = min(gap, side)
                if best is None or room > best[1] + 1e-6:
                    best = ([Placement(x=round(x - bx0, 3), y=round(y - by0, 3), rotate=turn) for x, y in at], room)
        return best

    @app.post('/api/objects/{oid}/fit')
    def fit(oid: str, body: dict | None = Body(None)):
        '''The board centred in its clad (its `-clad` outline) less the tape, turned 90 when that
        leaves more room; {copies: n}: n of it in a row (oid-2, oid-3 ..: copies of it in its group, made
        or made again; more of them than n go). 409: it doesn't fit.'''
        try:
            n = int((body or {}).get('copies') or 1)
        except (TypeError, ValueError):
            raise HTTPException(400, 'copies: a number')
        if not 1 <= n <= 8:
            raise HTTPException(400, f'{n} copies? 1 to 8')
        with ws.lock:
            o = ws.obj(oid)
            clad = next((x for x in ws.job.objects if x.id == f'{oid}-clad'), None)
            if clad is None:
                raise HTTPException(400, f'{oid} has no clad: give its size and where it is first')
            ats, room = fit_in_clad(o, clad, n)
            if room < 0:
                raise HTTPException(409, f'{n} of {oid} don\'t fit its clad less the tape: {-room:.1f} mm short a side')
            ws.remember()
            objs = ws.job.objects
            objs[objs.index(o)] = o = o.model_copy(update={'placement': ats[0], 'group': o.group or clad.group})
            for k in range(2, 9):
                cid = f'{oid}-{k}'
                old = next((x for x in objs if x.id == cid), None)
                if k <= n:
                    new = o.model_copy(deep=True, update={'id': cid, 'placement': ats[k - 1]})
                    if old:
                        objs[objs.index(old)] = new
                    else:
                        objs.insert(objs.index(o) + k - 1, new)
                elif old is not None and old.svg == o.svg:
                    objs.remove(old)
            ws.save()
            return {'room': round(room, 2), 'copies': n, 'state': ws.state()}

    @app.post('/api/objects/{oid}/clad')
    def clad(oid: str, body: dict = Body(...)):
        '''The copper clad a board goes on, {w, h} mm: its outline round the board's ink, a drawing of
        its own in the board's group (they move together: place the clad, the board follows). Plot the
        outline alone, stick the clad on it, then plot the board, as often as wanted. Asked again: the
        same outline resized, centred on the board. {x, y}: the clad is on the bed already, its low
        corner there (bed mm): the outline goes there, isn't drawn, and the board is fitted in it.'''
        try:
            w, h = float(body['w']), float(body['h'])
            at_xy = None if body.get('x') is None else (float(body['x']), float(body['y']))
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, 'the clad\'s size: {"w": mm, "h": mm}, and where: {"x": mm, "y": mm}')
        if not (1 <= w <= 300 and 1 <= h <= 300):
            raise HTTPException(400, f'a clad {w:g} x {h:g} mm? 1 to 300 mm a side')
        with ws.lock:
            o = ws.obj(oid)
            if o.id.endswith('-clad'):
                raise HTTPException(400, f'{oid} is a clad\'s outline: pick the board')
            box = poster.ink_box(svg.load_cached(ws.data / o.svg, o.tolerance), o.scale)
            if box is None:
                raise HTTPException(400, f'{oid} draws nothing to put a clad round')
            bx0, by0, bx1, by1 = poster.placed_box(o, box)
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            bw, bh = bx1 - bx0, by1 - by0
            if (w < bw - 0.01 or h < bh - 0.01) and (at_xy is None or w < bh - 0.01 or h < bw - 0.01):
                raise HTTPException(400, f'{oid} is {bx1 - bx0:.1f} x {by1 - by0:.1f} mm: a {w:g} x {h:g} clad is too '
                                         'small for it (turn the board, or a bigger clad)')
            cid = f'{oid}-clad'
            path = ws.uploads / f'{cid}.svg'
            path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 2:g}mm" height="{h + 2:g}mm" '
                            f'viewBox="-1 -1 {w + 2:g} {h + 2:g}"><rect x="0" y="0" width="{w:g}" height="{h:g}" '
                            f'fill="none" stroke="{CLAD}" stroke-width="0.3"/></svg>\n')
            d = svg.load_cached(path)
            ix0, iy0, ix1, iy1 = poster.ink_box(d, 1.0)
            at = Placement(x=round(cx - (ix0 + ix1) / 2, 3), y=round(cy - (iy0 + iy1) / 2, 3))
            groups = None
            if at_xy is not None:       # on the bed already: there, not drawn
                at = Placement(x=round(at_xy[0] - ix0, 3), y=round(at_xy[1] - iy0, 3))
                groups = {f'stroke {CLAD}': Group(tool=None)}
            group = o.group or f'pcb-{oid}'
            ws.remember()
            old = next((x for x in ws.job.objects if x.id == cid), None)
            new = Obj(id=cid, svg=str(path.relative_to(ws.data)), placement=at, group=group,
                      groups=groups if groups is not None else old.groups if old else {})
            if old:
                ws.job.objects[ws.job.objects.index(old)] = new
            else:
                ws.job.objects.insert(ws.job.objects.index(o), new)        # under the board
            i, o = ws.job.objects.index(o), o.model_copy(update={'group': group})
            out = {'id': cid}
            if at_xy is not None:
                place, out['room'] = fit_in_clad(o, new)
                o = o.model_copy(update={'placement': place[0]})
                out['room'] = round(out['room'], 2)
            ws.job.objects[i] = o
            ws.save()
            return {**out, 'state': ws.state()}

    def knife_of(to):
        '''A cut's tool: a knife, by force ('T3@copper-tape', 'T3@25g') or as it is ('T3').'''
        _, tools = load(ws.job, ws.tags)
        base, _, spec = str(to).partition('@')
        t = tools.get(base)
        if t is None or t.kind != 'knife':
            raise HTTPException(400, f'{to!r}: cuts are a knife\'s (T3, T3@copper-tape, T3@25g)')
        if spec and spec not in load_materials() and not re.fullmatch(r'\d+(\.\d+)?g', spec):
            raise HTTPException(400, f'{to!r}: no material {spec!r} (materials.toml), nor grams (25g)')
        return t

    def cut_shapes(o):
        d = ws.drawing(o)
        _, tools = load(ws.job, ws.tags)
        return d, sorted(d.shapes + text_shapes(d, o, ws.fonts, [], tools), key=lambda sh: sh.index)

    @app.post('/api/objects/{oid}/cut')
    def cut_shape(oid: str, body: dict = Body(...)):
        '''The knife along shapes' outlines, whatever inks them (ShapePaint.cut): {to: knife|null,
        index: n (toggled: cut by `to` already, it is uncut) | indexes: [..] | which: 'outermost' | 'all'}.'''
        to = body.get('to')
        with ws.lock:
            o = ws.obj(oid)
            if to:
                knife_of(to)
            _, shapes = cut_shapes(o)
            if body.get('which') == 'outermost':
                idx = cuts.outermost(shapes)
                if not idx:
                    raise HTTPException(400, f'{oid}: no closed outline to cut round (Contour makes one)')
            elif body.get('which') == 'all':
                idx = [int(i) for i, s in o.shapes.items() if s.cut]
            elif 'index' in body:
                idx = [int(body['index'])]
                cur = o.shapes.get(str(idx[0]))
                if to and cur is not None and cur.cut == to:
                    to = None
            else:
                idx = [int(i) for i in body.get('indexes') or []]
            known = {sh.index for sh in shapes}
            shp = dict(o.shapes)
            for i in idx:
                if i not in known:
                    raise HTTPException(400, f'{oid} has no shape {i}')
                cur = shp.get(str(i), ShapePaint()).model_copy(update={'cut': to or None})
                if cur.model_dump(exclude_none=True):
                    shp[str(i)] = cur
                else:
                    shp.pop(str(i), None)
            ws.remember()
            ws.job.objects[ws.job.objects.index(o)] = o.model_copy(update={'shapes': shp})
            ws.save()
            return {'cut': idx, 'state': ws.state()}

    @app.post('/api/objects/{oid}/contour')
    def contour(oid: str, body: dict = Body(...)):
        '''A cut round all the drawing's ink, {margin} mm out, rounded, by {to} (a knife): a drawing of its
        own, `<id>-cut`, in its group (on the same page, so it sits on the drawing however it is turned).
        Asked again: redrawn in place. {holes: true}: the holes in the ink cut out too.'''
        try:
            margin = float(body.get('margin', 1.0))
        except (TypeError, ValueError):
            raise HTTPException(400, 'margin: mm')
        if not 0 <= margin <= 30:
            raise HTTPException(400, f'margin {margin:g} mm? 0 to 30')
        with ws.lock:
            o = ws.obj(oid)
            if o.id.endswith('-cut'):
                raise HTTPException(400, f'{oid} is a contour: pick its drawing')
            knife = knife_of(body.get('to') or 'x')
            to = body['to']
            d, shapes = cut_shapes(o)
            rings = cuts.contour(shapes, margin / o.scale, bool(body.get('holes')))
            if not rings:
                raise HTTPException(400, f'{oid} draws nothing to cut round')
            s = o.scale
            w, h = d.size[0] * s, d.size[1] * s
            colour = knife.color if re.fullmatch(r'#[0-9a-fA-F]{6}', knife.color or '') else '#ff0000'
            paths = ''.join(f'<path d="{_d(r * s, True)}"/>' for r in rings)
            cid = f'{oid}-cut'
            path = ws.uploads / f'{cid}.svg'
            path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:g}mm" height="{h:g}mm" viewBox="0 0 {w:g} {h:g}" '
                            f'><g fill="none" stroke="{colour}" stroke-width="0.3">{paths}</g></svg>\n')
            group = o.group or f'cut-{oid}'
            ws.remember()
            old = next((x for x in ws.job.objects if x.id == cid), None)
            new = Obj(id=cid, svg=str(path.relative_to(ws.data)), placement=o.placement, group=group, locked=o.locked,
                      groups={f'stroke {colour.lower()}': Group(tool=to)})
            if old:
                ws.job.objects[ws.job.objects.index(old)] = new
            else:
                ws.job.objects.insert(ws.job.objects.index(o) + 1, new)    # over the drawing
            ws.job.objects[ws.job.objects.index(o)] = o.model_copy(update={'group': group})
            ws.save()
            return {'id': cid, 'state': ws.state()}

    @app.delete('/api/objects')
    def clear_objects():
        '''Every drawing off the bed, as one step for undo.'''
        with ws.lock:
            ws.remember()
            ws.job.objects.clear()
            ws.save()
            return ws.state()

    @app.delete('/api/objects/{oid}')
    def delete_object(oid: str):
        with ws.lock:
            o = ws.obj(oid)
            ws.remember()
            ws.job.objects.remove(o)        # its SVG stays in uploads/: undo brings it back
            ws.save()
            return ws.state()

    @app.get('/api/objects/{oid}/shapes')
    def shapes(oid: str):
        with ws.lock:
            return ws.shapes(ws.obj(oid))

    @app.post('/api/objects/{oid}/paint')
    def paint(oid: str, body: dict = Body(...)):
        '''{index, target: stroke|fill|both, scope: shape|colour, to: <tool>|mask|skip|reset}'''
        with ws.lock:
            o = ws.obj(oid)
            _, tools = load(ws.job, ws.tags)
            d = ws.drawing(o)
            index, to = int(body['index']), body['to']
            target, scope = body.get('target', 'both'), body.get('scope', 'shape')
            sh = next((s for s in d.shapes + image_shapes(d, o, tools) if s.index == index), None)
            run = next((t for t in d.texts if t.index == index), None)
            colours = {'stroke': sh.stroke, 'fill': sh.fill} if sh else {'stroke': None, 'fill': run.fill or run.stroke}
            # A shape closed but not filled in its SVG takes a fill of its own (not a whole colour's)
            bare = sh is not None and not sh.fill and fillable(sh) and scope == 'shape'
            parts = [p for p in ('stroke', 'fill') if target in (p, 'both') and (colours[p] or (p == 'fill' and bare))]
            defaults = default_groups(d, tools)
            groups, shapes = dict(o.groups), dict(o.shapes)
            for part in parts:
                key = f'{part} {colours[part]}'
                base = (groups.get(key) or defaults.get(key) or Group()) if colours[part] else Group()
                g = None if to == 'reset' else base.model_copy(update={
                    'tool': to if to not in ('mask', 'skip') else None, 'mask': to == 'mask'})
                if scope == 'colour':
                    if g is None:
                        groups.pop(key, None)
                    else:
                        groups[key] = g
                else:
                    cur = shapes.get(str(index), ShapePaint())
                    cur = cur.model_copy(update={part: g})
                    if not cur.model_dump(exclude_none=True):
                        shapes.pop(str(index), None)
                    else:
                        shapes[str(index)] = cur
            ws.remember()
            ws.job.objects[ws.job.objects.index(o)] = o.model_copy(update={'groups': groups, 'shapes': shapes})
            ws.save()
            return ws.state()

    @app.patch('/api/job')
    def patch_job(body: dict = Body(...)):
        '''{machine_overrides: {key: value|null}, tool_overrides: {tool: {key: value|null}},
        draw: {key: value|null} (every tool, tools.DRAW), tool_order, pens: {T5: plan pen|null},
        machine / tools: a profile's name (plot/profiles, e.g. limn-loadcell / tools-loadcell)}'''
        with ws.lock:
            job = ws.job
            plan = dict(job.pens)
            machine = job_machine(job)
            for pid, spec in (body.get('pens') or {}).items():
                m = re.fullmatch(r'T(\d+)', pid or '')
                if not m or int(m.group(1)) < len(machine.holders):
                    raise HTTPException(400, f'{pid!r}: plan pens are T{len(machine.holders)} on (after the holders\' tools)')
                if spec is None:
                    plan.pop(pid, None)
                    continue
                try:
                    plan[pid] = PlanPen(**{**(plan[pid].model_dump() if pid in plan else {}), **spec})
                except ValueError as e:
                    raise HTTPException(400, f'{pid}: {e}')
            program = job.program
            if 'program' in body:
                try:
                    program = [ProgramStep(**p) for p in body['program'] or []]
                except (TypeError, ValueError) as e:
                    raise HTTPException(400, f'program: {e}')
            post = job.poster
            if 'poster' in body:                # null: the drawings back on the bed, as they are
                if body['poster'] is None:
                    post = None
                else:
                    try:
                        post = Poster(**{**(post.model_dump() if post else {}), **body['poster']})
                    except ValueError as e:
                        raise HTTPException(400, f'poster: {e}')
                    if post.locked and not (job.poster and job.poster.locked):     # locked now: the grid stays as it is
                        lay = poster.layout(post.model_copy(update={'locked': False}), machine, job.objects,
                                            ink_boxes(ws.job_rooted()))
                        post = post.model_copy(update={'origin': lay.origin, 'cols': lay.cols, 'rows': lay.rows})
                    elif not post.locked:
                        post = post.model_copy(update={'origin': None, 'cols': None, 'rows': None})
            def box(key, cur):          # [x0, y0, x1, y1] bed mm in the draw area, low corner first; null: none
                if key not in body:
                    return cur
                try:
                    b = None if body[key] is None else tuple(float(v) for v in body[key])
                except (TypeError, ValueError):
                    raise HTTPException(400, f'{key}: [x0, y0, x1, y1] bed mm, or null')
                if b is None:
                    return None
                x0, y0, x1, y1 = machine.draw_area
                if len(b) != 4 or min(abs(b[2] - b[0]), abs(b[3] - b[1])) < 2 \
                        or not all(x0 <= v <= x1 for v in b[::2]) or not all(y0 <= v <= y1 for v in b[1::2]):
                    raise HTTPException(400, f'{key}: a box 2 mm a side at least, inside the draw area {machine.draw_area}')
                return (min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3]))
            purge = box('purge', job.purge)                  # a scrap board to prime on; null: PRIME_PEN
            paper_purge = box('paper_purge', job.paper_purge)    # paper a dry nib is wicked awake on, before a purge
            marks, fit, fit_on = job.marks, job.fit, job.fit_on
            if 'marks' in body:                 # [{id, x, y}]: the camera marks printed with the sheet (bed mm)
                try:
                    marks = [Mark(**m) for m in (body['marks'] or [])]
                except (TypeError, ValueError) as e:
                    raise HTTPException(400, f'marks: [{{id 0-49, x, y}}] ({e})')
                if len({m.id for m in marks}) != len(marks):
                    raise HTTPException(400, 'marks: each id once')
                if [m.model_dump() for m in marks] != [m.model_dump() for m in job.marks]:
                    fit = None                  # other marks: the fit was of the old ones
            if 'fit' in body:
                if body['fit'] is not None:
                    raise HTTPException(400, 'fit: null (it comes from finding the marks)')
                fit = None
            if 'fit_on' in body:
                fit_on = bool(body['fit_on'])
            for key in ('machine', 'tools'):     # profile names only, no paths
                if body.get(key) and not re.fullmatch(r'[\w-]+', body[key]):
                    raise HTTPException(400, f'{key}: a profile name (plot/profiles), not {body[key]!r}')
            mo, draw = dict(job.machine_overrides), dict(job.draw)
            for cur, key in ((mo, 'machine_overrides'), (draw, 'draw')):
                for k, v in (body.get(key) or {}).items():
                    if v is None:
                        cur.pop(k, None)
                    else:
                        cur[k] = v
            to = {k: dict(v) for k, v in job.tool_overrides.items()}
            for tid, over in (body.get('tool_overrides') or {}).items():
                cur = to.setdefault(tid, {})
                for k, v in over.items():
                    if v is None:
                        cur.pop(k, None)
                    else:
                        cur[k] = v
            new = job.model_copy(update={'machine_overrides': mo, 'draw': draw, 'tool_overrides': {k: v for k, v in to.items() if v},
                                         'tool_order': body.get('tool_order', job.tool_order), 'pens': plan, 'poster': post,
                                         'program': program, 'purge': purge, 'paper_purge': paper_purge,
                                         'marks': marks, 'fit': fit, 'fit_on': fit_on,
                                         'machine': body.get('machine') or job.machine,
                                         'tools': body.get('tools') or job.tools})
            new._root = ws.data
            try:
                load(new, ws.tags)
            except Exception as e:
                raise HTTPException(400, str(e))
            ws.remember()
            ws.job = new
            ws.save()
            return ws.state()

    # The job as one file to keep or take elsewhere: the job, its drawings' SVGs and the fonts
    # uploaded (texts find them by name or by family), base64. Opened again: one step for undo,
    # a different file of the same name kept, the opened one beside it.
    JOB_FILE = 'limn-plot-job'

    @app.get('/api/job/file')
    def save_job_file():
        with ws.lock:
            job = ws.job.model_dump(mode='json')
            files = {}
            for o in ws.job.objects:
                p = ws.data / o.svg
                if p.exists():
                    files[o.svg] = base64.b64encode(p.read_bytes()).decode()
            fonts = {p.name: base64.b64encode(p.read_bytes()).decode() for p in sorted(ws.fonts.folder.iterdir()) if p.is_file()}
        body = json.dumps({'format': JOB_FILE, 'version': 1, 'saved': time.strftime('%Y-%m-%dT%H:%M:%S'),
                           'job': job, 'files': files, 'fonts': fonts})
        name = re.sub(r'[^\w.-]', '_', ws.job.objects[0].id if len(ws.job.objects) == 1 else 'plot') + time.strftime('-%Y%m%d-%H%M')
        return Response(body, media_type='application/json',
                        headers={'Content-Disposition': f'attachment; filename="{name}.limnplot.json"'})

    @app.post('/api/job/file')
    async def open_job_file(file: UploadFile = File(...)):
        try:
            got = json.loads(await file.read())
        except ValueError:
            raise HTTPException(400, 'not a saved job (not JSON)')
        if not isinstance(got, dict) or got.get('format') != JOB_FILE:
            raise HTTPException(400, 'not a saved job (Save job makes them)')
        try:
            job = Job.model_validate(got['job'])
            files = {k: base64.b64decode(v) for k, v in (got.get('files') or {}).items()}
            fonts = {k: base64.b64decode(v) for k, v in (got.get('fonts') or {}).items()}
        except (ValueError, KeyError, TypeError) as e:
            raise HTTPException(400, f'a broken saved job: {e}')
        notes = []
        with ws.lock:
            where = {}                              # its path in the file -> where it is kept here
            for src, data in files.items():
                name = re.sub(r'[^\w.\- ]', '_', Path(src).name) or 'drawing.svg'
                dst, n = ws.uploads / name, 1
                while dst.exists() and dst.read_bytes() != data:
                    dst, n = ws.uploads / f'{Path(name).stem}-{n}{Path(name).suffix}', n + 1
                if not dst.exists():
                    dst.write_bytes(data)
                where[src] = f'uploads/{dst.name}'
            missing = [o.id for o in job.objects if o.svg not in where and not (ws.data / o.svg).exists()]
            if missing:
                raise HTTPException(400, f'the saved job lacks the SVG of {", ".join(missing)}')
            job.objects = [o.model_copy(update={'svg': where.get(o.svg, o.svg)}) for o in job.objects]
            for name, data in fonts.items():
                have = ws.fonts.path(name)
                if have is None:
                    try:
                        ws.fonts.add(name, data)
                    except ValueError as e:
                        notes.append(str(e))
                elif have.read_bytes() != data:
                    notes.append(f'{name}: a different font of that name is here already, kept')
            job._root = ws.data
            try:
                load(job, ws.tags)
            except ValueError as e:
                raise HTTPException(400, f'the saved job does not fit this machine: {e}')
            ws.remember()
            ws.job = job
            ws.save()
            return {'state': ws.state(), 'notes': notes}

    @app.post('/api/undo')
    def undo():
        with ws.lock:
            return {'changed': ws.step(back=True), 'state': ws.state()}

    @app.post('/api/redo')
    def redo():
        with ws.lock:
            return {'changed': ws.step(back=False), 'state': ws.state()}

    @app.post('/api/slice')
    def slice_():
        return ws.slice()

    @app.get('/api/gcode')
    def gcode(inline: bool = False):
        text, name, _ = ws.sliced()
        headers = {} if inline else {'Content-Disposition': f'attachment; filename="{name}"'}
        return PlainTextResponse(text, headers=headers)

    @app.get('/api/fonts')
    def fonts():
        return [f.__dict__ for f in ws.fonts.fonts()]

    @app.post('/api/fonts')
    async def add_font(file: UploadFile | None = File(None), files: list[UploadFile] = File([])):
        '''One font (file) or many (files) at once: the state once, after them all. Fonts that
        aren't: in `bad`, the rest still added.'''
        got = [(f.filename or 'font', await f.read()) for f in ([file] if file else []) + files]
        if not got:
            raise HTTPException(400, 'no font sent')
        added, bad = [], []
        with ws.lock:
            for name, data in got:
                try:
                    added.append(ws.fonts.add(name, data).__dict__)
                except ValueError as e:
                    bad.append(str(e))
            if not added and len(bad) == 1:
                raise HTTPException(400, bad[0])
            return {'font': added[0] if added else None, 'fonts': added, 'bad': bad, 'state': ws.state()}

    @app.delete('/api/fonts/{name}')
    def delete_font(name: str):
        with ws.lock:
            ws.fonts.remove(name)
            return ws.state()

    def moonraker():
        machine = job_machine(ws.job)
        return machine.moonraker.rstrip('/')

    @app.get('/api/printer')
    def printer():
        url = moonraker()
        try:
            r = requests.get(f'{url}/printer/objects/query',
                             params={'print_stats': '', 'virtual_sdcard': '', 'limn': '', 'toolhead': '',
                                     'save_variables': '', 'gcode_move': 'gcode_position,absolute_coordinates'}, timeout=3)
            r.raise_for_status()
            st = r.json()['result']['status']
        except Exception as e:
            return {'ok': False, 'url': url, 'error': str(e), 'job': ws.printer_job, 'run': ws.run.summary(),
                    'klippy': klippy_state(url)}
        ps, limn = st.get('print_stats', {}), st.get('limn') or {}
        holder = limn.get('tool_holder') or {}
        tags = limn.get('tools') or {}
        carried = int(((st.get('save_variables') or {}).get('variables') or {}).get('currently_docked_tool') or 0)
        with ws.lock:
            changed = ws.see_holders(tags, holder.get('occupied'), carried, limn.get('tags_on', True))
        if ws.printer_job and ws.printer_job.get('live'):
            ws.printer_job['paused'] = ws.run.live.paused if ws.run.live else None
        return {'ok': True, 'url': url, 'state': ps.get('state'), 'file': ps.get('filename'),
                'tools': tags, 'tools_changed': changed, 'job': ws.printer_job,
                'progress': (st.get('virtual_sdcard') or {}).get('progress'),
                'homed': (st.get('toolhead') or {}).get('homed_axes'),
                'bed': limn.get('bed'), 'occupied': holder.get('occupied'), 'tag': limn.get('tag'),
                'scan': limn.get('scan'), 'drying': limn.get('drying') or {},
                'dry_off': bool(limn.get('dry_off')), 'tags_on': limn.get('tags_on', True) is not False,
                'swap': limn.get('swap'), 'wipe': limn.get('wipe'), 'sheet': limn.get('sheet'),
                'paused': ps.get('state') == 'paused', 'run': ws.run.summary(), 'klippy': 'ready',
                'strip': (ws.data / 'xy' / 'strip.json').exists(), 'live_mode': live_mode()[0],
                'absolute': (st.get('gcode_move') or {}).get('absolute_coordinates'),
                'lit': limn.get('lit'), 'vacuum': limn.get('vacuum'), 'manual': limn.get('manual'), 'phase': holder.get('phase'),
                'last_manual': holder.get('last_manual'), 'position': (st.get('gcode_move') or {}).get('gcode_position'),
                'carried': carried}

    def klippy_state(url):
        try:
            return requests.get(f'{url}/server/info', timeout=2).json()['result']['klippy_state']
        except Exception:
            return None

    def run_on_printer(what, script):
        '''A script that moves the machine for a while (a scan, a tag write), in the
        background: one at a time, never while printing. /api/printer tells how it went.'''
        job = ws.printer_job
        if job and not job['done']:
            raise HTTPException(409, f"the printer is busy with {job['what']}")
        url = moonraker()
        try:
            st = requests.get(f'{url}/printer/objects/query', params={'print_stats': 'state'}, timeout=3)
            state = st.json()['result']['status']['print_stats']['state']
        except Exception as e:
            raise HTTPException(502, f'Moonraker at {url}: {e}')
        if state in ('printing', 'paused'):
            raise HTTPException(409, f'the printer is {state}')
        job = ws.printer_job = {'what': what, 'script': script, 'started': time.time(), 'done': False, 'error': None}

        def go():
            try:
                r = requests.post(f'{url}/printer/gcode/script', json={'script': script}, timeout=1800)
                if r.status_code != 200:
                    try:
                        job['error'] = r.json()['error']['message']
                    except Exception:
                        job['error'] = f'HTTP {r.status_code}'
            except Exception as e:
                job['error'] = str(e)
            finally:
                job['done'], job['ended'] = True, time.time()
                with ws.lock:
                    ws.fetch_tags()
        threading.Thread(target=go, daemon=True).start()
        return {'job': job}

    @app.get('/api/printer/position')
    def printer_position():
        '''Where the head is, often (the canvas shows it): Klipper's live position (the
        tool point with no tool offset, moving or not), and where the carried tool's
        tip is (that less the G-code offset: its tag's dx, dy).'''
        url = moonraker()
        try:
            r = requests.get(f'{url}/printer/objects/query',
                             params={'motion_report': 'live_position', 'toolhead': 'position,homed_axes',
                                     'gcode_move': 'homing_origin'}, timeout=2)
            r.raise_for_status()
            st = r.json()['result']['status']
        except Exception as e:
            return {'ok': False, 'error': str(e)}
        live = (st.get('motion_report') or {}).get('live_position') or (st.get('toolhead') or {}).get('position')
        off = (st.get('gcode_move') or {}).get('homing_origin') or [0, 0, 0, 0]
        homed = (st.get('toolhead') or {}).get('homed_axes') or ''
        if not live or 'x' not in homed or 'y' not in homed:
            return {'ok': True, 'homed': homed, 'head': None}
        return {'ok': True, 'homed': homed, 'head': [round(live[0], 3), round(live[1], 3), round(live[2], 3)],
                'tip': [round(live[0] - off[0], 3), round(live[1] - off[1], 3)], 'offset': [round(v, 3) for v in off[:3]]}

    @app.get('/api/printer/leds')
    def printer_leds():
        '''What the LEDs show now: the UI matrix (dipanel's Unicorn HAT HD frame, 16 x 16, at
        LIMN_PANEL_URL; else the old pHAT, neopixel picam, 8 x 4), row by row from the top left,
        and the dock strip (indockator), as 0-1 RGB, and the states the limn extension set
        (ext/limn/leds.py), when its Klipper is new enough.'''
        url = moonraker()
        panel = None
        try:
            r = requests.get(os.environ.get('LIMN_PANEL_URL', 'http://127.0.0.1:4218/frame'), timeout=0.5)
            r.raise_for_status()
            panel = r.json()
        except Exception:
            pass
        try:
            r = requests.get(f'{url}/printer/objects/query',
                             params={'neopixel picam': 'color_data', 'neopixel indockator': 'color_data', 'limn': 'leds'},
                             timeout=2)
            r.raise_for_status()
            st = r.json()['result']['status']
        except Exception as e:
            if not (panel and panel.get('w')):
                return {'ok': False, 'error': str(e)}
            st = {}         # the panel still shows: Klipper down is what it says then
        rgb = lambda name: [[round(c, 3) for c in px[:3]] for px in (st.get(name) or {}).get('color_data') or []]
        ui, size = (panel['px'], [panel['w'], panel['h']]) if panel and panel.get('w') else (rgb('neopixel picam'), [8, 4])
        return {'ok': True, 'ui': ui, 'ui_size': size, 'dock': rgb('neopixel indockator'),
                'states': (st.get('limn') or {}).get('leds')}

    @app.get('/api/toolhead.svg')
    def toolhead_svg():
        '''The toolhead from above (mm, the tool point at the origin): the workspace's
        toolhead.svg if there is one, else plot/profiles/toolhead.svg.'''
        p = ws.data / 'toolhead.svg'
        if not p.exists():
            p = Path(profile.PROFILES) / 'toolhead.svg'
        return FileResponse(p, media_type='image/svg+xml', headers={'Cache-Control': 'no-cache'})

    def snapshot_urls(url, bare='/snapshot.jpg'):
        '''(snapshot, stream) of a camera's own server (the endoscope, limn_picam): its address alone gets
        `bare`; the stream is the snapshot's twin, /stream.mjpg with the same query (flip).'''
        if not url:
            return '', ''
        u = urlsplit(url)
        if u.path in ('', '/'):
            url = url.rstrip('/') + bare
            u = urlsplit(url)
        base = url[:url.index(u.path)] if u.path else url
        stream = base + u.path.rsplit('/', 1)[0] + '/stream.mjpg' + (f'?{u.query}' if u.query else '')
        return url, stream

    def endoscope_urls():
        '''(snapshot, stream) of the endoscope, or ('', ''): its server's address alone gets /snapshot.jpg?flip=1.'''
        return snapshot_urls(ws.settings()['endoscope_url'], '/snapshot.jpg?flip=1')

    def manual_camera():
        '''The camera tool docked by hand (printer.limn.tools['90']), when its pen is a camera with a URL of its
        own (`webcam = "http://.."` in pens.toml, eg. limn_picam): (tag, pen) or None.'''
        with ws.lock:
            tag = (ws.tags or {}).get(str(MANUAL_HOLDER))
        pen = load_pens().get((tag or {}).get('pen') or '') if tag else None
        if not pen or pen.get('kind') != 'camera' or '://' not in str(pen.get('webcam', '')):
            return None
        return tag, pen

    @app.get('/api/webcams')
    def webcams():
        '''Klipper's cameras (Moonraker's list) and where Fluidd is, for the browser.
        Their URLs may be relative to Fluidd: fluidd '' means the page's own host.'''
        from urllib.parse import urlsplit
        with ws.lock:
            machine = job_machine(ws.job)
        set_url = ws.settings()['printer_url']
        fluidd = set_url or machine.fluidd
        guessed = False
        if not fluidd:
            u = urlsplit(machine.moonraker)
            if u.hostname not in ('localhost', '127.0.0.1', '::1'):
                fluidd = f'{u.scheme}://{u.hostname}' + (f':{u.port}' if u.port and u.port != 7125 else '')
            else:
                guessed = True      # Moonraker on this host: Fluidd is on the page's host, perhaps
        try:
            r = requests.get(f'{machine.moonraker.rstrip("/")}/server/webcams/list', timeout=3)
            r.raise_for_status()
            cams = [{k: c.get(k) for k in ('name', 'stream_url', 'snapshot_url', 'flip_horizontal', 'flip_vertical',
                                           'rotation', 'service', 'enabled')}
                    for c in r.json()['result']['webcams'] if c.get('enabled', True)]
            error = None
        except Exception as e:
            cams, error = [], f'Moonraker at {machine.moonraker}: {e}'
        own = [('endoscope', endoscope_urls())]     # not Klipper's: their own servers
        manual = manual_camera()
        if manual:
            own.append((manual[0].get('name') or manual[1].get('short', 'manual'), snapshot_urls(manual[1]['webcam'])))
        for name, (snap, live) in own:
            if snap:
                cams.append({'name': name, 'stream_url': live, 'snapshot_url': snap, 'flip_horizontal': False,
                             'flip_vertical': False, 'rotation': 0, 'service': 'mjpegstreamer', 'enabled': True})
                error = None
        if getattr(app.state, 'toolcam', None):    # this server's own (LIMN_TOOLCAM): its URLs are this page's
            cams = [c for c in cams if c['name'] != 'toolcam']     # Moonraker's: the same one, through Fluidd
            cams.insert(0, {'name': 'toolcam', 'stream_url': '/api/toolcam/stream.mjpg',
                            'snapshot_url': '/api/toolcam/picture.jpg', 'flip_horizontal': False, 'flip_vertical': False,
                            'rotation': 0, 'service': 'toolcam', 'enabled': True})
            error = None
        return {'fluidd': fluidd.rstrip('/'), 'guessed': guessed, 'set': bool(set_url), 'webcams': cams, 'error': error}

    def live_settings(over=None, defaults=False):
        '''The live settings: this screen's (Settings page), or the defaults (defaults: a run that brings its own,
        the Sheet tab's knife cut: 2026-11-29 the saved mesh-first touched the knife on a 10 mm grid over the
        printed stickers), with a run's own over them.'''
        from . import live as lv
        return lv.Settings(**{**({} if defaults else ws.settings()['live']), **(over or {})})

    @app.get('/api/settings')
    def settings_get():
        from dataclasses import asdict
        from . import live as lv
        mode, changed = live_mode()
        return {**ws.settings(), 'live_defaults': asdict(lv.Settings()), 'live_mode': mode, 'live_changed': changed,
                'live_doc': lv.settings_doc()}

    def live_values(v):
        '''{key: value} for the live settings (JSON) -> ({key: value} checked, [keys back to their default: null]).
        Numbers 0 or more (any, when their default is under 0: xy_radius_min), true/false, a string of numbers (xy_squares,
        xy_holes), [x, y] (park_end).'''
        from dataclasses import asdict
        from . import live as lv
        known, out, unset = asdict(lv.Settings()), {}, []
        for key, x in (v or {}).items():
            if key not in known:
                raise HTTPException(400, f'no live setting {key}')
            d = known[key]
            if x is None:
                unset.append(key)
            elif key == 'park_end':
                if not (isinstance(x, (list, tuple)) and len(x) == 2
                        and all(isinstance(a, (int, float)) and not isinstance(a, bool) for a in x)):
                    raise HTTPException(400, 'park_end: [x, y] mm, or null (0, 0)')
                out[key] = [float(a) for a in x]
            elif isinstance(d, bool):
                if not isinstance(x, bool):
                    raise HTTPException(400, f'{key}: true or false')
                out[key] = x
            elif isinstance(d, str):
                if not isinstance(x, str) or not re.fullmatch(r'[0-9 ,]*', x):
                    raise HTTPException(400, f'{key}: numbers, eg. "1" or "0,1"')
                out[key] = x.strip()
            elif isinstance(x, bool) or not isinstance(x, (int, float)) or (x < 0 <= d):
                raise HTTPException(400, f'{key}: a number, 0 or more')
            else:
                out[key] = type(d)(x)
        return out, unset

    def live_presets():
        import tomllib
        return tomllib.loads((Path(__file__).parent / 'profiles' / 'live.toml').read_text())

    def live_mode():
        '''The live settings as a mode: (the preset of profiles/live.toml they are, None: set by hand; every
        value apart from the defaults). 2026-12-08: a card's first live run went on clad's mesh grid by force and
        drop XY, and no page showed it.'''
        from dataclasses import asdict
        from . import live as lv
        known = asdict(lv.Settings())
        now = asdict(live_settings())
        try:
            presets = live_presets()
        except (OSError, ValueError):
            presets = {}
        name = next((n for n, p in presets.items()
                     if asdict(lv.Settings(**{k: type(known[k])(v) for k, v in p.items() if k in known})) == now), None)
        return name, {k: v for k, v in now.items() if v != known[k]}

    @app.post('/api/settings/live-preset')
    def live_preset(body: dict = Body(...)):
        '''{name}: the live settings set to a preset of profiles/live.toml (paper, clad), the rest
        their defaults.'''
        from dataclasses import asdict
        from . import live as lv
        presets = live_presets()
        name = body.get('name')
        if name not in presets:
            raise HTTPException(400, f'no live preset {name!r}: {", ".join(presets)}')
        known = asdict(lv.Settings())
        bad = [k for k in presets[name] if k not in known]
        if bad:
            raise HTTPException(500, f'preset {name}: no live setting {", ".join(bad)}')
        cur = ws.settings()
        cur['live'] = {k: type(known[k])(v) for k, v in presets[name].items()}
        ws.settings_path.write_text(json.dumps(cur, indent=2) + '\n')
        mode, changed = live_mode()
        return {**cur, 'preset': name, 'live_mode': mode, 'live_changed': changed}

    @app.get('/api/settings/live-presets')
    def live_presets_get():
        return live_presets()

    @app.put('/api/settings')
    def settings_put(body: dict = Body(...)):
        '''{printer_url}: where Fluidd (and its cameras' relative URLs) is, as this browser
        reaches it, eg. https://limn.example: when the page's own host isn't it.'''
        cur = ws.settings()
        for k, v in body.items():
            if k not in SETTINGS:
                raise HTTPException(400, f'no setting {k}')
            if k == 'live':                 # {key: value, null: its default}: live_values
                got, unset = live_values(v)
                now = {key: x for key, x in cur['live'].items() if key not in unset}
                cur['live'] = {**now, **got}
                continue
            v = (v or '').strip().rstrip('/')
            if k in ('printer_url', 'endoscope_url', 'label_printer') and v and not re.match(r'^https?://[^\s/]+', v):
                raise HTTPException(400, f'{k} {v!r}: http(s)://host[:port][/path]')
            cur[k] = v
        ws.settings_path.write_text(json.dumps(cur, indent=2) + '\n')
        mode, changed = live_mode()
        return {**cur, 'live_mode': mode, 'live_changed': changed}

    def macro_list():
        '''The machine's macro buttons, and one per holder (T0..) and UNDOCK; the ones
        Klipper has no command for left out (all when it can't be asked).'''
        machine, tools = load(ws.job, ws.tags)
        url = moonraker()
        if ws.gcode_help is None:
            try:
                r = requests.get(f'{url}/printer/gcode/help', timeout=3)
                r.raise_for_status()
                ws.gcode_help = {k.upper(): v for k, v in r.json()['result'].items()}
            except Exception:
                pass
        helps = ws.gcode_help
        out = [m.model_dump() for m in machine.macros]
        for i, h in enumerate(machine.holders):
            t = tools.get(f'T{i}')
            out.append({'label': f'T{i}', 'gcode': f'T{i}', 'group': 'Tools', 'confirm': True,
                        'title': f'Pick up T{i} (holder {h})' + (f': {t.name}' if t and t.name else ''),
                        'color': t.color if t else None})
        out.append({'label': 'Put away', 'gcode': 'UNDOCK', 'group': 'Tools', 'confirm': True,
                    'title': 'The carried tool back into its holder'})
        if helps is not None:
            out = [m for m in out if m['gcode'].split()[0].upper() in helps]
        return out, helps is not None

    @app.get('/api/printer/macros')
    def macros():
        out, known = macro_list()
        return {'macros': out, 'checked': known}

    @app.post('/api/printer/macro')
    def run_macro(body: dict = Body(...)):
        '''{gcode}: one of the macro buttons (no other G-code), run in the background.'''
        gcode = (body.get('gcode') or '').strip()
        out, _ = macro_list()
        m = next((m for m in out if m['gcode'] == gcode), None)
        if m is None:
            raise HTTPException(400, f'{gcode!r} is not one of the macro buttons')
        return run_on_printer(f'running {gcode}', gcode)

    @app.post('/api/scan')
    def scan(body: dict = Body(default={})):
        '''TOOL_SCAN: every occupied holder, or {"holders": [41, 43]}.'''
        holders = [int(h) for h in body.get('holders') or []]
        return run_on_printer('scanning the tools', 'TOOL_SCAN' + (f" T={','.join(map(str, holders))}" if holders else ''))

    @app.post('/api/holders/{holder}/tag')
    def write_tag(holder: int, body: dict = Body(...)):
        '''{pen, color, name}: onto the tag of the tool in `holder` (TOOL_TAG_SET).'''
        machine = job_machine(ws.job)
        if holder not in machine.holders:
            raise HTTPException(404, f'no holder {holder}')
        pens = load_pens()
        pen = (body.get('pen') or '').strip().lower()
        if pen and pen not in pens:
            raise HTTPException(400, f'no pen {pen!r} in the library')
        color = (body.get('color') or '').strip().lstrip('#').lower()
        if color and (len(color) != 6 or any(c not in '0123456789abcdef' for c in color)):
            raise HTTPException(400, f'colour {body.get("color")!r}: #rrggbb')
        name = (body.get('name') or '').strip()
        if len(name.encode()) > 20 or any(c in name for c in '"\n;#'):
            raise HTTPException(400, f'name {name!r}: up to 20 characters, no quotes, ; or #')
        args = ''.join(f' {k}={v}' for k, v in (('PEN', pen), ('COLOR', color)) if v)
        if name:
            args += f' NAME="{name}"'
        if not args:
            raise HTTPException(400, 'nothing to write: pen, color or name')
        return run_on_printer(f'writing the tag of {holder}', f'TOOL_TAG_SET T={holder}{args}')

    @app.put('/api/pens/{key}')
    def save_pen(key: str, body: dict = Body(...)):
        '''A pen of the library, new or changed: {name, short, kind, colors: {name: #rrggbb}, width, ..}.
        The key goes on the tags: it can't be renamed, only added.'''
        with ws.lock:
            try:
                pen_library.save(profile.PENS, key, body)
            except ValueError as e:
                raise HTTPException(400, str(e))
            return ws.state()

    @app.delete('/api/pens/{key}')
    def delete_pen(key: str):
        with ws.lock:
            try:
                pen_library.delete(profile.PENS, key)
            except KeyError:
                raise HTTPException(404, f'no pen {key}')
            return ws.state()

    # The camera tool: focus, look, scan a region (limn_cam/scan.py). limn_cam is only
    # needed here: without it the rest of the app works on.
    def scan_settings():
        from limn_cam.scan import Settings
        if ws.scan_path.exists():
            try:
                return Settings(**json.loads(ws.scan_path.read_text()))
            except (TypeError, ValueError):
                pass
        return Settings()

    def captures():
        from limn_cam.scan import ScanStore, capture_root
        return ScanStore(capture_root(ws.data))

    def cameras():
        '''The camera tools (from the tags), and the endoscope when its URL is set: fixed on the carriage, its
        geometry from the library's `endo` (pens.toml).'''
        with ws.lock:
            machine, tools = load(ws.job, ws.tags)
        cams = {k: t for k, t in tools.items() if t.kind == 'camera'}
        url = endoscope_urls()[0]
        if url:
            from .tools import REGISTRY
            spec = {k: v for k, v in load_pens().get('endo', {}).items() if k not in ('name', 'short', 'kind', 'colors')}
            cams['endoscope'] = REGISTRY['camera'](id='endoscope', kind='camera', **{**spec, 'fixed': True}, webcam=url,
                                                   name=load_pens().get('endo', {}).get('short', 'Endoscope'),
                                                   pen='endo', source='settings')
        tc = toolcam_camera()
        if tc is not None:
            cams['toolcam'] = tc
        manual = manual_camera()
        if manual:                      # docked by hand: on the carriage until taken off, like the endoscope
            from .tools import REGISTRY
            tag, pen = manual
            spec = {k: v for k, v in pen.items() if k not in ('name', 'short', 'kind', 'colors', 'dry')}
            cams['manual'] = REGISTRY['camera'](id='manual', kind='camera', **{**spec, 'fixed': True},
                                                name=tag.get('name') or pen.get('short', ''), pen=tag['pen'],
                                                source='tag')
        return machine, cams

    toolcam_lens = {}                   # the tool camera's lens.json, a few seconds

    def toolcam_base():
        tc = getattr(app.state, 'toolcam', None)
        if tc is None:
            return None
        return tc.rstrip('/') if isinstance(tc, str) else f"http://127.0.0.1:{os.environ.get('LIMN_PLOT_PORT', '4219')}"

    def toolcam_camera():
        '''The tool camera as a fixed camera of the Scan tab once its lens is calibrated: its pictures come
        undistorted onto the bed's mm (/api/toolcam/rectified.jpg: +X right, +Y up, turn 0), centred where it
        looks (center = the lens' offset), the square its fit holds for (fov). Z is never moved for it.'''
        from limn_cam import lenscal
        base = toolcam_base()
        if base is None:
            return None
        now = time.monotonic()
        if now - toolcam_lens.get('at', -1e9) > 10:
            lens = None
            try:
                tc = app.state.toolcam
                if isinstance(tc, str):
                    r = requests.get(f'{base}/api/toolcam/lens', timeout=3)
                    lens = lenscal.Lens.from_json(r.json()) if r.status_code == 200 else None
                else:
                    lens = lenscal.load(tc.data / 'calib')
            except (requests.RequestException, ValueError):
                lens = None
            toolcam_lens.update(at=now, lens=lens, half=lens.square() if lens else None)
        lens, half = toolcam_lens.get('lens'), toolcam_lens.get('half')
        if lens is None or not any(lens.offset):
            return None
        from .tools import REGISTRY
        return REGISTRY['camera'](id='toolcam', kind='camera', name='Tool camera', pen='', source='lens',
                                  fixed=True, moves_z=False, on_head=True, webcam=f'{base}/api/toolcam/rectified.jpg?ppm=16&view=color&fresh=1',
                                  fov=(round(2 * half, 3), round(2 * half, 3)), turn=0.0, settle=0.4,
                                  center=(round(lens.offset[0], 3), round(lens.offset[1], 3)))

    @app.get('/api/camera')
    def camera_state():
        machine, cams = cameras()
        job = ws.camera_job
        return {'settings': scan_settings().to_dict(),
                'cameras': {k: {**t.model_dump(), 'z_limits': t.z_limits(machine)} for k, t in cams.items()},
                'job': job.state if job else None, 'captures': captures().list(),
                'store': {'volatile': captures().volatile, 'mb': round(captures().size() / 1e6, 1), 'max_mb': captures().max_mb},
                'travel_area': machine.travel_area, 'zones': [z.model_dump() for z in machine.zones],
                'mark': mark_spot(), 'toolcam': toolcam_status()}

    def toolcam_status():
        '''The tool camera's lens + calibration job (its own API, here or on the Pi), None without one.'''
        base = toolcam_base()
        if base is None:
            return None
        try:
            st = requests.get(f'{base}/api/toolcam', timeout=3).json()
            boards = requests.get(f'{base}/api/toolcam/boards', timeout=3).json()
        except (requests.RequestException, ValueError) as e:
            return {'error': str(e)}
        return {'lens': st.get('lens'), 'calibration': st.get('calibration'), 'boards': sorted(boards),
                'fixed_boards': sorted(k for k, b in boards.items() if b.get('head_x'))}

    # Camera marks (2026-12-10, user: the camera's correction and turn exposed): the job's marks found by the tool
    # camera (empty head, sheet_bed.Finder), a similarity fit kept in the job and applied to every drawing as it is
    # plotted (Job.placement_of); presets in profiles/marks.toml
    marks_find = {}

    @app.get('/api/marks/presets')
    def marks_presets():
        import tomllib
        return tomllib.loads((Path(__file__).parent / 'profiles' / 'marks.toml').read_text())

    def marks_state():
        f = marks_find.get('finder')
        return {'finder': f.state if f else None, 'fit': ws.job.fit.model_dump() if ws.job.fit else None,
                'fit_on': ws.job.fit_on, 'age_s': round(time.time() - ws.job.fit.at) if ws.job.fit else None}

    @app.get('/api/job/marks/find')
    def marks_find_state():
        return marks_state()

    @app.post('/api/job/marks/find')
    def marks_find_start():
        '''The empty head over each of the job's marks, the tool camera finds it, the fit goes into the job (one
        undo step): moves the printer.'''
        from . import sheet_bed as B
        if len(ws.job.marks) < 2:
            raise HTTPException(400, 'two marks at least (the Plot page: Camera marks)')
        if toolcam_base() is None:
            raise HTTPException(409, 'no tool camera (LIMN_TOOLCAM) with a lens')
        job = ws.printer_job
        f = marks_find.get('finder')
        if ws.run.live or (job and not job['done']) or (f and not f.state['done']):
            raise HTTPException(409, 'the printer is busy' + (f": {job['what']}" if job and not job['done'] else ''))
        marks = [dict(id=m.id, page=[m.x, m.y], bed=[m.x, m.y]) for m in ws.job.marks]
        keep = ws.data / 'marks' / time.strftime('%Y%m%d-%H%M%S')
        f = marks_find['finder'] = B.Finder(moonraker(), toolcam_base(), keep=keep, marks=marks, fit_with=B.similar)

        def go():
            f._run()
            st_, ft = f.state, f.state.get('fit')
            if st_.get('error') or not ft:
                return
            found = {str(m['id']): tuple(m['found']) for m in st_['marks'] if m.get('found')}
            with ws.lock:
                ws.remember()
                job = ws.job.model_copy(update={'fit': CameraFit(
                    matrix=ft['matrix'], rms=ft['rms'], n=ft['n'], rot=ft['rot'], scale=ft['scale'],
                    shift=tuple(ft['shift']), at=time.time(), found=found), 'fit_on': True})
                job._root = ws.data
                ws.job = job
                ws.save()
        threading.Thread(target=go, daemon=True, name='job-marks').start()
        return marks_state()

    # Calibration labels (2026-12-10, user: the tool camera's lens board printed on the thermal label to put on the
    # bed): a board of limn_cam/boards.toml with a `page`, as an SVG, or previewed / printed by Printher's printd
    def label_board(name):
        from limn_cam import lenscal
        b = lenscal.boards().get(name)
        if b is None or not b.page:
            raise HTTPException(404, f'no label board {name!r}: one of boards.toml with a page')
        return b

    @app.get('/api/calibration/label.svg')
    def label_svg(board: str = 'b1-label'):
        from limn_cam import lenscal
        return Response(lenscal.label_svg(label_board(board)), media_type='image/svg+xml',
                        headers={'Content-Disposition': f'inline; filename="limn-{board}.svg"'})

    @app.post('/api/calibration/label')
    def label_print(body: dict = Body(default={})):
        '''{board, print}: the label on Printher (settings label_printer): its preview (PNG, nothing printed), or
        print: true, printed on the next whole label.'''
        from limn_cam import lenscal
        url = ws.settings().get('label_printer')
        if not url:
            raise HTTPException(409, 'no label printer: Settings, Printer and cameras, Label printer (Printher\'s printd)')
        svg_text = lenscal.label_svg(label_board(body.get('board') or 'b1-label'))
        kind = 'print' if body.get('print') else 'preview'
        try:
            r = requests.post(f'{url}/api/v1/{kind}/svg', params={'whole': 1}, data=svg_text.encode(),
                              headers={'Content-Type': 'image/svg+xml'}, timeout=90)
        except requests.RequestException as e:
            raise HTTPException(502, f'the label printer at {url}: {e}')
        if r.status_code != 200:
            try:
                why = r.json().get('error') or r.text
            except ValueError:
                why = r.text
            raise HTTPException(502, f'the label printer: {why[:300]}')
        if kind == 'preview':
            return Response(r.content, media_type='image/png', headers={'Cache-Control': 'no-store'})
        return r.json()

    @app.get('/api/calibration')
    def calibration_state():
        '''The calibration chain in one place: the tool camera (lens, centre, its job), the touch strip, the label
        boards and printer.'''
        from limn_cam import lenscal
        strip = ws.data / 'xy' / 'strip.json'
        try:
            st = json.loads(strip.read_text()) if strip.exists() else None
        except (OSError, ValueError):
            st = None
        return {'toolcam': toolcam_status(), 'label_printer': ws.settings().get('label_printer') or '',
                'labels': {k: {'page': b.page, 'squares': b.squares, 'square': b.square, 'note': b.note}
                           for k, b in lenscal.boards().items() if b.page},
                'strip': None if st is None else {'surveyed': st.get('surveyed') or '', 'when': strip.stat().st_mtime,
                                                  'squares': len(st.get('squares') or [])}}

    @app.patch('/api/camera')
    def camera_settings(body: dict = Body(...)):
        from limn_cam.scan import Settings
        s = {**scan_settings().to_dict(), **body}
        try:
            settings = Settings(**s)
            if settings.region is not None:
                x0, y0, x1, y1 = settings.region
                settings.region = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            if not 0 <= settings.overlap < 0.9 or settings.refocus < 0 or settings.refocus_step <= 0:
                raise ValueError('overlap 0 to 0.9, refocus 0 or more, its step over 0')
            if settings.flicker not in ('auto', 'always', 'off') or not 1 <= int(settings.flicker_frames) <= 8:
                raise ValueError('flicker: auto, always or off, 1 to 8 frames')
            settings.flicker_frames = int(settings.flicker_frames)
        except (TypeError, ValueError) as e:
            raise HTTPException(400, f'scan settings: {e}')
        ws.scan_path.write_text(json.dumps(settings.to_dict()))
        return camera_state()

    def camera_job(what, fn_name, *args):
        from limn_cam.moonraker import Moonraker
        from limn_cam.scan import Job
        if ws.camera_job and not ws.camera_job.state['done']:
            raise HTTPException(409, f"the camera is busy: {ws.camera_job.state['what']}")
        if ws.printer_job and not ws.printer_job['done']:
            raise HTTPException(409, f"the printer is busy with {ws.printer_job['what']}")
        machine, cams = cameras()
        settings = scan_settings()
        cam = cams.get(settings.tool) or next(iter(cams.values()), None)
        if cam is None:
            raise HTTPException(400, 'no camera tool: write a camera type (eg. cam-u20) onto a tool\'s tag first')
        if cam.holder is None and not cam.fixed:
            raise HTTPException(400, f'{cam.id}: which holder it is in is not known (its tag)')
        if cam.id == 'toolcam':         # its Z is the pen's, not its own; its light its own; its lens calibrated
            if fn_name in ('focus', 'calibrate'):
                raise HTTPException(400, 'the tool camera: no focus, and its calibration is TOOLCAM_CALIBRATE '
                                         '(the lens on a board, the offset on plotted crosses)')
            settings = dataclasses.replace(settings, z=None, refocus=0.0, flicker='off', low=False)
        mr = Moonraker(machine.moonraker)
        try:
            state = mr.query(print_stats='state')['print_stats']['state']
            carried = int(mr.query(save_variables='variables')['save_variables']['variables']
                          .get('currently_docked_tool', 0) or 0) if cam.on_head else 0
        except Exception as e:
            raise HTTPException(502, f'Moonraker at {machine.moonraker}: {e}')
        if carried:                     # its reach is the empty head's (check_spot): not with a tool on
            raise HTTPException(409, f'{cam.name}: tool {carried} is carried, dock it first')
        if state in ('printing', 'paused'):
            raise HTTPException(409, f'the printer is {state}')
        job = Job(what, mr, cam, machine, captures(), settings)
        if fn_name == 'scan':
            job.on_done = lambda j: nas_settings().auto and not j.state['error'] and j.state['scan'] \
                and start_upload(j.state['scan'])
        ws.camera_job = job.start(lambda: getattr(job, fn_name)(*args))
        return {'job': job.state}

    # Keeping scans: uploads to the NAS (an S3 bucket, limn_cam/nas.py)
    def nas_settings():
        from limn_cam import nas
        return nas.load_settings(ws.data / 'nas.json')

    def start_upload(sid):
        from limn_cam import nas
        cur = ws.nas_uploads.get(sid)
        if cur and not cur.state['done']:
            return cur.state
        try:
            up = nas.Upload(captures(), sid, nas_settings())
        except ValueError as e:
            raise HTTPException(400, str(e))
        ws.nas_uploads[sid] = up.start()
        return up.state

    @app.get('/api/nas')
    def nas_get():
        return {'settings': nas_settings().public(), 'uploads': {k: u.state for k, u in ws.nas_uploads.items()}}

    @app.put('/api/nas')
    def nas_put(body: dict = Body(...)):
        '''The NAS settings; a secret_key left out or empty keeps the one there is.'''
        from limn_cam import nas
        cur = nas_settings()
        fields = {k: v for k, v in body.items() if k in nas.Settings.__dataclass_fields__}
        if not fields.get('secret_key'):
            fields.pop('secret_key', None)
        try:
            s = nas.Settings(**{**cur.__dict__, **fields})
        except TypeError as e:
            raise HTTPException(400, str(e))
        nas.save_settings(ws.data / 'nas.json', s)
        return nas_get()

    @app.post('/api/nas/check')
    def nas_check():
        '''A small file into the bucket: that the settings work.'''
        from limn_cam import nas
        try:
            return {'ok': True, 'key': nas.Bucket(nas_settings(), timeout=15).check()}
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            raise HTTPException(502, f'the NAS: {e}')

    @app.post('/api/captures/{sid}/upload')
    def capture_upload(sid: str):
        try:
            captures().dir(sid)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')
        return start_upload(sid)

    def check_spot(x, y):
        '''x, y: where the image's middle goes; the tool point is off by the camera's center.'''
        machine, cams = cameras()
        cam = cams.get(scan_settings().tool) or next(iter(cams.values()), None)
        if cam is not None:
            x, y = x - cam.center[0], y - cam.center[1]
        tx0, ty0, tx1, ty1 = reach(machine)
        if not (tx0 <= x <= tx1 and ty0 <= y <= ty1):
            raise HTTPException(400, f'({x:g}, {y:g}) is out of reach {reach(machine)}')
        empty = cam is not None and cam.on_head        # the empty head: zones for a carried tool don't bind it
        for z in machine.zones:
            zx0, zy0, zx1, zy1 = z.rect
            if z.z is None and not (z.carried and empty) and zx0 <= x <= zx1 and zy0 <= y <= zy1:
                raise HTTPException(400, f'({x:g}, {y:g}) is in {z.name}, keep out')

    @app.post('/api/camera/focus')
    def camera_focus(body: dict = Body(...)):
        '''{x, y}: the sharpest z there, sweeping settings.sweep.'''
        x, y = float(body['x']), float(body['y'])
        check_spot(x, y)
        return camera_job('finding the focus', 'focus', x, y)

    @app.post('/api/camera/look')
    def camera_look(body: dict = Body(...)):
        '''{x, y, z}: one shot there.'''
        x, y, z = float(body['x']), float(body['y']), float(body['z'])
        check_spot(x, y)
        return camera_job('looking', 'look', x, y, z)

    @app.post('/api/camera/scan')
    def camera_scan():
        '''The region of the settings, tile by tile.'''
        from limn_cam.scan import tiles
        s = scan_settings()
        if not s.region:
            raise HTTPException(400, 'no region: draw one on the bed')
        machine, cams = cameras()
        cam = cams.get(s.tool) or next(iter(cams.values()), None)
        if cam is None:
            raise HTTPException(400, 'no camera tool')
        for _, _, x, y in tiles(s.region, cam.fov, s.overlap, cam.turn):
            check_spot(x, y)
        return camera_job('scanning', 'scan')

    @app.post('/api/camera/corners')
    def camera_corners():
        '''A shot on each corner of the region: to set its edges on what is there.'''
        s = scan_settings()
        if not s.region:
            raise HTTPException(400, 'no region: draw one on the bed')
        x0, y0, x1, y1 = s.region
        for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1)):
            check_spot(x, y)
        return camera_job('checking the corners', 'corners')

    MARK = 'camera-mark'            # the drawing of the cross the camera is calibrated on

    def mark_spot():
        '''Where the calibration cross's middle is on the bed, None: it isn't in the job.'''
        from limn_cam.scan import MARK_GRID_MID, MARK_MID
        o = next((o for o in ws.job.objects if o.id == MARK), None)
        if o is None:
            return None
        mid = MARK_GRID_MID if str(o.svg).endswith('-grid.svg') else MARK_MID
        p = o.placement.apply([[mid[0] * o.scale, mid[1] * o.scale, 0]])[0]
        return round(float(p[0]), 3), round(float(p[1]), 3)

    @app.post('/api/camera/mark')
    def camera_mark(body: dict = Body(...)):
        '''{x, y}: the calibration cross as a drawing, its middle there (one only: moved when it is there).
        Plotted like any drawing, with a pen, before the camera goes on: a camera docked by hand keeps
        the dock out of reach.'''
        from limn_cam.scan import MARK_GRID_MID, MARK_GRID_SVG, MARK_MID, MARK_SVG
        x, y = float(body['x']), float(body['y'])
        grid = bool(body.get('grid'))      # the tool camera's offset: 3 x 3 crosses (toolcam_cal.Offset)
        name = f'{MARK}-grid' if grid else MARK
        mid = MARK_GRID_MID if grid else MARK_MID
        with ws.lock:
            (ws.uploads / f'{name}.svg').write_text(MARK_GRID_SVG if grid else MARK_SVG)
            ws.remember()
            at = Placement(x=x - mid[0], y=y - mid[1])
            old = next((o for o in ws.job.objects if o.id == MARK), None)
            if old is not None:
                old.placement, old.scale, old.svg = at, 1.0, f'uploads/{name}.svg'
            else:
                ws.job.objects.append(Obj(id=MARK, svg=f'uploads/{name}.svg', placement=at))
            ws.save()
            return ws.state()

    @app.post('/api/camera/calibrate')
    def camera_calibrate(body: dict = Body(None)):
        '''Measure the camera: on the calibration cross when the job has it (and then its center too), else at
        {x, y}. The result is the job's: /api/camera/calibration saves it.'''
        spot = mark_spot()
        if spot is None and not (body and 'x' in body and 'y' in body):
            raise HTTPException(400, 'no cross to calibrate on: add one (Calibration cross) and plot it, or give x, y')
        x, y = spot or (float(body['x']), float(body['y']))
        check_spot(x, y)
        return camera_job('calibrating the camera', 'calibrate', x, y, spot is not None)

    @app.post('/api/camera/calibration')
    def camera_calibration_save():
        '''The last calibration into its camera's pen (pens.toml): fov, turn, focus_z, center when measured.'''
        job = ws.camera_job
        cal = ((job.state.get('result') or {}).get('calibration') if job and job.state['done'] else None)
        if not cal or job.state['error']:
            raise HTTPException(400, 'no calibration to save: calibrate first')
        key = cal.get('pen')
        pens = load_pens()
        if not key or key not in pens:
            raise HTTPException(400, f'the camera has no pen of the library to save into ({key!r})')
        spec = {**pens[key], 'fov': cal['fov'], 'turn': cal['turn'], 'focus_z': cal['focus_z']}
        if cal.get('center') is not None:
            spec['center'] = cal['center']
        with ws.lock:
            try:
                saved = pen_library.save(profile.PENS, key, spec)
            except ValueError as e:
                raise HTTPException(400, str(e))
        return {'pen': key, 'saved': saved, 'camera': camera_state()}

    @app.post('/api/camera/stop')
    def camera_stop():
        if ws.camera_job and not ws.camera_job.state['done']:
            ws.camera_job.stop()
        return {'job': ws.camera_job.state if ws.camera_job else None}

    @app.post('/api/camera/park')
    def camera_park():
        '''The camera back in its holder.'''
        if ws.camera_job and not ws.camera_job.state['done']:
            raise HTTPException(409, 'the camera is busy')
        return run_on_printer('putting the camera away', 'UNDOCK')

    @app.get('/api/captures')
    def captures_list():
        return captures().list()

    @app.get('/api/captures/{sid}')
    def capture_meta(sid: str):
        try:
            return captures().meta(sid)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')

    @app.get('/api/captures/{sid}/file/{name}')
    def capture_file(sid: str, name: str, download: bool = False):
        try:
            p = captures().file(sid, name)
        except KeyError:
            raise HTTPException(404, f'no {name} in {sid}')
        return FileResponse(p, filename=f'{sid}-{name}' if download else None)

    @app.get('/api/captures/{sid}/thumb/{name}')
    def capture_thumb(sid: str, name: str, width: int = 320):
        try:
            return FileResponse(captures().thumb(sid, name, max(64, min(width, 1200))))
        except KeyError:
            raise HTTPException(404, f'no {name} in {sid}')

    @app.get('/api/captures/{sid}/mosaic')
    def capture_mosaic(sid: str, px_per_mm: float = 12.0):
        try:
            return FileResponse(captures().mosaic(sid, max(1.0, min(px_per_mm, 60.0))))
        except KeyError as e:
            raise HTTPException(404, f'{sid}: {e}')

    @app.get('/api/captures/{sid}/stitch/info')
    def capture_stitch_info(sid: str, px_per_mm: float = 0):
        '''Where the tiles really are (registered), and how big a stitch at px_per_mm would be.'''
        from limn_cam import stitch
        try:
            return stitch.info(captures(), sid, px_per_mm or None)
        except KeyError as e:
            raise HTTPException(404, f'{sid}: {e}')

    @app.get('/api/captures/{sid}/stitch')
    def capture_stitch(sid: str, px_per_mm: float = 25, download: bool = False):
        '''The scan as one picture: tiles registered on their overlaps, seams faded.'''
        from limn_cam import stitch
        try:
            path, _ = stitch.stitch(captures(), sid, max(1.0, min(px_per_mm, 200.0)))
        except KeyError as e:
            raise HTTPException(404, f'{sid}: {e}')
        except ValueError as e:
            raise HTTPException(400, str(e))
        return FileResponse(path, filename=f'limn-{sid}-{px_per_mm:g}ppmm.jpg' if download else None)

    @app.post('/api/captures/{sid}/hugin')
    def capture_hugin(sid: str, px_per_mm: float = 25):
        '''Stitch with Hugin, in the background (limn_cam/hugin.py): GET .../hugin/status.'''
        from limn_cam import hugin
        if hugin.missing():
            raise HTTPException(400, f'Hugin is missing ({", ".join(hugin.missing())}): '
                                     'sudo apt install hugin-tools enblend')
        try:
            captures().dir(sid)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')
        cur = ws.hugin_jobs.get(sid)
        if cur and not cur['done']:
            return cur
        ppm = max(1.0, min(px_per_mm, 200.0))
        job = {'ppm': ppm, 'done': False, 'error': None, 'log': [], 'started': time.time()}

        def run():
            try:
                hugin.stitch(captures(), sid, ppm, log=job['log'].append)
                captures().prune()
                if nas_settings().auto:
                    start_upload(sid)
            except Exception as e:
                job['error'] = str(e)
            finally:
                job['done'] = True
        ws.hugin_jobs[sid] = job
        threading.Thread(target=run, daemon=True).start()
        return job

    @app.get('/api/captures/{sid}/hugin/status')
    def capture_hugin_status(sid: str, px_per_mm: float = 25):
        from limn_cam import hugin
        try:
            got = hugin.done(captures(), sid, px_per_mm)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')
        return {'job': ws.hugin_jobs.get(sid), 'info': got[1] if got else None, 'missing': hugin.missing()}

    @app.get('/api/captures/{sid}/hugin')
    def capture_hugin_file(sid: str, px_per_mm: float = 25, download: bool = False):
        from limn_cam import hugin
        try:
            got = hugin.done(captures(), sid, px_per_mm)
        except KeyError:
            got = None
        if not got:
            raise HTTPException(404, f'{sid}: not stitched with Hugin at {px_per_mm:g} px/mm yet')
        return FileResponse(got[0], filename=f'limn-{sid}-hugin-{px_per_mm:g}ppmm.jpg' if download else None)

    @app.get('/api/captures/{sid}/zip')
    def capture_zip(sid: str):
        import io
        import zipfile
        try:
            d = captures().dir(sid)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
            for p in sorted(d.iterdir()):
                if not p.name.startswith(('thumb-', 'mosaic-')):
                    z.write(p, f'{sid}/{p.name}')
        return Response(buf.getvalue(), media_type='application/zip',
                        headers={'Content-Disposition': f'attachment; filename="limn-{sid}.zip"'})

    @app.delete('/api/captures')
    def captures_clear():
        '''Every capture but the one the camera is taking now.'''
        job = ws.camera_job
        busy = job.state.get('scan') if job and not job.state['done'] else None
        store = captures()
        for c in store.list():
            if c['id'] != busy:
                try:
                    store.delete(c['id'])
                except KeyError:
                    pass
        return store.list()

    @app.delete('/api/captures/{sid}')
    def capture_delete(sid: str):
        try:
            captures().delete(sid)
        except KeyError:
            raise HTTPException(404, f'no capture {sid}')
        return captures().list()

    def launch(new, op=0, done=0):
        '''The run (ws.run, begun or restarted) in the background, as the printer job.'''
        from . import live as lv
        run, opts = ws.run, ws.run.meta['options']
        strip = lv.load_strip(ws.data / 'xy' / 'strip.json') if opts.get('xy') else None
        if opts.get('xy') and not strip:
            raise HTTPException(409, 'no surveyed touch strip (plot-data/xy/strip.json): python -m plot.xytouch survey')
        job = ws.printer_job
        if run.live or (job and not job['done']):
            raise HTTPException(409, f"the printer is busy with {job['what'] if job else 'a run'}")
        url = moonraker()
        try:
            st = requests.get(f'{url}/printer/objects/query', params={'print_stats': 'state'}, timeout=3)
            state = st.json()['result']['status']['print_stats']['state']
        except Exception as e:
            raise HTTPException(502, f'Moonraker at {url}: {e}')
        if state in ('printing', 'paused'):
            raise HTTPException(409, f'the printer is {state}')
        total = run.meta['total']
        job = ws.printer_job = {'what': f'live plot {done}/{total}', 'live': True, 'started': time.time(),
                                'done': False, 'error': None}

        def progress(live):
            job['what'] = f'live plot {live.done}/{live.total} · {live.touches} touches'
            job['paused'] = live.paused

        def swapped(step):
            if step.get('pen') and step.get('swap'):
                with ws.lock:
                    ws.rack.put(step['swap'], step['pen'], step.get('color') or '#000000', step.get('name') or '')
        run.swapped = swapped

        def go():
            try:
                run.execute(lv.Moonraker(url), live_settings(opts.get('live'), opts.get('live_base') == 'defaults'),
                            strip, new=new, op=op, done=done,
                            progress=progress,
                            pause_after=tuple(opts.get('pause_after') or ()))
                err = run.meta.get('error')
                job['error'] = err['message'] if err else None
                if run.meta['status'] == 'stopped':
                    job['what'] += ' (stopped)'
            finally:
                job['done'], job['ended'] = True, time.time()
        threading.Thread(target=go, daemon=True).start()
        return {'job': job, 'run': run.summary()}

    @app.post('/api/printer/live')
    def live_plot(body: dict = Body(default={})):
        '''The plot, live (plot/live.py, as a run: plot/run.py). {"same_sheet": true} goes on with the
        last plot's touches, {"xy": true} measures each pen on the touch strip, {"tools": [..]} plots
        those pens only, {"skip_tools": [..]} all but those, {"pause_after": ["T1", "end"] | "each"} waits
        after them, {"settings": {key: value}} live settings for this run only (over the saved ones; restarts
        keep them), {"resume": true} restarts the last run where it ended.'''
        from . import live as lv
        if body.get('resume') and ws.run.meta:
            return run_restart({'paper': 'same'})
        own, _ = live_values(body.get('settings'))
        with ws.lock:
            ws.fetch_tags()             # the plan goes by what the holders have now
        ws.sliced()
        with ws.lock:
            result, program = ws.result, ws.job.program
        try:
            steps = lv.job_steps(result, only=set(body.get('tools') or ()) or None,
                                 skip=set(body.get('skip_tools') or ()), program=program)
        except lv.PlotError as e:
            raise HTTPException(409, str(e))
        if ws.run.live:
            raise HTTPException(409, 'a run is going')
        pause_after = body.get('pause_after') or ()
        pause_after = tuple(pause_after.replace(',', ' ').split()) if isinstance(pause_after, str) else tuple(pause_after)
        ws.run.begin(steps, {'xy': bool(body.get('xy')), 'pause_after': list(pause_after), 'mode': live_mode()[0],
                             **({'live': own} if own else {})})
        return launch(new=not body.get('same_sheet'))

    @app.post('/api/printer/live/stop')
    def live_stop():
        return run_action({'action': 'stop'})

    @app.post('/api/printer/live/resume')
    def live_resume():
        return run_action({'action': 'continue'})

    @app.get('/api/run')
    def run_state():
        return {'run': ws.run.summary()}

    @app.get('/api/run/ops/{op}')
    def run_op(op: int):
        '''The paths of a step of the run, thinned for the canvas.'''
        if not ws.run.meta or not 0 <= op < len(ws.run.meta['ops']):
            raise HTTPException(404, 'no such step')
        paths = ws.run.load_steps()[op]['paths']
        return {'start': ws.run.meta['ops'][op]['start'],
                'paths': [p if len(p) < 60 else p[::len(p) // 40 + 1] + [p[-1]] for p in paths]}

    @app.post('/api/run/action')
    def run_action(body: dict = Body(...)):
        '''What to do with the run going: {action: continue | retry | skip | pause | stop | tare |
        swap_done, holder}.'''
        live, act = ws.run.live, body.get('action')
        if not live:
            raise HTTPException(409, 'no run going')
        if act == 'stop':
            live.stop = True
            live.resume('stop')
        elif act == 'pause':
            live.want_pause = True
        elif act == 'swap_done':
            if not live.swap_done(int(body.get('holder') or 0)):
                raise HTTPException(409, 'that holder is not free for a swap yet')
            if live.paused and live.paused.startswith('put '):
                live.resume()
        elif act == 'tare':
            send_gcode('LIT_TARE')
        elif act in ('continue', 'retry', 'skip'):
            if not live.paused:
                raise HTTPException(409, 'it is not waiting')
            live.resume(act)
        else:
            raise HTTPException(400, f'{act!r}?')
        return {'run': ws.run.summary()}

    @app.post('/api/run/pen')
    def run_pen(body: dict = Body(...)):
        '''{op, holder}: that step and the later passes of its pen take it from this holder, as sliced.'''
        run = ws.run
        if not run.meta:
            raise HTTPException(404, 'no run')
        op, holder = int(body.get('op', -1)), int(body.get('holder') or 0)
        if not 0 <= op < len(run.meta['ops']) or run.meta['ops'][op]['kind'] != 'pen':
            raise HTTPException(404, 'no such pen step')
        with ws.lock:
            machine, tools = load(ws.job, ws.tags)
        real = holder_tools(tools, machine.holders)
        if holder not in real:
            raise HTTPException(404, f'no holder {holder}')
        try:
            run.set_holder(op, holder, tools[real[holder]].call)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {'run': run.summary()}

    @app.post('/api/run/restart')
    def run_restart(body: dict = Body(default={})):
        '''The saved run again: {op, done: where, default where it ended; paper: same (the touches stay) |
        back (put back: touched anew) | new}.'''
        run = ws.run
        if not run.meta:
            raise HTTPException(404, 'no run to go on with')
        if run.live:
            raise HTTPException(409, 'it is still going')
        paper = body.get('paper', 'same')
        if paper not in ('same', 'back', 'new'):
            raise HTTPException(400, f'paper {paper!r}?')
        op, done = (0, 0) if paper == 'new' else run.where(body.get('op'), body.get('done'))
        run.meta['restarts'] = run.meta.get('restarts', 0) + 1
        return launch(new=paper != 'same', op=op, done=done)

    @app.delete('/api/run')
    def run_forget():
        if ws.run.live:
            raise HTTPException(409, 'it is still going')
        ws.run.meta = None
        ws.run.meta_path.unlink(missing_ok=True)
        return {'run': None}

    # The machine by hand: what Fluidd was opened for
    READ_ONLY = re.compile(r'(M114|M115|M119|STATUS|HELP|GET_POSITION|QUERY_\w+|LIT_STATUS|TOOL_TAGS)\b', re.I)

    def send_gcode(script):
        def go():
            try:
                requests.post(f'{moonraker()}/printer/gcode/script', json={'script': script}, timeout=1800)
            except Exception:
                pass                    # Klipper's answer is in the console
        threading.Thread(target=go, daemon=True).start()

    @app.post('/api/printer/gcode')
    def gcode_send(body: dict = Body(...)):
        '''{script}: as typed in a console, answers in /api/printer/console. While a run is drawing
        only what doesn't move; when it waits, anything (that is how a problem gets fixed).'''
        script = (body.get('script') or '').strip()
        if not script:
            raise HTTPException(400, 'nothing to send')
        live = ws.run.live
        if live and not live.paused and not all(READ_ONLY.match(x.strip()) for x in script.splitlines() if x.strip()):
            raise HTTPException(409, 'a run is drawing: pause it first')
        send_gcode(script)
        return {'ok': True}

    @app.post('/api/printer/jog')
    def jog(body: dict = Body(...)):
        '''{axis: X|Y|Z, d: mm}: an absolute move from where it is, kept inside the axis. Never G91: a
        relative move that fails leaves Klipper relative, and the next macro goes wrong.'''
        axis, d = str(body.get('axis') or '').upper(), float(body.get('d') or 0)
        if axis not in ('X', 'Y', 'Z') or not d:
            raise HTTPException(400, 'axis X, Y or Z and d in mm')
        live = ws.run.live
        if live and not live.paused:
            raise HTTPException(409, 'a run is drawing: pause it first')
        i, url = 'XYZ'.index(axis), moonraker()
        with ws.jog_lock:
            try:
                r = requests.get(f'{url}/printer/objects/query', timeout=3, params={
                    'toolhead': 'homed_axes,axis_minimum,axis_maximum', 'gcode_move': 'gcode_position,homing_origin'})
                r.raise_for_status()
                st = r.json()['result']['status']
            except Exception as e:
                raise HTTPException(502, f'Moonraker: {e}')
            head, move = st['toolhead'], st['gcode_move']
            if axis.lower() not in head['homed_axes']:
                raise HTTPException(409, f'{axis} is not homed: Home first')
            at, off = move['gcode_position'][i], move['homing_origin'][i]
            to = max(head['axis_minimum'][i] - off, min(head['axis_maximum'][i] - off, at + d))
            feed = 300 if axis == 'Z' else 6000
            try:
                r = requests.post(f'{url}/printer/gcode/script', json={'script': f'G90\nG1 {axis}{to:.3f} F{feed}'}, timeout=20)
            except Exception as e:
                raise HTTPException(502, f'Moonraker: {e}')
            if r.status_code != 200:
                try:
                    raise HTTPException(409, r.json()['error']['message'])
                except (ValueError, KeyError):
                    raise HTTPException(502, f'Moonraker: HTTP {r.status_code}')
        return {'at': to}

    @app.get('/api/live/preview')
    def live_preview(same: bool = False, skip: str = ''):
        '''Where the run would touch, and the strip: to see before it goes. same: on the last run's
        sheet (its touches known), skip: tools left out (comma separated), as the Live button.'''
        from . import live as lv
        ws.sliced()
        with ws.lock:
            result, program = ws.result, ws.job.program
        try:
            steps = lv.job_steps(result, skip=set(filter(None, skip.split(','))), program=program)
        except lv.PlotError as e:
            return {'touches': 0, 'steps': [], 'strip': None, 'plan': [], 'error': str(e)}
        return lv.touch_preview(steps, live_settings(), lv.load_strip(ws.data / 'xy' / 'strip.json'),
                                sheet=live_sheet() if same else None)

    @app.get('/api/printer/console')
    def console(count: int = 200):
        try:
            r = requests.get(f'{moonraker()}/server/gcode_store', params={'count': min(count, 1000)}, timeout=3)
            r.raise_for_status()
            return {'lines': r.json()['result']['gcode_store']}
        except Exception as e:
            raise HTTPException(502, f'Moonraker: {e}')

    @app.get('/api/printer/endstops')
    def endstops():
        try:
            r = requests.get(f'{moonraker()}/printer/query_endstops/status', timeout=3)
            r.raise_for_status()
            return r.json()['result']
        except Exception as e:
            raise HTTPException(502, f'Moonraker: {e}')

    @app.get('/api/printer/commands')
    def commands():
        '''Klipper's commands with their help, for the console's completion.'''
        try:
            r = requests.get(f'{moonraker()}/printer/gcode/help', timeout=3)
            r.raise_for_status()
            return r.json()['result']
        except Exception as e:
            raise HTTPException(502, f'Moonraker: {e}')

    @app.post('/api/printer/emergency')
    def emergency():
        live = ws.run.live
        if live:
            live.stop = True
        requests.post(f'{moonraker()}/printer/emergency_stop', timeout=3)
        return {'ok': True}

    @app.post('/api/printer/restart')
    def firmware_restart():
        send_path = f'{moonraker()}/printer/firmware_restart'
        try:
            requests.post(send_path, timeout=5).raise_for_status()
        except Exception as e:
            raise HTTPException(502, f'Moonraker: {e}')
        return {'ok': True}

    @app.put('/api/rack/{holder}')
    def rack_put(holder: int, body: dict = Body(...)):
        '''{pen, color, name}: what is in the holder now, whatever its tag says: any tool of the library (a
        knife, a camera: no colour needed). {ignore: true}: leave the holder alone, whatever it holds (no
        colour goes to it, Use loaded skips it). No move, no tag written.'''
        machine = job_machine(ws.job)
        if holder not in machine.holders:
            raise HTTPException(404, f'no holder {holder}')
        if body.get('ignore'):
            with ws.lock:
                ws.rack.ignore(holder)
                return ws.state()
        pens = load_pens()
        pen, color = body.get('pen') or None, (body.get('color') or '').lower()
        if pen and pen not in pens:
            raise HTTPException(400, f'no pen {pen!r} in the library')
        if not color and pen and (pens[pen].get('kind') or 'pen') != 'pen':
            color = next(iter((pens[pen].get('colors') or {}).values()), '#000000').lower()
        if not re.fullmatch(r'#[0-9a-f]{6}', color):
            raise HTTPException(400, f'colour {color!r}: #rrggbb')
        with ws.lock:
            ws.rack.put(holder, pen, color, body.get('name') or pen_label(pens.get(pen), pen, color))
            return ws.state()

    @app.delete('/api/rack/{holder}')
    def rack_clear(holder: int):
        with ws.lock:
            ws.rack.clear(holder)
            return ws.state()

    def remap_tools(data, ids):
        '''Paint of tool a -> tool b through an object's dump.'''
        if isinstance(data, dict):
            return {k: ids.get(v, v) if k == 'tool' and isinstance(v, str)
                    else [ids.get(x, x) for x in v] if k == 'pens' and isinstance(v, list)
                    else remap_tools(v, ids) for k, v in data.items()}
        return [remap_tools(v, ids) for v in data] if isinstance(data, list) else data

    @app.post('/api/plan')
    def make_plan(body: dict = Body(...)):
        '''The plan\'s pens at once. {from: "rack", holders: [41, 42]}: what those holders have, what was
        painted with their tools goes with them. {from: "drawing"}: the library pen nearest each colour
        of the drawings (a loaded one when it is close).'''
        with ws.lock:
            machine, tools = load(ws.job, ws.tags)
            pens = {k: p for k, p in load_pens().items() if (p.get('kind') or 'pen') == 'pen'}
            plan = {k: v.model_copy() for k, v in ws.job.pens.items()}
            n = len(machine.holders)

            def add(spec):
                nonlocal n
                for pid, p in plan.items():
                    if p.pen == spec.pen and p.color.lower() == spec.color.lower() and p.use == spec.use:
                        return pid
                while f'T{n}' in plan or f'T{n}' in tools:
                    n += 1
                plan[f'T{n}'] = spec
                return f'T{n}'
            ids = {}
            if body.get('from') == 'rack':
                for i, h in enumerate(machine.holders):
                    t = tools.get(f'T{i}')
                    if t and t.draws and t.source != 'ignored' and h in (body.get('holders') or ()):
                        ids[t.id] = add(PlanPen(pen=t.pen if t.pen in pens else None, color=t.color, name=t.name,
                                                use=None if t.pen in pens else t.id))
            elif body.get('from') == 'drawing':
                loaded = [(t.pen, t.color) for t in tools.values() if t.source in ('tag', 'stale', 'declared') and t.pen in pens]
                library = [(k, c.lower()) for k, p in pens.items() for c in (p.get('colors') or {}).values()]
                if not library:
                    raise HTTPException(409, 'the pen library has no colours')
                for o in ws.job.objects:
                    for key in default_groups(ws.drawing(o), tools, o):
                        colour = key.split(' ', 1)[1]
                        if default_groups(ws.drawing(o), tools, o)[key].mask:
                            continue
                        best = min(((colour_distance(colour, c) * (0.8 if (k, c) in loaded else 1), k, c)
                                    for k, c in library))
                        add(PlanPen(pen=best[1], color=best[2]))
            elif body.get('from') == 'pen':      # {tool, pen, color, ..}: a holder tool's paint goes to this plan pen
                if body.get('tool') not in tools:
                    raise HTTPException(404, f"no tool {body.get('tool')!r}")
                keys = ('pen', 'color', 'name', 'use', 'holder')
                ids[body['tool']] = add(PlanPen(**{k: body[k] for k in keys if body.get(k) is not None}))
            else:
                raise HTTPException(400, 'from: rack, drawing or pen')
            ws.remember()
            job = ws.job.model_dump()
            job['pens'] = {k: v.model_dump() for k, v in plan.items()}
            job['objects'] = remap_tools(job['objects'], ids)
            if job.get('tool_order'):
                job['tool_order'] = [ids.get(t, t) for t in job['tool_order']]
            new = Job(**job)
            new._root = ws.data
            ws.job = new
            ws.save()
            return ws.state()

    @app.get('/api/printer/live/sheet')
    def live_sheet():
        '''The touches of the last live plot's sheet (plot-data/live/sheet.json).'''
        live, path = ws.run.live, ws.data / 'live' / 'sheet.json'
        if live:
            return live.dump()
        return json.loads(path.read_text()) if path.exists() else {'pts': []}

    @app.post('/api/printer/upload')
    def upload(body: dict = Body(default={})):
        '''Send the G-code to Klipper; {"start": true} starts it too.'''
        gcode, name, bad = ws.sliced()
        if bad:
            raise HTTPException(409, f'not sending it, the pen would be too low off the paper: {bad[0]}')
        url = moonraker()
        data = {'print': 'true'} if body.get('start') else {}
        try:
            r = requests.post(f'{url}/server/files/upload', files={'file': (name, gcode.encode(), 'text/plain')},
                              data=data, timeout=30)
            r.raise_for_status()
        except Exception as e:
            raise HTTPException(502, f'Moonraker at {url}: {e}')
        return {'ok': True, 'file': name, 'started': bool(body.get('start')), 'result': r.json()}

    # the Sheet tab (sheet_api.py): its bed step moves the printer, shoots the tool camera, runs live
    app.include_router(sheet_api.router(ws, {'moonraker': moonraker, 'toolcam': toolcam_base, 'launch': launch}))
    return app


app = None


def main(host='0.0.0.0', port=4220, data=None, reload=False):
    import uvicorn
    if data:
        os.environ['LIMN_PLOT_DATA'] = str(Path(data).resolve())
    os.environ['LIMN_PLOT_PORT'] = str(port)        # the tool camera's scans fetch from this server (cameras())
    if reload:
        # Restarts when plot/ changes; the page itself is read from disk on every load
        uvicorn.run('plot.server:create_app', factory=True, host=host, port=port, reload=True,
                    reload_dirs=[str(Path(__file__).parent)])
    else:
        uvicorn.run(create_app(), host=host, port=port)
