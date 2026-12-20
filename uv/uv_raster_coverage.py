# -*- coding: utf-8 -*-
"""uv_raster_coverage.py — OBJ UV 1024 栅格覆盖 / 重叠 / max_stack 读数（纯 numpy）。

口径（从 v22_semantic_unwrap/raster_check.py 抽入共享，算法不变）：
  - 1024×1024 格心采样每个 UV 三角；covered_frac = 有任意三角覆盖的格 / 总格；
  - overlap_cells_over_covered = counts>1 的格 / covered 格；
  - max_stack = 最大覆盖计数（含同岛自重叠，与 uv_peek 的跨岛连通重叠互补）。
用法: python3 _rigcheck/uv/uv_raster_coverage.py <a.obj> [b.obj ...]
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import json  # noqa: E402
import numpy as np  # noqa: E402

from uv.uv_semantic_core import load_obj  # noqa: E402


def _triangle_masks(VT, F, FT, G):
    for f, ft in zip(F, FT):
        f = [int(x) for x in f]
        ft = [int(x) for x in ft]
        for k in range(1, len(f) - 1):
            uv = np.array([VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]])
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
