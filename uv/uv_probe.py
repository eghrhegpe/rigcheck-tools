# -*- coding: utf-8 -*-
"""uv_probe.py — 逐件 UV 体检：岛数 / 占图比 / texel 密度 / 跨件重叠

回答一个问题：拆件（含 --merge-zones）之后，UV 还是不是「人做的样子」。
三项判据（纯几何，不猜语义）：
  1. `uv_area`：该件 UV 包围盒占 0–1 的比例（面积比）。整模 atlas 拆出来的件
     各占一小块 ⇒ 单件重绘贴图会有大半个 2048² 浪费；
  2. `density`：√(uv面积 / 3D面积)，相对件间中位数。人做模型时同套贴图密度应接近；
  3. `overlap_pairs`：两件 UV 包围盒相交的对数（atlas 拼在一起时必然多，
     per-part 重展后应为 0）。
岛数按 UV 坐标（4 位小数）连通，接缝处 UV 重复点算连通，与「人眼看的岛」一致。

    /home/user/bpyenv/bin/python uv_probe.py --blend x.blend [--json r.json]
"""

import argparse
import json
import os
import sys
from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from core.topo import lazy_union_find  # noqa: E402  连通机制唯一实现（键语义仍在本文件）

UV_PROBE_REV = 1


def _loop_uv(me, layer=0):
    """每 loop 的 uv（N,2），按循环顺序。"""
    uv = me.uv_layers[layer].data
    a = np.empty(len(uv) * 2, dtype=np.float64)
    uv.foreach_get("uv", a)
    return a.reshape(-1, 2)


def _islands(me, uv, eps=1e-4):
    """按 UV 坐标连通（接缝两侧重复坐标算连通），返回岛数。

    键是 `(round(u/eps), round(v/eps))` —— **纯坐标键**，不带顶点、也不带 vt 身份：
    同坐标不同顶点**会**合并（接缝），同顶点不同 UV **会**分开。
    这与 `core.uv_island._raw_islands` 的角键 `(vi, round4 u, round4 v)` 不是同一种等价关系，
    两站只是共用 `core.topo.lazy_union_find` 的连通机制，键构造各自在自己的模块里（E2 成立、E3 不合并）。

    迁移记录（2026-12-15，B2-7 之后）：旧内联并查集换成 `lazy_union_find()`，接口只借
    `find/union/count` 三个函数，不传键语义。旧代码里 `union(key_of[k], key_of[k])` 是**自并空操作**，
    它的唯一作用是把每个 loop 的键先注册成节点；这里保留同一行为的显式 `find(k)`（少一个键就会少一个岛）。
    """
    find, union, count = lazy_union_find()
    for li in range(len(uv)):                 # 先注册每个 loop 的键（等价于旧实现在 enumerate 里建节点）
        find(uv_key(uv[li], eps))
    for p in me.polygons:                     # 面内星形并到首角，跨面传递
        ks = [uv_key(uv[li], eps) for li in p.loop_indices]
        if not ks:
            continue
        for k in ks[1:]:
            union(ks[0], k)
    return count()


def uv_key(uv_pair, eps=1e-4):
    """UV 坐标 → 量化网格键。**这个表达式是契约**：`round(u/eps)` 不是 `round(u, 4)`
    （0.00005 在前者是 `round(0.5)=0`、在后者是 0.0001），改写法会挪动岛边界。"""
    u, v = uv_pair
    return (round(float(u) / eps), round(float(v) / eps))


def _tri_areas_3d(me):
    a = np.zeros(len(me.polygons))
    for i, p in enumerate(me.polygons):
        vs = [me.vertices[v].co for v in p.vertices]
        s = 0.0
        for j in range(1, len(vs) - 1):
            s += (vs[j] - vs[0]).cross(vs[j + 1] - vs[0]).length / 2.0
        a[i] = s
    return a


def _tri_areas_uv(me, uv):
    a = np.zeros(len(me.polygons))
    for i, p in enumerate(me.polygons):
        li = list(p.loop_indices)
        s = 0.0
        for j in range(1, len(li) - 1):
            x0, y0 = uv[li[0]]
            x1, y1 = uv[li[j]]
            x2, y2 = uv[li[j + 1]]
            s += abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)) / 2.0
        a[i] = s
    return a


