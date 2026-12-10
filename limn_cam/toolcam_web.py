# Limn cam - the tool camera's HTTP API, mounted by the plot server (plot/server.py) where the camera is plugged in
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
#   GET  /api/toolcam                     state
#   GET  /api/toolcam/picture.jpg|png     ?view=marks|color|grey|mosaic|frame (mosaic, frame: raw)
#                                         &lease=0: the frame there is drawn again, no captures for it;
#                                         &lease=<s>: captures that long; &lease=auto: 3 s only while the
#                                         client polls < 0.6 s apart (Fluidd adaptive: focused fast, idle 1/s)
#                                         JPEG while no new frames come: dimmed, with why (IMU, asleep, a job)
#   GET  /api/toolcam/stream.mjpg         ?view=..  a picture each time the averaged frame moves (a webcam for Fluidd);
#                                         none for 5 s: the last one dimmed, with why
#   GET  /api/toolcam/raw.npz             the newest capture's samples + meta
#   POST /api/toolcam/leds {mask} | {led: 'W', on: true}, and/or {level: ‰} (all) | {levels: [w, n, e, s]}
#   POST /api/toolcam/regs {exposure, gain} | {regs: '01 49 10 ..'}   /auto_exposure   /reset   /white   /calib/{dark|flat}
#   POST /api/toolcam/sleep {on}          asleep: no captures, the sensor powered down; awake: its registers restored
#   POST /api/toolcam/settings {..}       {mode: marks|colour|raw|preview} sets that mode's own first
#   POST /api/toolcam/pause {paused}   /save {name}
#   POST /api/toolcam/snap {frames, mode, name, save, moved}   `frames` new captures (default: the mode's average),
#                                         saved unless save=false; moved=false: one under way counts (no move before)
#   GET  /api/toolcam/imu                 the head's MPU now: accel x, y, z in g (its own axes), temperature
#   POST /api/toolcam/imu/start {max_s}   records the MPU at 1 kHz (captures wait)   /imu/stop -> the samples:
#                                         {t0: wall s, dt: s, n, data: base64 int16 big-endian x y z, per_g, meta}
#   GET  /api/toolcam/boards              the calibration boards (boards.toml)
#   POST /api/toolcam/calibrate {board, at, approach, settle}   the lens: a sweep over the board (moves the head,
#                                         through Moonraker), fitted, saved if good enough (toolcam_cal.py); at: a
#                                         printed label's centre on the bed, mm (the sweep goes round it)
#   POST /api/toolcam/calibrate/stop   /calibrate/fit {run, board}: a kept run fitted again (no moves)
#   POST /api/toolcam/calibrate/offset {x, y, pitch, z}  the camera's offset + the paper's scale from a 3 x 3
#                                         grid of crosses a pen plotted there (pitch apart) on paper at z
#   GET  /api/toolcam/rectified.jpg       ?ppm=16&view=color&fresh=1: a fresh picture on the bed's mm, +X right,
#                                         +Y up, centred where the camera looks (X-Toolcam-Half: its half side, mm)
#   GET  /api/toolcam/lens                the lens in force (lens.json)
#   POST /api/toolcam/to_bed {px: [[x, y]..], head: [x, y], z}  -> bed mm   /to_px {bed, head, z} -> px
# Klipper's TOOLCAM_* macros (ext/limn/toolcam.py) call these on localhost.
# A plot server elsewhere (LIMN_TOOLCAM=http://<pi>:4219) passes them through: proxy().
import base64
import io
import time

import httpx
import numpy as np
from PIL import Image
from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from . import lenscal, toolcam_cal
from .toolcam import IMU_PER_G, LEASE_S, LEDS, VIEWS, BoardError, Camera

AUTO_S, AUTO_GAP_S = 3.0, 0.6     # lease=auto: captures for, while polled faster than (s)


