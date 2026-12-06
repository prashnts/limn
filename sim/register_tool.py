# limn sim: where a new tool body sits in the assembly, by registering it onto an old tool body there (the same
# base body, user 2026-12-06): its outer envelope (convex hull: bores and pockets don't pull) fitted by ICP from a
# start that turns the tool's +x (front) onto the assembly's +Y (into the rack). -> a 4x4 (tool frame -> STEP mm)
# .venv/bin/python register_tool.py <new body.stl> <old body.stl> [<old body.stl> ...]
import sys

import numpy as np
import trimesh


def register(new, old, samples=4000, seed=1):
    a, b = new.convex_hull, old.convex_hull
    rz = trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1])          # tool +x (front) -> STEP +Y
    a0 = a.copy(); a0.apply_transform(rz)
    t = trimesh.transformations.translation_matrix(b.bounds.mean(0) - a0.bounds.mean(0))
    start = t @ rz
    pts = a.sample(samples, seed=seed)
    m, _, cost = trimesh.registration.icp(pts, b, initial=start, threshold=1e-6, max_iterations=200, scale=False,
                                          reflection=False)
    moved = trimesh.transform_points(pts, m)
    d = np.abs(trimesh.proximity.signed_distance(b, moved))
    return m, float(np.mean(d)), float(np.percentile(d, 95)), float(np.max(d))


if __name__ == '__main__':
    new = trimesh.load(sys.argv[1], force='mesh')
    for path in sys.argv[2:]:
        m, mean, p95, mx = register(new, trimesh.load(path, force='mesh'))
        ang = np.degrees(trimesh.transformations.euler_from_matrix(m))
        print(f'{path}: envelope fit mean {mean:.3f} p95 {p95:.3f} max {mx:.3f} mm; turn {ang.round(3)} deg, '
              f'move {m[:3, 3].round(3)}')
        np.save(path.rsplit('/', 1)[-1].replace('.stl', '-from-th7.npy'), m)
