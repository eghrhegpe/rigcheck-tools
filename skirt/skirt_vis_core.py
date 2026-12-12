# AI生成
"""skirt_vis_core.py — 「腿到底露没露」的几何核心（skirt_vis 与 render_poke 共用）

面-面交叠只回答「相交没相交」。这里再判一次「腿三角落在裙面的哪一侧」：
外侧 = 腿捅出裙面（渲染里看得见），内侧 = 腿贴着裙内衬（视觉无害）。

外向定向不用网格绕序（本件 Workbench 单面着色曾误判、法线不可信），
改用「同高度环心 → 三角质心」的水平方向：裙是绕身体的筒，外向必等于它。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def tris_of(names, keeps=None, zclip=None, dg=None):
    """顶世界坐标 + 三角面索引；zclip=(lo,hi) 按世界 z 粗裁。返回 (V, F, spans)。"""
    dg = dg or bpy.context.evaluated_depsgraph_get()
    Vs, Fs, spans, base = [], [], [], 0
    for k, nm in enumerate(names):
        ob = bpy.data.objects[nm]
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        keep = keeps[k] if keeps is not None else None
        if keep is None and zclip is not None:
            keep = np.array([zclip[0] <= (mw @ v.co).z <= zclip[1] for v in me.vertices])
        idx = np.arange(len(me.vertices)) if keep is None else np.where(keep)[0]
        remap = {int(v): j + base for j, v in enumerate(idx)}
        Vs.append(np.array([(mw @ me.vertices[i].co)[:] for i in idx], dtype=np.float64))
        for p in me.polygons:
            vs = [remap[int(i)] for i in p.vertices if int(i) in remap]
            for j in range(1, len(vs) - 1):
                Fs.append((vs[0], vs[j], vs[j + 1]))
        spans.append((nm, base, len(idx), [int(v) for v in idx]))
        base += len(idx)
        ev.to_mesh_clear()
    return np.vstack(Vs) if Vs else np.zeros((0, 3)), Fs, spans


def bvh_of(V, F):
    return BVHTree.FromPolygons([Vector(x) for x in V], F, all_triangles=True)


def tri_geom(V, F):
    Fi = np.asarray(F, dtype=np.int64)
    A, B, C = V[Fi[:, 0]], V[Fi[:, 1]], V[Fi[:, 2]]
    cen = (A + B + C) / 3.0
    cr = np.cross(B - A, C - A)
    ln = np.linalg.norm(cr, axis=1)
    area = 0.5 * ln * 1e6  # m²→mm²
    ln[ln < 1e-12] = 1.0
    return cen, cr / ln[:, None], area


def outward(V, cen, n, bins=0.02):
    z = V[:, 2]
    zb = np.floor(z / bins).astype(np.int64)
    uzb, inv = np.unique(zb, return_inverse=True)
    ring = np.zeros((len(uzb), 2))
    for k in range(len(uzb)):
        m = inv == k
        if m.any():
            ring[k] = V[m, :2].mean(axis=0)
    q = np.floor(cen[:, 2] / bins).astype(np.int64)
    pos = np.clip(np.searchsorted(uzb, q), 0, len(uzb) - 1)
    u = cen[:, :2] - ring[pos]
    lu = np.linalg.norm(u, axis=1)
    lu[lu < 1e-9] = 1.0
    u = u / lu[:, None]
    sgn = np.where(n[:, 0] * u[:, 0] + n[:, 1] * u[:, 1] >= 0.0, 1.0, -1.0)
    return n * sgn[:, None]


def poke(GV, GF, LV, LF, deep_mm=1.0):
    """返回 (每对的穿出深度 mm, 露在外侧的裙三角索引, 裙三角几何)。"""
    gc, gn_raw, ga = tri_geom(GV, GF)
    gn = outward(GV, gc, gn_raw)
    lc, _ln, _la = tri_geom(LV, LF)
    pairs = bvh_of(GV, GF).overlap(bvh_of(LV, LF))
    dep = np.array([float((lc[li] - gc[gi]) @ gn[gi]) * 1000.0 for gi, li in pairs]) if pairs else np.zeros(0)
    vis = np.unique([pairs[i][0] for i in np.where(dep > 0.0)[0]]) if len(dep) else np.zeros(0, dtype=int)
    return dep, vis, (gc, gn, ga)
