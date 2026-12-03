"""component_audit.py — 把网格拆成连通块，看「错绑的顶点」到底是哪些片

    blender -b asset.blend -P component_audit.py -- [--tol 0.08] [--top 15]

为什么要这一步：misbind_audit 只告诉你「hand.R 有 18417 个顶点离骨轴 >80mm」，
但没说这些顶点是头发、是袖子、还是散在全身的碎片。改判权重前必须知道它们是否成片、
每片自己主要听哪根骨的——否则只能靠想象。

判据不变：顶点到其主导骨线段的距离 > tol 记为可疑。
输出按「可疑顶点数」排序的连通块，每块给出尺寸、可疑数、以及该块内部的主导骨直方图。
"""
import sys

import bpy
import numpy as np


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from riglib import mesh_children  # noqa: E402  （曾四处逐字重复，收敛 riglib）



def components(n, edges):
    """并查集，返回每个顶点的根标签（纯 numpy+list，不依赖 scipy）"""
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[rb] = ra
    roots = np.array([find(i) for i in range(n)], dtype=np.int64)
    return roots


def main():
    o = opts()
    tol = float(o.get("tol", 0.08))
    top = int(o.get("top", 15))

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)

        names = [g.name for g in ob.vertex_groups]
        dom = np.full(n, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            dom[v.index] = best

        # 每个顶点到其主导骨的距离
        dist = np.full(n, np.inf)
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0 or name not in segs:
                continue
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co[idx] - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            dist[idx] = np.linalg.norm(p - u[:, None] * d, axis=1)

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
