# Limn plot - the Sheet tab's API: stickers laid out on an A4 page (sheet.py), printed from the browser
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Kept in <data>/sheet: sheet.json, the stickers' files (files/), each print's sheet as it was printed
# (printed/<stamp>.json): what is on a paper put on the bed later, whatever the layout became since.
# The bed step (sheet_bed.py): a printed half on the frame, its marks found by the tool camera, the fit,
# its stickers cut by force as a live run (the Plot tab's run card). hooks: the server's moonraker(),
# toolcam_base() and launch(new) (a run begun in ws.run).
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from . import sheet as S
from . import sheet_bed as B
from . import svg
from .emit import job_machine, load


class Store:
    def __init__(self, data):
        self.data = Path(data) / 'sheet'
        self.files = self.data / 'files'
        self.files.mkdir(parents=True, exist_ok=True)
        self.path = self.data / 'sheet.json'
        self.sheet = S.Sheet.model_validate_json(self.path.read_text()) if self.path.exists() else S.Sheet()
        self.undos, self.redos = [], []
        self.lock = threading.RLock()

    def save(self):
        self.path.write_text(self.sheet.model_dump_json(indent=2) + '\n')

    def remember(self):
        self.undos = self.undos[-99:] + [self.sheet.model_dump_json()]
        self.redos = []

    def step(self, back=True):
        src, dst = (self.undos, self.redos) if back else (self.redos, self.undos)
        if not src:
            return False
        dst.append(self.sheet.model_dump_json())
        self.sheet = S.Sheet.model_validate_json(src.pop())
        self.save()
        return True

    def item(self, iid):
        it = next((i for i in self.sheet.items if i.id == iid), None)
        if not it:
            raise HTTPException(404, f'no sticker {iid}')
        return it

    def printed(self, stamp):
        out = self.data / 'printed'
        out.mkdir(exist_ok=True)
        (out / f'{stamp}.json').write_text(self.sheet.model_dump_json(indent=2) + '\n')


