# -*- coding: utf-8 -*-
"""uv_reuse_metrics.py — 原贴图复用率 / 接缝破坏率 / 重烘成本读数（C 组专用）。

口径定义（与 report 一致）：

原贴图复用率
  - 逐面：低模面 3 个角点 UV 与「高模最近表面点」上的可信 UV 偏差 < α texel
    （默认 α=1 texel @512）的面占比；同时报 UV 面积加权复用率。
  - texel 级：低模 UV 栅格化后，占用 texel 中落在高模可信 UV  occupied 区、且
    UV 在 [0,1] 画布内的比例（有效命中）。

接缝破坏率
  - 源缝 = 高模 chart 边界边（两侧 chart 不同）。
  - 每条源缝映射到低模最近边：仍为低模 chart 边界且端点 UV 位置偏差 < 阈值 = 保留；
    否则判破坏。另报新增缝比例（低模边界边未对应到任何源缝）。
  - 注意：跨拓扑对应走 3D 最近邻代理（中点→最近低模面→最近边），非同拓扑顶点直配。

重烘成本
  - 需重烘 texel 面积占比 ≈ 缺陷区域面积占比（缺陷探针输出）；
  - 单资产烘焙耗时由 texture-baker 实测或既有速度估算（报告注明）。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from uv import uv_transfer_surface as _ts


def _chart_root(F, UV, atol=1e-6):
    """共享边且两端 UV 连续 → 同 chart 的并查集分量（与 uv_peek 岛连通同口径）。"""
    n = len(F)
    pairs = []

    def corner_uv(fi, vert):
        for ki in range(3):
            if F[fi, ki] == vert:
                return UV[fi, ki]
        return None

    edge = {}
    for fi, f in enumerate(F):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            edge.setdefault((min(a, b), max(a, b)), []).append(fi)
    for (a, b), holders in edge.items():
        if len(holders) != 2:
            continue
        i, j = holders
        ui_a, ui_b = corner_uv(i, a), corner_uv(i, b)
        uj_a, uj_b = corner_uv(j, a), corner_uv(j, b)
        if (ui_a is not None and uj_a is not None and uj_b is not None
                and np.allclose(ui_a, uj_a, atol=atol)
                and np.allclose(ui_b, uj_b, atol=atol)):
            pairs.append((i, j))
    from core import topo as _topo
    labels, _ = _topo.face_components(n, pairs)
    return labels.astype(int)


def _weld(V, F, decimals=6):
    """按 3D 位置焊接重复顶点（tripo 导出常按面复制顶点），返回 (Vw, Fw)。"""
    keys = np.round(V, decimals)
    lookup = {}
    Vw, Fw = [], []
    for f in F:
        row = []
        for vi in f:
            k = tuple(keys[int(vi)])
            if k not in lookup:
                lookup[k] = len(Vw)
                Vw.append(V[int(vi)])
            row.append(lookup[k])
        Fw.append(row)
    return np.asarray(Vw, float), np.asarray(Fw, int)


def _face_areas3(V, F):
    a = np.zeros(len(F))
    for fi, f in enumerate(F):
        p = V[f]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        a[fi] = 0.5 * np.linalg.norm(n)
    return a


def face_reuse(high_V, high_F, high_UV, low_V, low_F, low_UVc, alpha_texel=1.0,
               res=512, bbox_diag=None, transfer=None):
    """逐面 UV 复用率（角点 UV 口径）。

    high_V/high_F/high_UV : 可信高模（几何 + 逐角点 UV）
    low_V/low_F/low_UVc   : 低模顶点 / 三角面 / 逐角点 UV (nf,3,2)
    alpha_texel           : 一致性容差（texel，@res）
    transfer              : 可选预计算的 transfer_surface 结果（避免重复 BVH 查询）
    """
    if transfer is None:
        transfer = _ts.transfer_surface(high_V, high_F, high_UV,
                                        low_V, low_F, bbox_diag=bbox_diag)
    high_at_low = transfer["low_uv"]
    uncovered = transfer["uncovered"]
    n = len(low_F)
    dev = np.full(n, np.nan)
    consistent = np.zeros(n, bool)
    for fi, f in enumerate(low_F):
        hv = high_at_low[f]
        lv = low_UVc[fi]
        if np.any(uncovered[f]):
            continue
        d = np.abs(lv - hv) * res  # texel 偏差
        dev[fi] = float(d.max())
        consistent[fi] = bool(d.max() < alpha_texel)

    area = _face_areas3(high_V if len(high_V) else np.zeros((1, 3)), low_F)
    total = float(area.sum())
    area_w = float(area[consistent].sum() / total) if total > 1e-12 else 0.0
    valid = ~np.isnan(dev)
    return dict(
        face_reuse_frac=float(consistent.sum() / max(n, 1)),
        area_weighted_reuse=area_w,
        consistent=consistent,
        uncovered=int(uncovered.sum()),
        cross_chart_faces=int(transfer["cross_chart_faces"].sum()),
        dev_texel_mean=float(np.nanmean(dev[valid])) if valid.any() else None,
        dev_texel_median=float(np.nanmedian(dev[valid])) if valid.any() else None,
        dev_texel_p95=float(np.nanpercentile(dev[valid], 95)) if valid.any() else None,
        faces=n,
    )


def texel_reuse(low_F, low_UVc, high_F, high_UV, res=512):
    """texel 级有效命中：低模占用 texel 落在高模 occupied 区且在画布内的比例。"""
    def occupy_corner(F, UVc):
        """保守占用：三角 UV 包围盒内的栅格标记 occupied（texel 面积代理口径）。"""
        cnt = np.zeros((res, res), np.uint16)
        for fi, f in enumerate(F):
            uv = UVc[fi]
            if np.any((uv < -1e-6) | (uv > 1 + 1e-6)):
                continue
            xs = np.clip(uv[:, 0], 0, 1) * res
            ys = np.clip(uv[:, 1], 0, 1) * res
            x0, x1 = int(np.floor(xs.min())), int(np.ceil(xs.max()))
            y0, y1 = int(np.floor(ys.min())), int(np.ceil(ys.max()))
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(res - 1, x1), min(res - 1, y1)
            if x1 < x0 or y1 < y0:
                continue
            cnt[y0:y1 + 1, x0:x1 + 1] += 1
        return cnt > 0

    low_mask = occupy_corner(low_F, low_UVc)
    high_mask = occupy_corner(high_F, high_UV)
    covered = low_mask.mean()
    hit = (low_mask & high_mask).sum() / max(low_mask.sum(), 1)
    return dict(covered_frac=float(covered),
                valid_hit_frac=float(hit),
                low_texels=int(low_mask.sum()))


def seam_breakage(high_V, high_F, high_UV, low_V, low_F, low_UV,
                  uv_thresh=1e-4):
    """源缝保留 / 破坏 / 新增比例（3D 最近邻代理匹配）。

    low_UV : (nf, 3, 2) 低模逐角点 UV。
    """
    import trimesh

    Vh_w, Fh_w = _weld(high_V, high_F)
    Vl_w, Fl_w = _weld(low_V, low_F)
    h_root = _chart_root(Fh_w, high_UV)
    l_root = _chart_root(Fl_w, low_UV)

    def seam_edges(F, root):
        edge = {}
        for fi, f in enumerate(F):
            for k in range(3):
                a, b = int(f[k]), int(f[(k + 1) % 3])
                edge.setdefault((min(a, b), max(a, b)), []).append(fi)
        seams = []
        for (a, b), holders in edge.items():
            if len(holders) != 2:
                continue
            i, j = holders
            if root[i] != root[j]:
                seams.append((a, b))
        return seams

    h_seams = seam_edges(Fh_w, h_root)
    l_seams = seam_edges(Fl_w, l_root)

    # 低模边索引
    l_edge = {}
    for ei, (a, b) in enumerate(l_seams):
        l_edge[(min(a, b), max(a, b))] = ei

    low_mesh = trimesh.Trimesh(vertices=Vl_w, faces=Fl_w, process=False)
    lq = trimesh.proximity.ProximityQuery(low_mesh)

    preserved = 0
    matched_low = set()
    for (a, b) in h_seams:
        p0, p1 = Vh_w[a], Vh_w[b]
        mid = (p0 + p1) / 2.0
        d, tri, _ = lq.on_surface(mid.reshape(1, 3))
        f = int(tri[0])
        best, best_d = None, np.inf
        for k in range(3):
            ea, eb = int(Fl_w[f, k]), int(Fl_w[f, (k + 1) % 3])
            key = (min(ea, eb), max(ea, eb))
            # 端点到高模缝端点距离
            dd = (np.linalg.norm(Vl_w[ea] - p0) + np.linalg.norm(Vl_w[eb] - p1))
            if dd < best_d:
                best, best_d = key, dd
        if best is not None:
            matched_low.add(best)
        # 保留：低模该边仍是跨 chart 边
        if best is not None and best in l_edge:
            preserved += 1

    source_n = max(len(h_seams), 1)
    added = max(0, len(l_seams) - len(matched_low))
    return dict(
        source_seams=len(h_seams),
        preserved=preserved,
        destroyed=len(h_seams) - preserved,
        preserved_frac=preserved / source_n,
        destroyed_frac=(len(h_seams) - preserved) / source_n,
        added_seams=added,
        added_frac=added / max(len(l_seams), 1),
        low_seams=len(l_seams),
    )