def router(cam: Camera, moonraker=None):
    '''moonraker: -> Moonraker's URL (the calibration moves the head).'''
    r = APIRouter(prefix='/api/toolcam')
    calibration = {}                # the newest: toolcam_cal.Calibration

    polled = {}                     # lease=auto: a client's last snapshot (monotonic)
    shown_map = {}                  # the undistorted view's remap, by the lens and the picture's turn

    def show(view, fmt, quality=90, frame=None, live=False):
        '''A picture as cam.render() draws it, undistorted when the settings say (undistort) and there is a
        lens for these settings: the same axes as the picture, square pixels, true mm (lenscal.rect_map).'''
        import cv2
        body = cam.render(view, fmt, quality, frame=frame, live=live)
        view = view or cam.settings['view']
        if body is None or not cam.settings.get('undistort') or view in ('frame', 'mosaic'):
            return body
        lens = lenscal.load(cam.data / 'calib')
        s = cam.settings
        if lens is None or lens.picture.get('rotate') != s.get('rotate') or lens.picture.get('flip') != s.get('flip'):
            return body
        key = (lens.meta.get('date'), lens.meta.get('saved'), s.get('resolution'))
        if key not in shown_map:
            shown_map.clear()
            half = 1.2 * lens.square(r=300)
            ppm = lens.picture.get('size', (404, 408))[0] / (2 * half)
            shown_map[key] = lens.rect_map(half, ppm, frame='picture', r=300)
        mx, my = shown_map[key]
        img = Image.open(io.BytesIO(body))
        if img.size != tuple(lens.picture.get('size', img.size)):
            return body                     # half resolution: as it is
        out = cv2.remap(np.asarray(img), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        buf = io.BytesIO()
        Image.fromarray(out).save(buf, fmt, **({'quality': quality} if fmt == 'JPEG' else {}))
        return buf.getvalue()

    def lease_s(lease, client=''):
        '''lease=1|true: the usual 10 s of captures; 0|false: none; a number of seconds: that long;
        auto: AUTO_S only while this client polls faster than AUTO_GAP_S (Fluidd's adaptive camera polls
        at target_fps while its window has focus, target_fps_idle (>= 1/s) while not: idle, no captures).'''
        v = str(lease).strip().lower()
        if v == 'auto':
            now = time.monotonic()
            last, polled[client] = polled.get(client, 0.0), now
            return AUTO_S if now - last < AUTO_GAP_S else 0.0
        if v in ('true', 'yes', ''):
            return LEASE_S
        if v in ('false', 'no'):
            return 0.0
        try:
            return LEASE_S if float(v) == 1 else max(0.0, float(v))
        except ValueError:
            raise HTTPException(400, 'lease: 0, 1 or seconds')

    def picture(view, fmt, quality=90, lease='1', client=''):
        if view and view not in VIEWS:
            raise HTTPException(400, f'view: one of {VIEWS}')
        seconds = lease_s(lease, client)
        if seconds or cam.frame is None:
            cam.keep(seconds or LEASE_S)    # a snapshot poller (Fluidd) keeps it capturing that long
        with cam.changed:           # none yet (idle since the start): the first one
            cam.changed.wait_for(lambda: cam.frame is not None, 10)
        body = show(view or None, fmt, quality)
        still = cam.why_still()
        old = cam.frame_at is None or time.time() - cam.frame_at > 3
        if not still and not seconds and old and str(lease).lower() == 'auto':
            still = 'idle: focus the window for live'
        if still and fmt == 'JPEG':         # Fluidd's snapshots: say why the picture stands still
            return cam.card(body, still, fmt, quality)
        if body is None:
            raise HTTPException(503, cam.error or 'no frame yet')
        return body

    def wait_count(want, timeout):
        with cam.changed:
            if not cam.changed.wait_for(lambda: cam.count >= want, timeout):
                raise HTTPException(504, cam.error or 'no new frame in time')

    @r.get('')
    def state():
        job = calibration.get('job')
        return {**cam.state(), 'lens': toolcam_cal.summary(cam), 'calibration': job.state if job else None}

    @r.get('/picture.jpg')
    def picture_jpg(request: Request, view: str = '', quality: int = 90, lease: str = '1'):
        client = request.client.host if request.client else ''     # uvicorn: the proxy's X-Forwarded-For
        return Response(picture(view, 'JPEG', quality, lease, client), media_type='image/jpeg',
                        headers={'Cache-Control': 'no-store'})

    @r.get('/picture.png')
    def picture_png(view: str = '', lease: str = '1'):
        return Response(picture(view, 'PNG', lease=lease), media_type='image/png', headers={'Cache-Control': 'no-store'})

    @r.get('/stream.mjpg')
    def stream(view: str = '', quality: int = 85):
        def frames():
            # each part closed by the next boundary at once: a browser shows a part only once that comes
            yield b'--frame\r\n'
            seq = -1
            while True:                 # pulled only while the viewer is there: each frame renews the lease
                cam.keep()
                with cam.changed:
                    fresh = cam.changed.wait_for(lambda: cam.seq != seq, timeout=5)
                    seq = cam.seq
                body = show(view or None, 'JPEG', quality, live=True)
                still = None if fresh else cam.why_still() or 'no new frame'
                if still:                   # nothing new in 5 s: the last picture dimmed, and why
                    body = cam.card(body, still, 'JPEG', quality)
                if body:
                    head = b'Content-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(body)
                    yield head + body + b'\r\n--frame\r\n'
        return StreamingResponse(frames(), media_type='multipart/x-mixed-replace; boundary=frame')

    @r.get('/raw.npz')
    def raw():
        with cam.lock:
            last = cam.last
        if not last:
            raise HTTPException(503, 'no capture yet')
        buf = io.BytesIO()
        np.savez(buf, **last)
        return Response(buf.getvalue(), media_type='application/octet-stream',
                        headers={'Content-Disposition': 'attachment; filename="toolcam-raw.npz"'})

    def job(name, fn, wake=True):
        '''wake: a sleeping sensor is woken first (captures and writes need it running).'''
        cam.queue(name, fn, wake)
        return cam.state()

    @r.post('/leds')
    def leds(body: dict = Body(...)):
        mask = levels = None
        if 'mask' in body:
            mask = int(body['mask']) & 0xF
        elif 'led' in body:
            bit = 1 << LEDS.index(str(body['led']).upper())
            mask = cam.leds | bit if body.get('on', True) else cam.leds & ~bit
        if 'levels' in body:
            levels = [int(v) for v in body['levels']]
        elif 'level' in body:
            levels = [int(body['level'])] * len(LEDS)
        if levels is not None and (len(levels) != len(LEDS) or not all(0 <= v <= 1000 for v in levels)):
            raise HTTPException(400, f'levels: {len(LEDS)} of 0..1000 (‰), or level: one for all')
        if mask is None and levels is None:
            raise HTTPException(400, 'mask, led + on, level or levels')
        return job(f'leds {mask} {levels}', lambda: cam.set_leds(mask, levels), wake=False)

    @r.post('/regs')
    def regs(body: dict = Body(...)):
        if body.get('regs'):        # all 8, as the read-back shows them
            try:
                want = [int(v, 16) & 0xFF for v in str(body['regs']).split()]
            except ValueError:
                want = []
            if len(want) != 8:
                raise HTTPException(400, 'regs: 8 hex bytes, eg. 01 49 10 23 89 01 00 00')
            return job('regs', lambda: cam.write(want))
        e, g = body.get('exposure'), body.get('gain')
        return job('regs', lambda: cam.set_regs(None if e is None else int(e, 0) if isinstance(e, str) else e,
                                                 None if g is None else int(g, 0) if isinstance(g, str) else g))

    @r.post('/auto_exposure')
    def auto_exposure():
        return job('auto exposure', cam.auto_exposure)

    @r.post('/reset')
    def reset():
        return job('reset', cam.reset_sensor)

    @r.post('/sleep')
    def sleep(body: dict = Body(default={})):
        on = bool(body.get('on', True))
        return job('sleep' if on else 'wake', lambda: cam.sleep(on), wake=False)

    @r.post('/white')
    def white():
        return job('white', cam.white_ref, wake=False)     # from the frame there

    @r.post('/calib/{what}')
    def calib(what: str):
        if what not in ('dark', 'flat'):
            raise HTTPException(400, 'dark or flat')
        return job(f'calib {what}', lambda: cam.calib(what))

    @r.post('/settings')
    def settings(body: dict = Body(...)):
        try:
            cam.set_settings(body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return cam.state()

    @r.post('/pause')
    def pause(body: dict = Body(default={})):
        cam.paused = bool(body.get('paused', True))
        return cam.state()

    @r.post('/save')
    def save(body: dict = Body(default={})):
        return {'saved': cam.save(body.get('name'))}

    def board_call(fn):
        try:
            return fn()
        except BoardError as e:
            raise HTTPException(503, str(e))

    @r.get('/imu')
    def imu():
        return board_call(cam.imu_read)

    @r.post('/imu/start')
    def imu_start(body: dict = Body(default={})):
        board_call(lambda: cam.imu_start(float(body.get('max_s', 600))))
        return {'recording': True}

    @r.post('/imu/stop')
    def imu_stop():
        out = board_call(cam.imu_stop)
        raw = np.round(out['xyz'] * IMU_PER_G).astype('>i2')
        return {'t0': out['t0'], 'dt': out['dt'], 'n': len(raw), 'per_g': IMU_PER_G, 'meta': out['meta'],
                'data': base64.b64encode(raw.tobytes()).decode()}

    @r.post('/snap')
    def snap(body: dict = Body(default={})):
        '''Fresh frames only (the head just stopped): the old ones are dropped, `frames` new ones averaged.'''
        if body.get('mode'):
            settings({'mode': body['mode']})
        n = int(body.get('frames') or cam.settings['average'])
        woken = 0
        if cam.asleep or cam.busy or cam.jobs:  # a wake (~5 s with the registers), reset or write first
            woken = 20 * (1 + len(cam.jobs) + cam.asleep)
        timeout = float(body.get('timeout', 5 + 2.5 * n + woken))
        cam.fresh()
        want = cam.ask(n, bool(body.get('moved', True)))    # n captures, none after; wakes it if asleep
        try:
            wait_count(want, timeout)
        finally:                    # a viewer's lease stays
            cam.unask(want)
        if not body.get('save', True):
            return {'saved': None, 'seq': cam.seq}
        stem = cam.save(body.get('name'))
        return {'saved': stem, 'seq': cam.seq}

    # calibration (lenscal.py, toolcam_cal.py)

    def board_named(name):
        boards = lenscal.boards()
        if name not in boards:
            raise HTTPException(400, f'board: one of {sorted(boards)}')
        return boards[name]

    @r.get('/boards')
    def boards():
        return {k: vars(b) for k, b in lenscal.boards().items()}

    @r.post('/calibrate')
    def calibrate(body: dict = Body(default={})):
        from .moonraker import Moonraker
        job = calibration.get('job')
        if job and not job.state['done']:
            raise HTTPException(409, f"calibrating already: {job.state['i']}/{job.state['n']}")
        if moonraker is None:
            raise HTTPException(400, 'no Moonraker here (LIMN_MOONRAKER)')
        board = board_named(body.get('board', 'a5-frame'))
        if not (board.head_x and board.head_y):         # put down anywhere (a printed label): where it is
            if not body.get('at'):
                raise HTTPException(400, f'board {board.name}: where is it? at: [x, y], its centre on the bed (mm)')
            try:
                board = toolcam_cal.placed(board, body['at'], lenscal.load(cam.data / 'calib'))
            except (TypeError, ValueError, IndexError) as e:
                raise HTTPException(400, str(e))
        kw = {k: float(body[k]) for k in ('approach', 'settle') if body.get(k) is not None}
        calibration['job'] = toolcam_cal.Calibration(cam, Moonraker(moonraker()), board, **kw).start()
        return calibration['job'].state

    @r.post('/calibrate/offset')
    def calibrate_offset(body: dict = Body(...)):
        from .moonraker import Moonraker
        job = calibration.get('job')
        if job and not job.state['done']:
            raise HTTPException(409, f"calibrating already: {job.state['i']}/{job.state['n']}")
        if moonraker is None:
            raise HTTPException(400, 'no Moonraker here (LIMN_MOONRAKER)')
        sites = body.get('sites') or toolcam_cal.grid_sites(float(body['x']), float(body['y']),
                                                            float(body.get('pitch', 6.0)))
        try:
            calibration['job'] = toolcam_cal.Offset(cam, Moonraker(moonraker()), sites, float(body['z'])).start()
        except (KeyError, ValueError) as e:
            raise HTTPException(400, f'offset: {e}')
        return calibration['job'].state

    rect_cache = {}

    @r.get('/rectified.jpg')
    def rectified(ppm: float = 16.0, view: str = 'color', fresh: int = 1, quality: int = 90):
        import cv2
        lens = lens_or_404()
        if view not in VIEWS:
            raise HTTPException(400, f'view: one of {VIEWS}')
        if fresh:
            cam.fresh()
            want = cam.ask(1, True)
            try:
                wait_count(want, 40)
            finally:
                cam.unask(want)
        key = (lens.meta.get('date'), lens.meta.get('offset_date'), ppm)
        if key not in rect_cache:
            rect_cache.clear()
            half = lens.square()
            rect_cache[key] = (half, *lens.rect_map(half, ppm))
        half, mx, my = rect_cache[key]
        with cam.lock:
            frame = cam.frame
        if frame is None:
            raise HTTPException(503, cam.error or 'no frame yet')
        img = np.asarray(Image.open(io.BytesIO(cam.render(view, 'PNG', frame=frame))).convert('RGB'))
        out = cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        buf = io.BytesIO()
        Image.fromarray(out).save(buf, 'JPEG', quality=quality)
        return Response(buf.getvalue(), media_type='image/jpeg', headers={
            'Cache-Control': 'no-store', 'X-Toolcam-Half': f'{half:.3f}',
            'X-Toolcam-Offset': ','.join(f'{v:.3f}' for v in lens.offset)})

    @r.post('/calibrate/stop')
    def calibrate_stop():
        job = calibration.get('job')
        if job:
            job.stop()
        return job.state if job else None

    @r.post('/calibrate/fit')
    def calibrate_fit(body: dict = Body(...)):
        folder = cam.data / 'calib' / 'runs' / str(body['run'])
        if '/' in str(body['run']) or not (folder / 'shots.json').exists():
            raise HTTPException(404, f"no run {body['run']}")
        board = board_named(body.get('board') or str(body['run']).split('-', 2)[-1])
        try:
            _, rep = toolcam_cal.fit_run(cam, folder, board, save=bool(body.get('save', True)))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return rep

    def lens_or_404():
        lens = lenscal.load(cam.data / 'calib')
        if lens is None:
            raise HTTPException(404, 'no lens yet: TOOLCAM_CALIBRATE')
        return lens

    @r.get('/lens')
    def lens():
        return lens_or_404().to_json()

    @r.post('/to_bed')
    def to_bed(body: dict = Body(...)):
        bed = lens_or_404().to_bed(np.atleast_2d(body['px']), body['head'], body.get('z'))
        return {'bed': bed.tolist()}

    @r.post('/to_px')
    def to_px(body: dict = Body(...)):
        px = lens_or_404().to_px(np.atleast_2d(body['bed']), body['head'], body.get('z'))
        return {'px': px.tolist()}

    return r


def proxy(base: str, transport: httpx.AsyncBaseTransport | None = None):
    '''The camera plugged into the plot server at `base`: its /api/toolcam passed through, the stream too.'''
    r = APIRouter(prefix='/api/toolcam')
    up = base.rstrip('/') + '/api/toolcam'
    # a snap waits for its frames (a wake first: ~1 min); a stream ends when its viewer goes
    client = httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5), transport=transport)
    keep = ('content-type', 'cache-control', 'content-disposition')

    @r.api_route('', methods=['GET', 'POST'])
    @r.api_route('/{path:path}', methods=['GET', 'POST'])
    async def passthrough(request: Request, path: str = ''):
        ctype = request.headers.get('content-type')
        req = client.build_request(request.method, up + ('/' + path if path else ''), params=request.query_params,
                                   content=await request.body(), headers={'content-type': ctype} if ctype else {})
        try:
            resp = await client.send(req, stream=True)
        except httpx.HTTPError as e:
            raise HTTPException(502, f'the tool camera at {base}: {e!r}')
        headers = {k: v for k, v in resp.headers.items() if k in keep}
        if resp.headers.get('content-type', '').startswith('multipart/'):
            async def body():
                try:
                    async for chunk in resp.aiter_raw():
                        yield chunk
                finally:                    # the viewer left: the Pi's stream ends, its lease runs out
                    await resp.aclose()
            return StreamingResponse(body(), status_code=resp.status_code, headers=headers)
        try:
            return Response(await resp.aread(), status_code=resp.status_code, headers=headers)
        finally:
            await resp.aclose()

    return r