def raster_overlap(n=512):
    """UV 栅格化算真实重叠（包围盒会把 117 对「看着相交」误报成重叠）。

    逐三角扫线填充到 n×n；返回 (占用率, ≥2 件同格的格子数)。
    实测六件真实件：占用 68.7~79.9%、跨件重叠全 0 格——Tripo 的 atlas 是干净的；
    唯一重叠来源是一只 42 顶点 Icosphere（六件都有，占 28.6% 且压在各件上 24.3% 面积）。
    """
    per = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not len(ob.data.polygons) or not ob.data.uv_layers:
            continue
        me = ob.data
        if len(me.vertices) < 50:
            continue          # 垃圾体（六件实测都有一只 42 顶点 Icosphere）单独在 junk 里报，不算覆盖
        uv = _loop_uv(me)
        m = np.zeros((n, n), dtype=bool)
        for p in me.polygons:
            li = list(p.loop_indices)
            for j in range(1, len(li) - 1):
                tri = np.array([uv[li[0]], uv[li[j]], uv[li[j + 1]]])
                x, y = tri[:, 0] * (n - 1), tri[:, 1] * (n - 1)
                area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
                if abs(area) < 1e-9:
                    continue
                x0, x1 = max(0, int(np.floor(x.min()))), min(n - 1, int(np.ceil(x.max())))
                y0, y1 = max(0, int(np.floor(y.min()))), min(n - 1, int(np.ceil(y.max())))
                if x1 < x0 or y1 < y0:
                    continue
                gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
                w0 = ((x[1] - gx) * (y[2] - gy) - (x[2] - gx) * (y[1] - gy)) / area
                w1 = ((x[2] - gx) * (y[0] - gy) - (x[0] - gx) * (y[2] - gy)) / area
                w2 = 1.0 - w0 - w1
                hit = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
                m[gy[hit], gx[hit]] = True
        per.append((ob.name, m))
    if not per:
        return 0.0, 0
    occ = np.zeros((n, n), dtype=np.int16)
    for _, m in per:
        occ += m.astype(np.int16)
    return float((occ > 0).mean()), int((occ >= 2).sum())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    rows = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not len(ob.data.polygons):
            continue
        me = ob.data
        if not me.uv_layers:
            rows.append({"name": ob.name, "verts": len(me.vertices), "uv": None})
            continue
        uv = _loop_uv(me)
        a3 = _tri_areas_3d(me)
        a2 = _tri_areas_uv(me, uv)
        A3, A2 = float(a3.sum()), float(a2.sum())
        rows.append({"name": ob.name, "verts": len(me.vertices),
                     "faces": len(me.polygons),
                     "uv_islands": _islands(me, uv),
                     "uv_bbox": [round(float(uv[:, 0].min()), 4), round(float(uv[:, 1].min()), 4),
                                 round(float(uv[:, 0].max()), 4), round(float(uv[:, 1].max()), 4)],
                     "uv_area": A2,
                     "area3d": A3,
                     "density": (A2 / A3) ** 0.5 if A3 > 0 else None})
    dens = [r["density"] for r in rows if r.get("density")]
    med = float(np.median(dens)) if dens else None
    for r in rows:
        if r.get("density") and med:
            r["dens_vs_med"] = round(r["density"] / med, 2)
    cov, overlap = raster_overlap(512)
    doc = {"tool_rev": UV_PROBE_REV, "src": a.blend, "parts": len(rows),
           "density_median": round(med, 4) if med else None,
           "atlas_cover": round(cov, 4), "overlap_cells": overlap,
           "junk": [r["name"] for r in rows if r.get("verts", 0) < 50],
           "rows": rows}
    for r in rows:
        print("UV %-14s v=%6d f=%5d 岛=%3s bbox=%s 占图=%.4f 密度=%s×中位"
              % (r["name"], r["verts"], r.get("faces", 0), r.get("uv_islands"),
                 r.get("uv_bbox"), r.get("uv_area", 0.0),
                 r.get("dens_vs_med", "-")))
    print("UV 汇总 件=%d 中位密度=%s atlas 占用 %.1f%% 跨件重叠 %d 格%s"
          % (len(rows), doc["density_median"], 100 * cov, overlap,
             "" if not doc["junk"] else "｜疑似垃圾体 %s" % ", ".join(doc["junk"])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        print("UV json →", a.json)
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
