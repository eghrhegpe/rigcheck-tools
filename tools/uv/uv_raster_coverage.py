# -*- coding: utf-8 -*-
"""uv_raster_coverage.py — OBJ UV 1024 栅格覆盖 / 重叠 / max_stack 读数（纯 numpy）。

口径（从 v22_semantic_unwrap/raster_check.py 抽入共享，算法不变）：
  - 1024×1024 格心采样每个 UV 三角；covered_frac = 有任意三角覆盖的格 / 总格；
  - overlap_cells_over_covered = counts>1 的格 / covered 格；
  - max_stack = 最大覆盖计数（含同岛自重叠，与 uv_peek 的跨岛连通重叠互补）。
用法: python3 _rigcheck/tools/uv/uv_raster_coverage.py <a.obj> [b.obj ...]
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from fractions import Fraction  # noqa: E402
import json  # noqa: E402
import numpy as np  # noqa: E402

from core.uv_semantic_core import load_obj  # noqa: E402


def _fan_triangles(VT, F, FT):
    for f, ft in zip(F, FT):
        ft = [int(x) for x in ft]
        for k in range(1, len(f) - 1):
            yield VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]


def _triangle_masks(VT, F, FT, G):
    for triangle in _fan_triangles(VT, F, FT):
        uv = np.asarray(triangle)
        minx, maxx = uv[:, 0].min(), uv[:, 0].max()
        miny, maxy = uv[:, 1].min(), uv[:, 1].max()
        if maxx < 0 or minx > 1 or maxy < 0 or miny > 1:
            continue
        x0 = int(np.floor(max(0., minx) * G))
        x1 = min(G - 1, int(np.ceil(min(1., maxx) * G)))
        y0 = int(np.floor(max(0., miny) * G))
        y1 = min(G - 1, int(np.ceil(min(1., maxy) * G)))
        if x1 < x0 or y1 < y0:
            continue
        xs = (np.arange(x0, x1 + 1) + 0.5) / G
        ys = (np.arange(y0, y1 + 1) + 0.5) / G
        XX, YY = xs[None, :], ys[:, None]
        ax, ay = uv[0]
        bx, by = uv[1]
        cx, cy = uv[2]
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        l1 = ((by - cy) * (XX - cx) + (cx - bx) * (YY - cy)) / d
        l2 = ((cy - ay) * (XX - cx) + (ax - cx) * (YY - cy)) / d
        l3 = 1 - l1 - l2
        m = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
        yield (slice(y0, y1 + 1), slice(x0, x1 + 1)), m


def unique_coverage(VT, F, FT, G):
    """Unit-square coverage fraction, with each covered cell counted only once."""
    covered = np.zeros((G, G), dtype=bool)
    for region, mask in _triangle_masks(VT, F, FT, G):
        covered[region] |= mask
    return float(covered.mean())


# Endpoints are multiples of 2**-52, exactly representable as float in [0,1].
# Quantize each exact area outwards before summing to keep denominators bounded.
_AREA_UNIT = 1 << 52
MAX_BOUNDS_TRIANGLES = 65_536
_MAX_COMPONENT_PAIR_SCAN = 16


def _certified_grid(G):
    scale = 1 << 22
    return {"G": G, "scale": scale, "step": scale // G,
            "lines": np.arange(G, dtype=np.int64) * (scale // G)}


def _certified_triangle_mask(tri, grid, bounds):
    i0, i1, j0, j1 = bounds
    step, lines = grid["step"], grid["lines"]
    I, J = lines[i0:i1], lines[j0:j1]
    full = np.ones((j1 - j0, i1 - i0), dtype=bool)
    for (x, y), (u, v) in zip(tri, tri[1:] + tri[:1]):
        dx, dy = u - x, v - y
        # For the affine edge expression, these are the worst corners.
        rx = I + (step if dy > 0 else 0) - x
        ry = J + (step if dx < 0 else 0) - y
        wx = max(abs(i0 * step - x), abs(i1 * step - x))
        wy = max(abs(j0 * step - y), abs(j1 * step - y))
        # d=b-a and r=corner-a. Rounding errors are at most 1 and 1/2
        # per component: 2*|Δ det(d,r)| <= 2*(wx+wy)+|dx|+|dy|+2.
        # Under [-1,2] input bounds the scaled products fit int64.
        err2 = 2 * (wx + wy) + abs(dx) + abs(dy) + 2
        full &= 2 * ((dx * ry)[:, None] - (dy * rx)[None, :]) > err2
    return full


def _apply_certified_triangle(triangle, grid, covered):
    scale, G, step = grid["scale"], grid["G"], grid["step"]
    # Skipping coordinates outside the int64 proof range only weakens a
    # lower bound. Power-of-two scaling preserves binary64; rounding contributes at most 0.5.
    if not all(-1 <= x <= 2 for uv in triangle for x in uv):
        return
    tri = tuple(tuple(round(float(x) * scale) for x in uv) for uv in triangle)
    (x, y), (u, v), (w, z) = tri
    orient = (u - x) * (z - y) - (v - y) * (w - x)
    if not orient:
        return
    if orient < 0:
        tri = (tri[0], tri[2], tri[1])
    xs, ys = zip(*tri)
    i0, i1 = max(0, -(-min(xs) // step)), min(G, max(xs) // step)
    j0, j1 = max(0, -(-min(ys) // step)), min(G, max(ys) // step)
    if i0 >= i1 or j0 >= j1:
        return
    region = covered[j0:j1, i0:i1]
    if region.all():
        return
    region |= _certified_triangle_mask(tri, grid, (i0, i1, j0, j1))


def certified_cell_lower(VT, F, FT, G):
    """Lower bound from cells provably inside individual fan triangles."""
    if not 1 <= G <= 2048 or G & (G - 1):
        raise ValueError("certified cells require a power-of-two grid up to 2048")
    grid = _certified_grid(G)
    covered = np.zeros((G, G), dtype=bool)
    for triangle in _fan_triangles(VT, F, FT):
        _apply_certified_triangle(triangle, grid, covered)
    return int(covered.sum()) / (G * G)

def _canvas_polygon(triangle, scale):
    p = triangle
    for axis, edge, direction in ((0, 0, 1), (0, scale, -1), (1, 0, 1), (1, scale, -1)):
        if not p:
            break
        out = []
        prev = p[-1]
        d0 = direction * (prev[axis] - edge)
        for curr in p:
            d1 = direction * (curr[axis] - edge)
            if (d0 < 0) != (d1 < 0):
                t = Fraction(d0, d0 - d1)
                out.append(tuple(a + t * (b - a) for a, b in zip(prev, curr)))
            if d1 >= 0:
                out.append(curr)
            prev, d0 = curr, d1
        p = out
    return tuple(dict.fromkeys(p))


def _inside_disjoint(a, b):
    # Both polygons are convex and CCW; touching edges have zero union penalty.
    for p, q in ((a, b), (b, a)):
        for (x, y), (u, v) in zip(p, p[1:] + p[:1]):
            if all((u - x) * (w - y) - (v - y) * (z - x) <= 0 for z, w in q):
                return True
    return False


def _component_interval(component, axis, square):
    lower = max(lo for _, lo, _ in component)
    if 1 < len(component) <= _MAX_COMPONENT_PAIR_SCAN:
        # Greedily build a proven non-overlapping subset in small components.
        chosen = []
        lower = 0
        for poly, lo, _ in sorted(component, key=lambda item: -item[1]):
            if all(_inside_disjoint(poly, other) for other in chosen):
                chosen.append(poly)
                lower += lo
    coords = [p[1 - axis] for poly, _, _ in component for p in poly]
    extent = max(p[axis] for poly, _, _ in component for p in poly)
    start = min(p[axis] for poly, _, _ in component for p in poly)
    rect = (extent - start) * (max(coords) - min(coords))
    rect_up = -(-(rect.numerator * _AREA_UNIT) // (rect.denominator * square))
    return lower, min(rect_up, sum(hi for _, _, hi in component))


def _axis_interval(polygons, axis, square):
    # Projection components have disjoint interiors, so their intervals add.
    intervals = [(min(p[axis] for p in poly), max(p[axis] for p in poly), poly, lo, hi)
                 for poly, lo, hi in polygons]
    component, top, lower, upper = [], 0, 0, 0
    for start, end, poly, lo, hi in sorted(intervals, key=lambda x: x[0]):
        if component and start >= top:
            a, b = _component_interval(component, axis, square)
            lower, upper = lower + a, upper + b
            component = []
        top = max(top, end)
        component.append((poly, lo, hi))
    if component:
        a, b = _component_interval(component, axis, square)
        lower, upper = lower + a, upper + b
    return lower, upper


def _unique_fan_triangles(VT, F, FT):
    return dict.fromkeys(
        tuple(sorted(tuple(float(coord) for coord in uv) for uv in triangle))
        for triangle in _fan_triangles(VT, F, FT))


def _coverage_lattice(triangles):
    # Binary64 vertices share an exact power-of-two lattice. Do most arithmetic
    # with integers on that lattice; only new clipping intersections may be
    # non-dyadic. Limit collection to vertices in the already-budgeted triangles.
    ratios = {x: x.as_integer_ratio() for tri in triangles for uv in tri for x in uv}
    scale = max((d for _, d in ratios.values()), default=1)
    coords = {x: n * (scale // d) for x, (n, d) in ratios.items()}
    return scale, scale * scale, coords


def _polygon_record(identity, coords, scale, square):
    triangle = tuple((coords[x], coords[y]) for x, y in identity)
    if all(0 <= x <= scale and 0 <= y <= scale for x, y in triangle):
        poly = triangle
    else:
        poly = _canvas_polygon(triangle, scale)
    area2 = sum(x * v - y * u for (x, y), (u, v) in zip(poly, poly[1:] + poly[:1]))
    if not area2:
        return None
    footprint = tuple(sorted(poly))
    lo, rem = divmod(abs(area2.numerator) * (_AREA_UNIT // 2), area2.denominator * square)
    return footprint, (poly if area2 > 0 else poly[::-1], lo, lo + bool(rem))


def _bounds_from_polygons(polygons, square):
    x, y = (_axis_interval(polygons.values(), axis, square) for axis in (0, 1))
    lower, upper = max(x[0], y[0]), min(x[1], y[1], _AREA_UNIT)
    return lower / _AREA_UNIT, upper / _AREA_UNIT, None


def analytic_coverage_bounds(VT, F, FT, *, max_triangles=MAX_BOUNDS_TRIANGLES):
    """Conservative clipped fan-triangle union interval on finite validated UVs."""
    if sum(len(f) - 2 for f in F) > max_triangles:
        return 0., 1., "triangle_budget_exceeded"
    triangles = _unique_fan_triangles(VT, F, FT)
    scale, square, coords = _coverage_lattice(triangles)
    polygons = {}
    for identity in triangles:
        record = _polygon_record(identity, coords, scale, square)
        if record is None:
            continue
        footprint, entry = record
        if footprint in polygons:
            continue
        polygons[footprint] = entry
    return _bounds_from_polygons(polygons, square)

def raster_coverage(path, G=1024):
    _, VT, F, FT = load_obj(path)
    counts = np.zeros((G, G), np.uint16)
    for region, mask in _triangle_masks(VT, F, FT, G):
        counts[region][mask] += 1
    covered = counts > 0
    cov = covered.mean()
    ov = (counts > 1) & covered
    return dict(file=_os.path.basename(path), grid=G,
                covered_frac=round(float(cov), 4),
                overlap_cells_over_covered=round(float(ov.sum() / max(covered.sum(), 1)), 5),
                max_stack=int(counts.max()),
                mean_stack_on_covered=round(float(counts[covered].mean()), 4) if covered.any() else 0)


def main(argv=None):
    for p in (argv if argv is not None else _sys.argv[1:]):
        r = raster_coverage(p)
        print(json.dumps(r, ensure_ascii=False))
        with open(p + '_raster.json', 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(r, indent=1))


if __name__ == '__main__':
    main()
