# -*- coding: utf-8 -*-
"""uv_reuse_metrics.py — 原贴图复用率 / 接缝破坏率 / 重烘成本读数（C 组专用）。

口径定义（与 report 一致）：

原贴图复用率
  - 逐面：低模面 3 个角点 UV 与「种子高模三角插值 UV」偏差 < α texel
    （默认 α=1 texel @512）的面占比；同时报 UV 面积加权复用率。
  - texel 级：低模 UV 栅格化后，占用 texel 中落在高模可信 UV occupied 区、且
    UV 在 [0,1] 画布内的比例（有效命中）。

接缝保留 / 破坏 / 新增（两侧内点法，跨拓扑走 3D 表面对应）
  - 源缝 = 高模 chart 边界边（两侧面所属 chart 不同）。
  - 对每条源缝：在缝边中点向两侧面内各取一个贴近缝的内点；两点投到低模表面，
    按低模最近三角重心插值取低模 UV。
      * 两侧低模 UV 仍明显分离（距离 > `uv_sep`，默认 0.02 ≈ 10 texel @512）
        → 缝保留（preserved）；
      * 两侧低模 UV 已并成连续（距离 ≤ `uv_sep`）→ 缝被抹掉（destroyed）；
      * 内点投到低模未覆盖区 → unmatched，不计入 preserved/destroyed。
  - 新增缝：低模 chart 边界边，其 3D 中点到任一源缝 3D 中点距离 >
    `threed`×bbox 对角（默认 1%）→ 新增缝（added）。
  - R5 等新图集路线与原高模 chart 无对应关系，preserved/destroyed 标 N/A，
    仅统计低模自身新增缝。

重烘成本
  - 需重烘面积占比 ≈ 缺陷区域面积占比（缺陷探针输出）；
  - 单资产烘焙耗时由 texture-baker 实测（bake_wallclock）。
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
    high_at_low = transfer["high_uvc"]
    uncovered = transfer["uncovered"]
    n = len(low_F)
    dev = np.full(n, np.nan)
    consistent = np.zeros(n, bool)
    for fi, f in enumerate(low_F):
        if np.any(uncovered[fi]):
            continue
        d = np.abs(low_UVc[fi] - high_at_low[fi]) * res  # texel 偏差
        dev[fi] = float(d.max())
        consistent[fi] = bool(d.max() < alpha_texel)

    area = _face_areas3(low_V, low_F)
    total = float(area.sum())
    area_w = float(area[consistent].sum() / total) if total > 1e-12 else 0.0
    valid = ~np.isnan(dev)
    return dict(
        face_reuse_frac=float(consistent.sum() / max(n, 1)),
        area_weighted_reuse=area_w,
        consistent=consistent,
        uncovered=int(uncovered.any(axis=1).sum()),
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
            if not np.isfinite(uv).all() or np.any((uv < -1e-6) | (uv > 1 + 1e-6)):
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


def _face_edge_map(F, root):
    """返回 {edge_key: (fi, fj)} 仅保留两侧面且分属不同 chart 的缝边。"""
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
            seams.append((a, b, i, j))
    return seams


def seam_breakage(high_V, high_F, high_UV, low_V, low_F, low_UVc,
                  bbox_diag=None, uv_sep=0.02, threed=0.01, atlas_new=False):
    """源缝保留 / 破坏 / 新增比例（两侧内点选面，在同一 3D 位置比较 UV）。

    threed × bbox_diag 限制源样点与低模表面的对应距离。任一侧不支持
    同一缝位置、或 UV 无法读取时计 unmatched，不当作断缝。

    low_UVc : (nf, 3, 2) 低模逐角点 UV。
    atlas_new : True 时与原高模 chart 无对应（如 R5 新图集），preserved/destroyed
                记 None（N/A），仅统计低模自身新增缝。
    """
    import trimesh
    from scipy.spatial import cKDTree

    Vh_w, Fh_w = _weld(high_V, high_F)
    Vl_w, Fl_w = _weld(low_V, low_F)
    h_root = _chart_root(Fh_w, high_UV)
    l_root = _chart_root(Fl_w, low_UVc)

    h_seams = _face_edge_map(Fh_w, h_root)
    l_seams = _face_edge_map(Fl_w, l_root)

    if bbox_diag is None:
        bbox_diag = float(np.linalg.norm(np.ptp(Vh_w, axis=0))) if len(Vh_w) else 1.0

    max_dist = threed * bbox_diag
    position_tol = max(1e-12, 1e-8 * bbox_diag)

    def low_uv_at(p, f):
        if not 0 <= f < len(Fl_w) or not np.isfinite(low_UVc[f]).all():
            return None
        vertices = Vl_w[Fl_w[f]]
        bary = _ts._barycentric(p, *vertices)
        if (bary is None or not np.isfinite(bary).all() or np.any(bary < -1e-7)
                or np.any(bary > 1.0 + 1e-7)
                or np.linalg.norm(bary @ vertices - p) > position_tol):
            return None
        uv = bary @ low_UVc[f]
        return uv if np.isfinite(uv).all() else None

    preserved = destroyed = unmatched = 0
    if not atlas_new and h_seams:
        if not len(Fl_w):
            unmatched = len(h_seams)
        else:
            low_mesh = trimesh.Trimesh(vertices=Vl_w, faces=Fl_w, process=False)
            lq = trimesh.proximity.ProximityQuery(low_mesh)
            for (a, b, i, j) in h_seams:
                pe = (Vh_w[a] + Vh_w[b]) / 2.0
                ci = Vh_w[Fh_w[i]].mean(axis=0)
                cj = Vh_w[Fh_w[j]].mean(axis=0)
                pL = pe + 0.35 * (ci - pe)
                pR = pe + 0.35 * (cj - pe)
                # 内点只选左右低模面；两侧都在同一个低模投影点取 UV。
                closest, dist, face = lq.on_surface(np.array([pL, pR, pe]))
                if not np.isfinite(dist).all() or np.any(dist > max_dist):
                    unmatched += 1
                    continue
                anchor = closest[2]
                uL = low_uv_at(anchor, int(face[0]))
                uR = low_uv_at(anchor, int(face[1]))
                if uL is None or uR is None:
                    unmatched += 1
                    continue
                if float(np.linalg.norm(uL - uR)) > uv_sep:
                    preserved += 1
                else:
                    destroyed += 1

    source_n = max(len(h_seams), 1)
    # 新增缝：低模缝边中点到最近源缝中点的 3D 距离
    h_mids = np.array([(Vh_w[a] + Vh_w[b]) / 2.0 for a, b, _, _ in h_seams])
    added = 0
    if len(l_seams):
        if len(h_mids):
            kd_h = cKDTree(h_mids)
            for a, b, _, _ in l_seams:
                # l_seams 的 a/b 是低模焊接顶点索引，必须取低模坐标（曾误用 Vh_w）
                mid = (Vl_w[a] + Vl_w[b]) / 2.0
                d, _ = kd_h.query(mid)
                if float(d) > threed * bbox_diag:
                    added += 1
        else:
            added = len(l_seams)

    return dict(
        source_seams=len(h_seams),
        low_seams=len(l_seams),
        preserved=preserved if not atlas_new else None,
        destroyed=destroyed if not atlas_new else None,
        unmatched=unmatched,
        preserved_frac=(preserved / source_n) if not atlas_new else None,
        destroyed_frac=(destroyed / source_n) if not atlas_new else None,
        added_seams=added,
        added_frac=added / max(len(l_seams), 1),
        atlas_new=atlas_new,
        thresholds=dict(uv_sep=uv_sep, threed=threed, bbox_diag=bbox_diag),
    )
