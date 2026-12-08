# The force between two cuboid magnets with parallel edges, both magnetised along their z (Akoun & Yonnet 1984,
# the surface-charge model, closed form). The dock's 10 x 5 x 1 magnets: magnetised through their 1 mm.
#   force(h1, h2, rel, J1, J2) -> N on magnet 2. h1, h2: half sizes (m), rel: magnet 2's centre - magnet 1's (m),
#   J: polarisation (T), + = along z. J1 J2 > 0: stacked like a column, the facing poles opposite: they attract.
# python -m dock.cuboid   checks it against a sum of point dipoles.
import numpy as np

MU0 = 4e-7 * np.pi
_S = np.array([1.0, -1.0])


def force(h1, h2, rel, J1, J2):
    a, b, c = h1
    A, B, C = h2
    al, be, ga = rel
    total = np.zeros(3)
    for i in (0, 1):
        for j in (0, 1):
            u = al + _S[j] * A - _S[i] * a
            for k in (0, 1):
                for l in (0, 1):
                    v = be + _S[l] * B - _S[k] * b
                    for p in (0, 1):
                        for q in (0, 1):
                            w = ga + _S[q] * C - _S[p] * c
                            r = np.sqrt(u * u + v * v + w * w)
                            sign = (-1) ** (i + j + k + l + p + q)
                            total += sign * _phi(u, v, w, r)
    return J1 * J2 / (4 * np.pi * MU0) * total


_I = np.array([(i, j, k, l, pp, q) for i in (0, 1) for j in (0, 1) for k in (0, 1) for l in (0, 1) for pp in (0, 1)
               for q in (0, 1)])
_SIGN = (-1.0) ** _I.sum(1)


def force_fast(h1, h2, rel, J1J2):
    '''force(), the 64 terms at once (numpy): -> N on magnet 2.'''
    a, b, c = h1
    A, B, C = h2
    s = _S[_I]
    u = rel[0] + s[:, 1] * A - s[:, 0] * a
    v = rel[1] + s[:, 3] * B - s[:, 2] * b
    w = rel[2] + s[:, 5] * C - s[:, 4] * c
    r = np.sqrt(u * u + v * v + w * w)
    lu = np.log(np.maximum(r - u, 1e-15))
    lv = np.log(np.maximum(r - v, 1e-15))
    rw = r * w
    at = np.where(np.abs(rw) > 1e-18, np.arctan(u * v / np.where(np.abs(rw) > 1e-18, rw, 1.0)), np.pi / 2 * np.sign(u * v))
    fx = 0.5 * (v * v - w * w) * lu + u * v * lv + v * w * at + 0.5 * r * u
    fy = 0.5 * (u * u - w * w) * lv + u * v * lu + u * w * at + 0.5 * r * v
    fz = -u * w * lu - v * w * lv + u * v * at - r * w
    return J1J2 / (4 * np.pi * MU0) * np.array([_SIGN @ fx, _SIGN @ fy, _SIGN @ fz])


def _log(x):
    return np.log(max(x, 1e-15))


def _atan(num, den):
    return np.arctan(num / den) if abs(den) > 1e-15 else (np.pi / 2 * np.sign(num) if num else 0.0)


def _phi(u, v, w, r):
    fx = 0.5 * (v * v - w * w) * _log(r - u) + u * v * _log(r - v) + v * w * _atan(u * v, r * w) + 0.5 * r * u
    fy = 0.5 * (u * u - w * w) * _log(r - v) + u * v * _log(r - u) + u * w * _atan(u * v, r * w) + 0.5 * r * v
    fz = -u * w * _log(r - u) - v * w * _log(r - v) + u * v * _atan(u * v, r * w) - r * w
    return np.array([fx, fy, fz])


def dipoles(h1, h2, rel, J1, J2, n=(10, 20, 4)):
    '''Brute force: each magnet as n cells of point dipoles (m = J V / mu0 along z), every pair summed.'''
    def cells(h, centre):
        g = [np.linspace(-hh + hh / nn, hh - hh / nn, nn) for hh, nn in zip(h, n)]
        X, Y, Z = np.meshgrid(*g, indexing='ij')
        return np.c_[X.ravel(), Y.ravel(), Z.ravel()] + centre, np.prod(2 * np.asarray(h)) / np.prod(n)
    p1, v1 = cells(h1, np.zeros(3))
    p2, v2 = cells(h2, np.asarray(rel))
    m1, m2 = J1 * v1 / MU0, J2 * v2 / MU0
    z = np.array([0, 0, 1.0])
    F = np.zeros(3)
    for q in p1:
        r = p2 - q
        d = np.linalg.norm(r, axis=1)[:, None]
        rz = r[:, 2:3]
        # force on dipole 2 (m2 z) from dipole 1 (m1 z) at r = p2 - p1
        F += (3 * MU0 * m1 * m2 / (4 * np.pi) * ((rz * z + rz * z + r) / d ** 5 - 5 * rz * rz * r / d ** 7)).sum(0)
    return F


if __name__ == '__main__':
    MM = 1e-3
    h = (2.5 * MM, 5.0 * MM, 0.5 * MM)          # 5 along x, 10 along y, 1 thick (z: magnetised)
    for rel in ((0, 0, 1.6 * MM), (2.0 * MM, 0, 1.6 * MM), (0, 3.0 * MM, 1.6 * MM), (4.0 * MM, 1.0 * MM, 1.9 * MM)):
        a = force(h, h, rel, 1.3, 1.3)
        assert np.allclose(a, force_fast(h, h, np.array(rel, float), 1.69), rtol=1e-6, atol=1e-9)
        b = dipoles(h, h, rel, 1.3, 1.3)
        print(np.round(np.array(rel) / MM, 2), 'closed', np.round(a, 3), 'dipoles', np.round(b, 3), 'N')