def router(ws, hooks=None):
    st = Store(ws.data)
    hooks = hooks or {}
    bed = {}                                # the paper on the bed: printed, half, pass, finder
    api = APIRouter()
    frame = lambda: S.Frame(job_machine(ws.job))

    def state():
        return S.state(st.sheet, st.data, frame())

    def unique(name):
        stem = re.sub(r'[^\w-]+', '-', Path(name).stem).strip('-') or 'sticker'
        ids = {i.id for i in st.sheet.items}
        n, out = 1, stem
        while out in ids:
            n += 1
            out = f'{stem}-{n}'
        return out

    @api.get('/api/sheet')
    def get_sheet():
        with st.lock:
            return state()

    @api.post('/api/sheet/items')
    async def add(files: list[UploadFile] = File(...)):
        added = []
        for f in files:
            data = await f.read()
            with st.lock:
                iid = unique(f.filename or 'sticker')
                path = st.files / f'{iid}-{int(time.time() * 1000)}.svg'
                path.write_bytes(data)
                try:
                    d = svg.load_cached(path)
                except Exception as e:
                    path.unlink()
                    raise HTTPException(400, f'{f.filename}: not an SVG I can read ({e})')
                if not d.shapes and not d.images:
                    path.unlink()
                    raise HTTPException(400, f'{f.filename}: nothing drawn in it')
                st.remember()
                it = S.Item(id=iid, name=Path(f.filename or iid).stem, svg=str(path.relative_to(st.data)))
                spot = S.place_free(st.sheet, st.data, frame(), it)
                if spot:
                    it = it.model_copy(update={'x': spot[0], 'y': spot[1]})
                st.sheet.items.append(it)
                st.save()
                added.append(iid)
        with st.lock:
            return {'added': added, 'state': state()}

    @api.patch('/api/sheet/items/{iid}')
    def change(iid: str, body: dict = Body(...)):
        with st.lock:
            it = st.item(iid)
            keys = {'name', 'x', 'y', 'rotate', 'scale', 'cut', 'margin'}
            if set(body) - keys:
                raise HTTPException(400, f'unknown: {", ".join(set(body) - keys)}')
            if 'rotate' in body:
                body['rotate'] = int(round(float(body['rotate']) / 90)) * 90 % 360
            new = S.Item(**{**it.model_dump(), **body})
            st.remember()
            st.sheet.items[st.sheet.items.index(it)] = new
            st.save()
            return state()

    @api.post('/api/sheet/items/{iid}/duplicate')
    def duplicate(iid: str):
        with st.lock:
            it = st.item(iid)
            new = it.model_copy(update={'id': unique(it.id)})
            spot = S.place_free(st.sheet, st.data, frame(), new)
            new = new.model_copy(update={'x': spot[0], 'y': spot[1]} if spot else {'x': it.x + 5, 'y': it.y + 5})
            st.remember()
            st.sheet.items.append(new)
            st.save()
            return {'id': new.id, 'state': state()}

    @api.post('/api/sheet/items/{iid}/free')
    def free_spot(iid: str):
        '''The item moved to the first spot where it fits a pass and clears the others.'''
        with st.lock:
            it = st.item(iid)
            spot = S.place_free(st.sheet, st.data, frame(), it)
            if not spot:
                raise HTTPException(409, f'{iid}: no free spot for it on the sheet')
            st.remember()
            st.sheet.items[st.sheet.items.index(it)] = it.model_copy(update={'x': spot[0], 'y': spot[1]})
            st.save()
            return state()

    @api.delete('/api/sheet/items/{iid}')
    def remove(iid: str):
        with st.lock:
            it = st.item(iid)
            st.remember()
            st.sheet.items.remove(it)       # its file stays: undo brings it back
            st.save()
            return state()

    @api.patch('/api/sheet')
    def settings(body: dict = Body(...)):
        with st.lock:
            if set(body) - {'marks', 'gap'}:
                raise HTTPException(400, 'only marks and gap')
            st.remember()
            st.sheet = S.Sheet(**{**st.sheet.model_dump(), **body})
            st.save()
            return state()

    @api.post('/api/sheet/undo')
    def undo(redo: bool = False):
        with st.lock:
            if not st.step(back=not redo):
                raise HTTPException(409, f'nothing to {"redo" if redo else "undo"}')
            return state()

    @api.get('/api/sheet/files/{iid}.svg')
    def file(iid: str):
        with st.lock:
            it = st.item(iid)
            d = S.drawing(st.data, it)
            text = (st.data / it.svg).read_text(errors='replace')
        return Response(S.preview(text, *d.size), media_type='image/svg+xml', headers={'Cache-Control': 'no-cache'})

    def page(stamp=''):
        with st.lock:
            return S.page_svg(st.sheet, st.data, frame(), stamp)

    @api.get('/api/sheet/page.svg')
    def page_svg():
        return Response(page(), media_type='image/svg+xml')

    @api.get('/sheet/print', response_class=HTMLResponse)
    def print_page():
        '''The page at its size for the browser's print dialog (100 %, no margins); kept as printed.'''
        stamp = time.strftime('%m%d-%H%M')
        with st.lock:
            st.printed(stamp)
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>limn sheet ' + stamp + '</title>'
            '<style>@page { size: A4 portrait; margin: 0 } html, body { margin: 0 } svg { display: block }'
            '@media screen { body { background: #888 } svg { background: #fff; margin: 12px auto; box-shadow: 0 2px 12px #0006 } }'
            '</style>' + page(stamp) + '<script>addEventListener("load", () => setTimeout(print, 300))</script>')

    @api.get('/api/sheet/pdf')
    def pdf():
        if not shutil.which('rsvg-convert'):
            raise HTTPException(501, 'no rsvg-convert on the server: print, and save as PDF from the dialog')
        stamp = time.strftime('%m%d-%H%M')
        with st.lock:
            st.printed(stamp)
        out = subprocess.run(['rsvg-convert', '-f', 'pdf'], input=page(stamp).encode(), capture_output=True, timeout=120)
        if out.returncode:
            raise HTTPException(500, f'rsvg-convert: {out.stderr.decode(errors="replace")[-300:]}')
        return Response(out.stdout, media_type='application/pdf',
                        headers={'Content-Disposition': f'attachment; filename="limn-sheet-{stamp}.pdf"'})

    # The bed: a printed half on the frame

    @api.get('/api/sheet/printed')
    def printed():
        out = []
        for f in sorted((st.data / 'printed').glob('*.json'), reverse=True):
            try:
                n = len(S.Sheet.model_validate_json(f.read_text()).items)
            except ValueError:
                continue
            out.append({'stamp': f.stem, 'items': n})
        return out

    def busy():
        job = ws.printer_job
        if ws.run.live or (job and not job['done']):
            raise HTTPException(409, f"the printer is busy with {job['what'] if job else 'a run'}")
        f = bed.get('finder')
        if f and not f.state['done']:
            raise HTTPException(409, 'the marks are being found')

    def knife_tool():
        with ws.lock:
            ws.fetch_tags()
            _, tools = load(ws.job, ws.tags)
        knives = [t for t in tools.values() if t.kind == 'knife' and t.holder]
        if not knives:
            raise HTTPException(409, 'no knife in the holders (a tag naming a knife pen)')
        t = knives[0]
        return {'id': t.id, 'call': t.call, 'holder': t.holder, 'pen': t.pen, 'd': t.d, 'name': t.name, 'color': t.color}

    def bed_state():
        f = bed.get('finder')
        out = {k: bed.get(k) for k in ('printed', 'half', 'pass')}
        out['finder'] = f.state if f else None
        out['cut'] = B.CUT
        fit = f.state.get('fit') if f and f.state['done'] and not f.state['error'] else None
        if fit:
            sheet = S.Sheet.model_validate_json((st.data / 'printed' / f"{bed['printed']}.json").read_text())
            items, left = B.stickers(sheet, st.data, frame(), bed['half'] - 1, bed['pass'], fit['matrix'])
            out['plan'] = {'items': [{'id': i['id'], 'name': i['name']} for i in items], 'left': left}
        return out

    @api.get('/api/sheet/bed')
    def get_bed():
        return bed_state()

    @api.post('/api/sheet/bed/find')
    def find_marks(body: dict = Body(...)):
        '''{printed, half 1|2, pass A|B}: the empty head finds that half's marks (moves the printer).'''
        stamp, half, pass_ = str(body.get('printed', '')), int(body.get('half', 0)), str(body.get('pass', ''))
        if not (st.data / 'printed' / f'{stamp}.json').exists() or half not in (1, 2) or pass_ not in ('A', 'B'):
            raise HTTPException(400, 'printed: a printed sheet, half: 1 or 2, pass: A or B')
        if not hooks.get('toolcam') or not hooks['toolcam']():
            raise HTTPException(409, 'no tool camera (LIMN_TOOLCAM) with a lens')
        busy()
        keep = st.data / 'bed' / f"{time.strftime('%Y%m%d-%H%M%S')}-{stamp}-h{half}{pass_}"
        f = B.Finder(hooks['moonraker'](), hooks['toolcam'](), frame(), half - 1, pass_ == 'B', keep=keep)
        bed.update({'printed': stamp, 'half': half, 'pass': pass_, 'finder': f})
        f.thread.start()
        return bed_state()

    @api.post('/api/sheet/bed/cut')
    def cut(body: dict = Body(default={})):
        '''The found half's stickers cut by force, as a live run: {g, passes, alternate, dig_max, ids}.'''
        f = bed.get('finder')
        fit = f.state.get('fit') if f and f.state['done'] and not f.state['error'] else None
        if not fit:
            raise HTTPException(409, 'find the marks first')
        busy()
        sheet = S.Sheet.model_validate_json((st.data / 'printed' / f"{bed['printed']}.json").read_text())
        items, _ = B.stickers(sheet, st.data, frame(), bed['half'] - 1, bed['pass'], fit['matrix'])
        if body.get('ids'):
            items = [i for i in items if i['id'] in set(body['ids'])]
        if not items:
            raise HTTPException(409, 'nothing to cut in this pass')
        opts = {k: body[k] for k in ('g', 'passes', 'alternate', 'dig_max') if k in body}
        steps = B.knife_steps(items, knife_tool(), **{**B.CUT, **opts})
        ws.run.begin(steps, {'xy': False, 'pause_after': [], 'live': B.LIVE, 'live_base': 'defaults',
                             'sheet': {'printed': bed['printed'], 'half': bed['half'], 'pass': bed['pass'], **opts}})
        return hooks['launch'](new=True)

    return api
