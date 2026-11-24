# Limn plot - a run: a live plot that can always be gone on with
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The steps as they were when it started are kept with where it is (live/run.json,
# live/run-steps.json), so a stopped, failed or power-cut run restarts at any stroke, on
# the same sheet, whatever happened to the job or this process since. Trouble it can go
# on from waits for a decision, pen up, motors on; the rest ends it, and it is restarted.
import http.client
import json
import os
import re
import socket
import time
import urllib.error
from pathlib import Path

from .live import PlotError, Stopped, at_holder, fix_swaps, plot_job

# kind: (title, ends the run, what can be done, what to do)
KINDS = {
    'shutdown': ('Klipper stopped', True, [], 'Fix what stopped it, restart the firmware, home, then restart the run here.'),
    'home': ('Homing failed', True, [], 'Clear the axis, home, then restart the run here.'),
    'link': ('Lost the printer', False, ['retry', 'stop'], 'Check Moonraker and the network, then retry.'),
    'tag': ('Tag not read', False, ['retry', 'skip', 'stop'], 'The rack knows the pen: put the tool right and retry.'),
    'dock': ('Dock problem', False, ['retry', 'skip', 'stop'],
             'Clear it from Machine (unlock, _DOCK_TOOL, jog), then retry the pick.'),
    'force': ('Force limit', False, ['tare', 'retry', 'skip', 'stop'], 'Check the pen and the paper, tare, then retry.'),
    'calibration': ('Touch or XY failed', False, ['retry', 'skip', 'stop'],
                    'Check the pen tip and the strip, then measure again.'),
    'other': ('Plot stopped', False, ['retry', 'skip', 'stop'], 'Read the message, fix it, then retry.'),
}
PATTERNS = [
    ('shutdown', r'shutdown|klippy|emergency|lost communication|\bmcu\b|not ready'),
    ('tag', r'\b(tag|rfid|pn532)\b'),
    ('dock', r'\bholder\b|\bdock|undock|on the head|\bkey\b|tool_holder'),
    ('force', r'\blit\b|force|grams|\d\s*g\b|crash|load cell|touch line'),
    ('home', r'not homed|must home|homing|no trigger on (stepper|[xyzk]\b)|endstop'),
    ('calibration', r'xy offset|strip|probe|touch|surface|no trigger'),
]


def classify(e, klippy=None):
    '''An error -> {kind, title, fatal, actions, hint, message}.'''
    msg = str(e) or type(e).__name__
    kind = 'other'
    if klippy in ('shutdown', 'error', 'startup'):
        kind = 'shutdown'
    elif isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout,
                        http.client.HTTPException)):
        kind = 'link'
    else:
        kind = next((k for k, p in PATTERNS if re.search(p, msg, re.I)), 'other')
    title, fatal, actions, hint = KINDS[kind]
    return {'kind': kind, 'title': title, 'fatal': fatal, 'actions': actions, 'hint': hint,
            'message': msg[:500], 'at': round(time.time())}


def _write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, separators=(',', ':')))
    os.replace(tmp, path)


