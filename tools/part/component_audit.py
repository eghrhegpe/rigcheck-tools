"""tools/part/component_audit.py — 把网格拆成连通块，看「错绑的顶点」到底是哪些片

    blender -b asset.blend -P tools/part/component_audit.py -- [--tol 0.08] [--top 15]

为什么要这一步：misbind_audit 只告诉你「hand.R 有 18417 个顶点离骨轴 >80mm」，
但没说这些顶点是头发、是袖子、还是散在全身的碎片。改判权重前必须知道它们是否成片、
每片自己主要听哪根骨的——否则只能靠想象。

判据不变：顶点到其主导骨线段的距离 > tol 记为可疑。
输出按「可疑顶点数」排序的连通块，每块给出尺寸、可疑数、以及该块内部的主导骨直方图。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import sys

import numpy as np


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from weight.weight_util import dominant, group_names  # noqa: E402

from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from tools.geometry.limb_geom import dominant_seg_dist  # noqa: E402
from riglib import mesh_children, pick_armature, rest_coords  # noqa: E402  （曾四处逐字重复，收敛 riglib）
from core.mesh_scan import mesh_dom_scan  # noqa: E402



def components(n, edges):
    """每个顶点的连通标签（int64，0..k-1，按壳体积降序编号）。

    委托 `core.topo.components`（唯一实现源）。调用方（main）只把标签喂
    `np.unique(return_inverse/return_counts)` 分组，不依赖标签值——旧实现给的是
    「顶点下标根」，编号本身不可比，属于 E2。
    """
    from core.topo import components as _components
    labels, _sizes = _components(int(n), edges)
    return labels


def main():
    import bpy  # Blender is required for the live scene, not the component calculation.
    o = opts()
    tol = float(o.get("tol", 0.08))
    top = int(o.get("top", 15))

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    for ob in mesh_children(arm):
        me, n, co, ed, names, dom = mesh_dom_scan(ob)

        # 每个顶点到其主导骨的距离
        dist = dominant_seg_dist(co, names, dom, segs)

        roots = components(n, ed)
        uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
        bad = dist > tol
        bad_per = np.bincount(inv, weights=bad.astype(np.float64), minlength=len(uniq))

        print(f"\nMESH {ob.name} verts={n} edges={len(ed)} comps={len(uniq)} "
              f"bad={int(bad.sum())} tol={tol:.3f}m")
        order = np.argsort(-bad_per)[:top]
        shown = 0
        for ci in order:
            if bad_per[ci] < 1:
                continue
            m = inv == ci
            idx = np.nonzero(m)[0]
            bi = idx[bad[idx]]
            # R38-F16：dom=-1 = 无权重顶点。np.bincount 把 -1 当索引用会 ValueError，
            # 整个体检中断；而无权重顶点正是本脚本该报的常态（结构闸门 UNWEIGHTED_VERTS）。
            ow = dom[idx] >= 0
            hist = np.bincount(dom[idx][ow], minlength=len(names))
            hb = np.bincount(dom[bi][dom[bi] >= 0], minlength=len(names))
            unw = int((~ow).sum())
            top_all = [(names[i], int(hist[i])) for i in np.argsort(-hist)[:3] if hist[i] > 0]
            top_bad = [(names[i], int(hb[i])) for i in np.argsort(-hb)[:3] if hb[i] > 0]
            lo, hi = co[idx].min(0) * 1000, co[idx].max(0) * 1000
            print(f"  #{ci:<6} n={int(cnt[ci]):>7} bad={int(bad_per[ci]):>6} "
                  f"({100.0 * bad_per[ci] / max(1, cnt[ci]):5.1f}%)")
            print(f"        块内骨   : {top_all}" + (f"（无权重顶点 {unw}）" if unw else ""))
            print(f"        坏点骨   : {top_bad}")
            print(f"        bbox mm  : x[{lo[0]:.0f},{hi[0]:.0f}] "
                  f"y[{lo[1]:.0f},{hi[1]:.0f}] z[{lo[2]:.0f},{hi[2]:.0f}]")
            shown += 1
        print(f"  前 {shown} 块覆盖坏点 {int(sum(bad_per[order[:shown]]))} / {int(bad.sum())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
