# The exported meshes (fc_export.py -> build/geometry, the th7 holder -> build/th7), picked by their place in
# the STEP tree and put in the dock frame.
import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import trimesh

from .frames import CARRIED_PLATE, DOCKED_PLATE, DOCK_ITEM, placements

SIM = Path(__file__).resolve().parents[1]
GEOMETRY = SIM / 'build' / 'geometry'
TH7 = SIM / 'build' / 'th7'
TH7_POSE = SIM / 'build' / '0129-from-th7.npy'     # register_tool.py: th7 frame -> the carried tool's pose, STEP


@dataclass
class Part:
    id: str
    label: str
    path: str               # the STEP tree, '/'-joined
    file: Path
    transform: np.ndarray = None    # 4x4 applied to the file's vertices first (th7: its frame -> STEP)

    @cached_property
    def step_mesh(self):
        '''The mesh in STEP mm.'''
        m = trimesh.load(self.file, force='mesh')
        if self.transform is not None:
            m.apply_transform(self.transform)
        return m

    def mesh(self, placement):
        '''The mesh in the dock frame, metres.'''
        m = self.step_mesh.copy()
        m.vertices = placement.points(m.vertices)
        return m


class Parts:

    def __init__(self, geometry=GEOMETRY, th7=TH7):
        listing = json.loads((geometry / 'parts.json').read_text())['parts']
        self.all = [Part(p['id'], p['label'], '/'.join(p['path']), geometry / f"{p['id']}.stl")
                    for p in listing]
        pose = np.load(TH7_POSE)
        self.th7 = [Part(f'th7-{i:02d}', p['label'], f"th7/{p['label']}", th7 / p['file'], pose)
                    for i, p in enumerate(json.loads((th7 / 'parts.json').read_text()))]
        self.head_place, self.dock_place = placements(self.docked_shift())

    def find(self, label):
        return next(p for p in self.all if p.label == label)

    def under(self, *names, without=()):
        '''Parts whose STEP path holds every name and none of `without`.'''
        return [p for p in self.all
                if all(n in p.path for n in names) and not any(w in p.path for w in without)]

    def docked_shift(self):
        '''STEP mm from the carried tool's plate to the docked one, in the sim's holder (bounding boxes:
        centred across, the faces toward the head, the bottoms).'''
        a = self.find(CARRIED_PLATE).step_mesh.bounds
        b = self.find(DOCKED_PLATE).step_mesh.bounds
        return np.array([(b[0, 0] + b[1, 0]) / 2 - (a[0, 0] + a[1, 0]) / 2, b[0, 1] - a[0, 1], b[0, 2] - a[0, 2]])

    # -- the groups the model is built from ------------------------------------------------------------

    @property
    def head(self):
        '''The toolchanger head: base, coupling screws, pogo pins, the key and its rack, K's switch.'''
        return self.under('Limn-Toolchanger-Head', without=('ffc', 'FFC', 'Hirose'))

    @property
    def coupling_screws(self):
        return [p for p in self.head if 'SHSS' in p.label]

    @property
    def pogo_pins(self):
        return [p for p in self.head if p.label.startswith('Pogo Pin') and 'Base' not in p.label]

    @property
    def tool_plate(self):
        return self.find(CARRIED_PLATE)

    @property
    def tool_balls(self):
        '''The carried tool's three M3 button heads: the coupling's balls.'''
        return self.under('ActiveTool', 'BHCS')

    @property
    def th7_body(self):
        return next(p for p in self.th7 if p.label == 'limn holder body')

    @property
    def dock_item(self):
        return next(p for p in self.under(DOCK_ITEM) if p.label.startswith('SOLID'))

    @property
    def holder_switch(self):
        '''The holder's micro switch: its body ('key') and its plunger ('nub').'''
        parts = self.under(DOCK_ITEM, 'micro-limit-sw')
        return {('nub' if p.label.startswith('nub') else 'body' if p.label.startswith('key') else 'pin'): p
                for p in parts if not p.label.startswith('p0')}