class Run:
    def __init__(self, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path, self.steps_path = self.dir / 'run.json', self.dir / 'run-steps.json'
        self.live, self.steps, self.saved_at = None, None, 0.0
        self.link_tries = 0
        try:
            self.meta = json.loads(self.meta_path.read_text())
        except (OSError, ValueError):
            self.meta = None
        if self.meta and self.meta['status'] == 'running':      # this process died with it, or the power
            self.meta['status'] = 'interrupted'
            self.save()

    def save(self):
        self.saved_at = time.monotonic()
        _write(self.meta_path, self.meta)

    @property
    def active(self):
        return bool(self.meta and self.meta['status'] == 'running')

    def begin(self, steps, options):
        ops, n = [], 0
        for st_ in steps:
            pause = st_.get('pause') is not None
            ops.append({'kind': 'pause' if pause else 'pen', 'note': st_.get('pause') or '', 'tool': st_.get('tool'),
                        'name': st_.get('name') or st_.get('tool') or '', 'color': st_.get('color'),
                        'holder': st_.get('holder'), 'swap': st_.get('swap'), 'start': n, 'strokes': len(st_['paths'])})
            n += len(st_['paths'])
        self.steps = steps
        _write(self.steps_path, steps)
        self.meta = {'id': time.strftime('%Y%m%d-%H%M%S'), 'status': 'running', 'op': 0, 'done': 0, 'total': n,
                     'ops': ops, 'options': options, 'error': None, 'swapped': [], 'held': {}, 'touches': 0,
                     'started': round(time.time()), 'updated': round(time.time()), 'restarts': 0}
        self.save()

    def load_steps(self):
        if self.steps is None:
            self.steps = json.loads(self.steps_path.read_text())
        return self.steps

    def where(self, op=None, done=None):
        '''A place to restart from -> (op, done), within the run.'''
        m = self.meta
        ops = m['ops']
        if op is None and done is None:
            op, done = m['op'], m['done']
        elif op is None:
            done = max(0, min(int(done), m['total']))
            op = next((i for i, o in enumerate(ops) if o['kind'] == 'pen' and done < o['start'] + o['strokes']),
                      len(ops) - 1)
        op = max(0, min(int(op), len(ops) - 1))
        o = ops[op]
        done = o['start'] if done is None else max(o['start'], min(int(done), o['start'] + o['strokes']))
        return op, done

    def restart_steps(self, op):
        '''The steps from `op` with what the holders have now.'''
        return fix_swaps([dict(s) for s in self.load_steps()], op, dict(self.meta.get('held') or {}))

    def set_holder(self, op, holder, call):
        '''Step `op` and the later passes of its pen take it from `holder`, drawn as sliced. Going:
        steps still to come, or the one it is waiting on. -> the steps changed.'''
        steps, live = self.load_steps(), self.live
        if live and (op < live.op or (op == live.op and not live.paused)):
            raise ValueError('that step is already drawn or drawing: pause first')
        pen = steps[op].get('base') or steps[op].get('tool')
        changed = [i for i in range(op, len(steps)) if steps[i].get('pause') is None
                   and (steps[i].get('base') or steps[i].get('tool')) == pen]
        for i in changed:
            at_holder(steps[i], holder, call)
            self.meta['ops'][i].update(holder=holder, swap=None)
            if live:
                if live.steps is not steps:
                    at_holder(live.steps[i], holder, call)
                live.swaps.pop(i, None)
        _write(self.steps_path, steps)
        self.save()
        return changed

    # handlers of the Live driving it
    def attach(self, live):
        self.live = live
        live.swapped = set(self.meta.get('swapped') or ())
        live.on_error, live.on_swap, live.on_wait = self.on_error, self.on_swap, self.on_wait

    def tick(self, live):
        m = self.meta
        m.update(op=live.op, done=live.done, touches=live.touches, updated=round(time.time()))
        self.link_tries = 0
        if time.monotonic() - self.saved_at > 1:
            self.save()

    def on_wait(self, live, why):
        self.tick(live)
        self.save()
        try:
            live.p.run('M300 S1400 P120')
        except Exception:
            pass

    def on_swap(self, live, step):
        m = self.meta
        m['swapped'] = sorted(live.swapped)
        m['held'][str(step['swap'])] = step.get('base') or step.get('tool')
        self.save()
        if self.swapped:
            self.swapped(step)

    swapped = None          # f(step): a pen went into a holder (the server's rack follows)

    def on_error(self, live, e):
        p = live.p
        klippy = p.klippy() if hasattr(p, 'klippy') else None
        err = classify(e, klippy)
        self.tick(live)
        if err['kind'] == 'link' and self.link_tries < 3:       # a blip: wait for it to come back, again
            self.link_tries += 1
            for _ in range(20):
                if live.stop:
                    raise Stopped('stopped')
                if not hasattr(p, 'klippy') or p.klippy() == 'ready':
                    return 'retry'
                time.sleep(1)
        if err['fatal']:
            return None
        self.meta['error'] = err
        self.save()
        try:
            act = live.hold(err['title'], err)
        finally:
            self.meta['error'] = None
            self.save()
        return 'skip' if act == 'skip' else 'retry'

    def finish(self, live, error=None):
        m = self.meta
        if live:
            m.update(op=live.op, done=live.done, touches=live.touches, swapped=sorted(live.swapped))
        if error is None:
            m['status'], m['error'] = 'done', None
        elif isinstance(error, Stopped):
            m['status'], m['error'] = 'stopped', None
        else:
            klippy = None
            try:
                klippy = live.p.klippy() if live and hasattr(live.p, 'klippy') else None
            except Exception:
                pass
            m['status'], m['error'] = 'failed', classify(error, klippy)
            m['error']['fatal'] = True
        m['updated'] = round(time.time())
        self.live = None
        self.save()

    def execute(self, printer, settings, strip=None, new=True, op=0, done=0, progress=None, pause_after=()):
        '''Blocks until it ends; every way of ending is saved. Raises nothing but says in the meta.'''
        live_box = {}

        def setup(live):
            live_box['live'] = live
            self.attach(live)

        def step(live):
            self.tick(live)
            if progress:
                progress(live)
        steps = self.restart_steps(op) if op or done or self.meta['restarts'] else self.load_steps()
        self.meta.update(status='running', op=op, done=done, error=None)
        self.save()
        try:
            live, _ = plot_job(printer, steps, settings, self.dir, new=new, progress=step, strip=strip,
                               pause_after=pause_after, skip=done, start=op, setup=setup)
            self.finish(live)
        except Exception as e:      # Stopped too: it is a way of ending like the others
            self.finish(live_box.get('live'), e)

    def summary(self):
        if not self.meta:
            return None
        m, live = self.meta, self.live
        out = {k: v for k, v in m.items() if k != 'held'}
        if live:
            out.update(op=live.op, done=live.done, touches=live.touches, waiting=live.paused,
                       error=live.problem or m.get('error'), swaps=list(live.swaps.values()), tool=live.tool,
                       phase=live.phase, dry_left=live.dry_left)
        return out
