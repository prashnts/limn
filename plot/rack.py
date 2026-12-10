# Limn plot - the rack: what is in each holder, as the user says
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# A pen swapped by hand keeps the old pen's tag. What is said here wins over the tag
# until it is changed or cleared; the holder's switch says whether anything is there.
# Any tool of the library goes (a knife, a camera: not only pens). Ignored: whatever is
# there or its tag says, the plot leaves that holder alone (no colour goes to it, Use loaded
# skips it): a single pen plotted with old pens or a knife still in the other holders.
import json
import os
import time
from pathlib import Path


def pen_label(pen, key, color):
    '''The name of a library pen in a colour: "Micron 01 Red".'''
    pen = pen or {}
    names = {v.lower(): k for k, v in (pen.get('colors') or {}).items()}
    base = pen.get('short') or pen.get('name') or key or 'Pen'
    return ' '.join(x for x in (base, names.get((color or '').lower(), '').title()) if x)


class Rack:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.pens = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.pens = {}

    def _save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.pens, indent=1) + '\n')
        os.replace(tmp, self.path)

    def put(self, holder, pen, color, name=''):
        self.pens[str(holder)] = {'pen': pen, 'color': color.lower(), 'name': name[:20], 'at': round(time.time())}
        self._save()

    def ignore(self, holder):
        self.pens[str(holder)] = {'ignore': True, 'at': round(time.time())}
        self._save()

    def clear(self, holder):
        if self.pens.pop(str(holder), None):
            self._save()

    def apply(self, tags):
        '''The tags with what was said over them, in the tags' shape; no offsets: they were the old pen's.'''
        out = dict(tags or {})
        for h, spec in self.pens.items():
            out[h] = {**spec, 'declared': True, 'tag': (tags or {}).get(h)}
        return out
