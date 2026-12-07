# The frames the sim works in.
#
# STEP frame (the Fusion export, mm): +Y goes into the rack (machine +X), -X is machine +Y, Z is Z.
# Dock frame (the sim, metres): x into the rack, y along the holders (machine +Y), z up. Its origin is the
# key's centre (the middle of the K dowel) when the head's plate mates a holder's docked plate.
#
# The head and a carried tool are placed in the dock frame as if mated (the head's own frame then equals
# the dock frame); the head's offset from there is its motion. A holder's calibration says where that mate is
# in machine coordinates, so the machine's X, Y, Z map onto the head's offset.
from dataclasses import dataclass

import numpy as np

MM = 1e-3

# STEP -> dock: rows are the dock axes written in STEP coordinates
STEP_TO_DOCK = np.array([[0.0, 1.0, 0.0],
                         [-1.0, 0.0, 0.0],
                         [0.0, 0.0, 1.0]])

# The key's centre on the head in the STEP (the K dowel's middle, PCA of its mesh, features.py checks it)
KEY_CENTRE_STEP = np.array([73.679, -47.575, 65.006])

# The holder the sim's dock is built from: holder 42's dock item with the old pen tool docked in it (the
# STEP's holder 41 is empty: its tool is the carried one). Every regular dock item is the same part.
DOCK_ITEM = 'Plot-Tool-Dock-Item002'
DOCKED_PLATE = 'Limn-Tool-Dock-Plate002'
CARRIED_PLATE = 'Limn-Tool-Dock-Plate003'


@dataclass(frozen=True)
class Placement:
    '''STEP mm -> dock metres: p_dock = R (p_step + shift - origin) * MM.'''
    shift: np.ndarray       # STEP mm, applied first (the head and its tool: to the docked pose)
    origin: np.ndarray      # STEP mm, the dock frame's origin

    def points(self, p_step):
        p = np.asarray(p_step, float) + self.shift - self.origin
        return (p @ STEP_TO_DOCK.T) * MM

    def vectors(self, v_step):
        return np.asarray(v_step, float) @ STEP_TO_DOCK.T


def placements(docked_shift):
    '''-> (head, dock): the head's bodies (and a carried tool) moved to the docked pose; the dock as it is.
    docked_shift: STEP mm from the carried plate to the docked one (features.docked_shift).'''
    origin = KEY_CENTRE_STEP + docked_shift
    return Placement(np.asarray(docked_shift, float), origin), Placement(np.zeros(3), origin)


@dataclass(frozen=True)
class Holder:
    '''A holder's calibration in machine mm (save_variables dock_holders): where the empty head's plate mates
    the docked one (lock_x, y, z), and the Z a carried tool goes back in at (zc).'''
    tool: int
    lock_x: float
    y: float
    z: float
    zc: float

    def head_offset(self, x, y, z):
        '''Machine X, Y, Z -> the head's offset from the mate in the dock frame, metres.'''
        return np.array([x - self.lock_x, y - self.y, z - self.z]) * MM

    def machine(self, offset):
        dx, dy, dz = np.asarray(offset) / MM
        return self.lock_x + dx, self.y + dy, self.z + dz


# 2026-12-07: 41's mate from the approach profiles (the plates' wall at X175.5 at Z7.4; the K pin centred in its
# slot between Z7.1 and Z7.7), 42 as saved (dock_holders, 12-06)
HOLDERS = {
    41: Holder(41, lock_x=175.5, y=16.0, z=7.4, zc=8.45),
    42: Holder(42, lock_x=174.0, y=56.5, z=8.05, zc=9.1),
}
