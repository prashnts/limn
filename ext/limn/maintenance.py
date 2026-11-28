# Limn - maintenance mode: a level the panels show as stripes, and that may lock motion
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Levels (2026-11-28, the user):
#   off      none
#   dev      firmware or software being developed or tested (teal stripes; the perpetual mode for now)
#   locked   work on the machine with it on: motion refused by software (XYZ, homing, probing, K,
#            FORCE_MOVE, STEPPER_BUZZ, the beam servo), so it can't happen by accident
#   offline  parts are off on purpose (LIT, the Melzi...), the Pi up: motion refused too (red stripes)
# A calibration running shows as dev (calibrating), whatever the level.
#
# The level lives in a file next to printer.cfg (FILE): read at the start, so a lock holds over restarts,
# and polled, so a write there while Klipper is down (Moonraker's file upload, Fluidd's editor) holds too.
# dipanel reads it off the disk, the key bridge through Moonraker's files when Klipper is down.
import json
import os
import time

LEVELS = ('off', 'dev', 'locked', 'offline')
LOCKING = ('locked', 'offline')
FILE = 'limn-maintenance.json'


class Maintenance:

    def __init__(self, path, default='dev'):
        if default not in LEVELS:
            raise ValueError(f"maintenance_default: one of {', '.join(LEVELS)}")
        self.path, self.default = path, default
        self.level, self.since, self.by, self.note = default, None, '', ''
        self._mtime = None

    @property
    def locked(self):
        return self.level in LOCKING

    def load(self):
        '''The file's level, if it changed since the last look -> True. None there: the default.'''
        try:
            mtime = os.stat(self.path).st_mtime_ns
        except OSError:
            mtime = None
        if mtime == self._mtime:
            return False
        self._mtime = mtime
        data = {}
        if mtime is not None:
            try:
                with open(self.path) as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        level = data.get('level') if data.get('level') in LEVELS else self.default
        was = self.level
        self.level, self.since = level, data.get('since')
        self.by, self.note = str(data.get('by') or ''), str(data.get('note') or '')
        return level != was

    def save(self, level, by='', note=''):
        if level not in LEVELS:
            raise ValueError(f"LEVEL: one of {', '.join(LEVELS)}")
        self.level, self.since, self.by, self.note = level, time.time(), by, note
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'level': level, 'since': round(self.since), 'by': by, 'note': note}, f)
            f.write('\n')
        os.replace(tmp, self.path)
        self._mtime = os.stat(self.path).st_mtime_ns

    def refusal(self):
        '''Why motion is refused now, '' when it isn't.'''
        if not self.locked:
            return ''
        what = 'parts offline' if self.level == 'offline' else 'motion locked'
        return f"Maintenance: {what} ({self.level}): MAINTENANCE LEVEL=dev allows motion"

    def status(self, calibrating=False):
        return {'level': self.level, 'locked': self.locked, 'since': self.since, 'by': self.by,
                'note': self.note, 'calibrating': bool(calibrating)}
