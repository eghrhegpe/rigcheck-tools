# AI生成
"""skirt_overlap.py — 裙-腿 BVH 交叠（面-面），供 ray_pen 与 anim_cycle 共用一套实现

为什么单独抽出来：径向射线口径与小裙摆不兼容（见 docs/1031 §六之六），
面-面交叠对数成了唯一可用的「真穿」量；两处脚本各写一套必然漂移。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _mesh_tris(ob, dg, keep=None):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    n = len(me.vertices)
    if keep is None:
        idx = np.arange(n)
    else:
        idx = np.where(keep)[0]
    remap = {int(v): k for k, v in enumerate(idx)}
    V = np.array([(mw @ me.vertices[i].co)[:] for i in idx], dtype=np.float64)
    F = []
    for p in me.polygons:
        vs = [remap[int(i)] for i in p.vertices if int(i) in remap]
        for k in range(1, len(vs) - 1):
            F.append((vs[0], vs[k], vs[k + 1]))
    ev.to_mesh_clear()
    return V, F


def bvh_of(objs, dg, keeps=None, base_z=None, z_range=None):
    """多件合并成一个 BVH。keeps[i] 可选布尔掩码；z_range=(lo,hi) 时按世界 z 粗裁。"""
    Vs, Fs, base = [], [], 0
    for i, ob in enumerate(objs):
        keep = keeps[i] if keeps is not None else None
        if keep is None and z_range is not None:
            mw = ob.matrix_world
            keep = np.array([z_range[0] <= (mw @ v.co).z <= z_range[1] for v in ob.data.vertices])
        V, F = _mesh_tris(ob, dg, keep)
        Vs.append(V)
        Fs += [(a + base, b + base, c + base) for a, b, c in F]
        base += len(V)
    V = np.vstack(Vs) if Vs else np.zeros((0, 3))
    return BVHTree.FromPolygons([Vector(x) for x in V], Fs, all_triangles=True), V, Fs


def overlap_pairs(bvh_a, bvh_b):
    """返回 (三角对数量, 涉及的 a 侧三角数)。"""
    pairs = bvh_a.overlap(bvh_b)
    return len(pairs), len({a for a, _b in pairs})
