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

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from tools.uv import uv_transfer_surface as _ts
from core import uv_params as _uv_params
from core import uv_geom as _geom


# 单源：uv_geom（chart 连通 / 按位焊点 / 3D 面面积）
_chart_root = _geom.uv_chart_labels
_weld = _geom.weld_faces_by_position
_face_areas3 = _geom.face_areas3


def _transfer_to_low(high, low_V, low_F, bbox_diag, transfer):
    """复用预计算 transfer，或对低模表面补一次投影查询。"""
    if transfer is not None:
        return transfer
    high_V, high_F, high_UV = high
    # The OBJ adapter can represent a face-less mesh as a flat empty face table.
    transfer_faces = np.empty((0, 3), dtype=int) if len(low_F) == 0 else low_F
    return _ts.transfer_surface(high_V, high_F, high_UV,
                                low_V, transfer_faces, bbox_diag=bbox_diag)


def _face_deviations(low_UVc, high_at_low, uncovered, res, alpha_texel):
    """逐面求低模 UV 与高模插值 UV 的 texel 偏差及一致性掩码。"""
    n = len(uncovered)
    dev = np.full(n, np.nan)
    consistent = np.zeros(n, bool)
    for fi in range(n):
        if np.any(uncovered[fi]):
            continue
        d = np.abs(low_UVc[fi] - high_at_low[fi]) * res  # texel 偏差
        dev[fi] = float(d.max())
        consistent[fi] = bool(d.max() < alpha_texel)
    return dev, consistent


def _dev_summary(dev, valid):
    """返回偏差统计三元组；无有效面时全部为 None。"""
    if not valid.any():
        return None, None, None
    return (float(np.nanmean(dev[valid])),
            float(np.nanmedian(dev[valid])),
            float(np.nanpercentile(dev[valid], 95)))


_FACE_REUSE_DEFAULTS = {
    "alpha_texel": 1.0, "res": 512, "bbox_diag": None, "transfer": None,
}
_FACE_REUSE_LEGACY_KEYS = ("alpha_texel", "res", "bbox_diag", "transfer")
normalize_face_reuse_params = _uv_params.make_param_normalizer(
    _FACE_REUSE_DEFAULTS, "face_reuse")


def face_reuse(high_V, high_F, high_UV, low_V, low_F, low_UVc, *legacy, **options):
    """逐面 UV 复用率（角点 UV 口径）。

    high_V/high_F/high_UV : 可信高模（几何 + 逐角点 UV）
    low_V/low_F/low_UVc   : 低模顶点 / 三角面 / 逐角点 UV (nf,3,2)
    alpha_texel           : 一致性容差（texel，@res）
    transfer              : 可选预计算的 transfer_surface 结果（避免重复 BVH 查询）
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_face_reuse_params, _FACE_REUSE_LEGACY_KEYS,
        legacy, options, "face_reuse")
    alpha_texel, res = cfg["alpha_texel"], cfg["res"]
    bbox_diag, transfer = cfg["bbox_diag"], cfg["transfer"]
    transfer = _transfer_to_low((high_V, high_F, high_UV), low_V, low_F,
                                bbox_diag, transfer)
    dev, consistent = _face_deviations(low_UVc, transfer["high_uvc"],
                                       transfer["uncovered"], res, alpha_texel)
    area = _face_areas3(low_V, low_F)
    total = float(area.sum())
    area_w = float(area[consistent].sum() / total) if total > 1e-12 else 0.0
    dev_mean, dev_median, dev_p95 = _dev_summary(dev, ~np.isnan(dev))
    n = len(consistent)
    return dict(
        face_reuse_frac=float(consistent.sum() / max(n, 1)),
        area_weighted_reuse=area_w,
        consistent=consistent,
        uncovered=int(transfer["uncovered"].any(axis=1).sum()),
        cross_chart_faces=int(transfer["cross_chart_faces"].sum()),
        dev_texel_mean=dev_mean,
        dev_texel_median=dev_median,
        dev_texel_p95=dev_p95,
        faces=n,
    )


def _occupy_mask(F, UVc, res):
    """保守占用：三角 UV 包围盒内的栅格标记 occupied（texel 面积代理口径）。"""
    cnt = np.zeros((res, res), np.uint16)
    for fi in range(len(F)):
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


def texel_reuse(low_F, low_UVc, high_F, high_UV, res=512):
    """texel 级有效命中：低模占用 texel 落在高模 occupied 区且在画布内的比例。"""
    low_mask = _occupy_mask(low_F, low_UVc, res)
    high_mask = _occupy_mask(high_F, high_UV, res)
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


def _low_uv_at(p, f, context):
    """把表面点按重心插值回低模角点 UV；不在面内/非有限时返回 None。"""
    Vl_w, Fl_w, low_UVc, position_tol = context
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


def _classify_source_seams(mesh, h_seams, max_dist, uv_sep, position_tol):
    """逐条源缝在低模上取两侧内点 UV，返回 (preserved, destroyed, unmatched)。"""
    Vh_w, Fh_w, Vl_w, Fl_w, low_UVc = mesh
    if not len(Fl_w):
        return 0, 0, len(h_seams)
    import trimesh
    low_mesh = trimesh.Trimesh(vertices=Vl_w, faces=Fl_w, process=False)
    lq = trimesh.proximity.ProximityQuery(low_mesh)
    context = (Vl_w, Fl_w, low_UVc, position_tol)
    preserved = destroyed = unmatched = 0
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
        uL = _low_uv_at(anchor, int(face[0]), context)
        uR = _low_uv_at(anchor, int(face[1]), context)
        if uL is None or uR is None:
            unmatched += 1
            continue
        if float(np.linalg.norm(uL - uR)) > uv_sep:
            preserved += 1
        else:
            destroyed += 1
    return preserved, destroyed, unmatched


def _count_added_seams(Vh_w, Vl_w, h_seams, l_seams, max_dist):
    """新增缝：低模缝边中点到最近源缝中点的 3D 距离超过阈值。"""
    if not len(l_seams):
        return 0
    h_mids = np.array([(Vh_w[a] + Vh_w[b]) / 2.0 for a, b, _, _ in h_seams])
    if not len(h_mids):
        return len(l_seams)
    from scipy.spatial import cKDTree
    kd_h = cKDTree(h_mids)
    added = 0
    for a, b, _, _ in l_seams:
        # l_seams 的 a/b 是低模焊接顶点索引，必须取低模坐标（曾误用 Vh_w）
        mid = (Vl_w[a] + Vl_w[b]) / 2.0
        d, _ = kd_h.query(mid)
        if float(d) > max_dist:
            added += 1
    return added


_SEAM_BREAKAGE_DEFAULTS = {
    "bbox_diag": None, "uv_sep": 0.02, "threed": 0.01, "atlas_new": False,
}
_SEAM_BREAKAGE_LEGACY_KEYS = ("bbox_diag", "uv_sep", "threed", "atlas_new")
normalize_seam_breakage_params = _uv_params.make_param_normalizer(
    _SEAM_BREAKAGE_DEFAULTS, "seam_breakage")


def seam_breakage(high_V, high_F, high_UV, low_V, low_F, low_UVc,
                  *legacy, **options):
    """源缝保留 / 破坏 / 新增比例（两侧内点选面，在同一 3D 位置比较 UV）。

    threed × bbox_diag 限制源样点与低模表面的对应距离。任一侧不支持
    同一缝位置、或 UV 无法读取时计 unmatched，不当作断缝。

    low_UVc : (nf, 3, 2) 低模逐角点 UV。
    atlas_new : True 时与原高模 chart 无对应（如 R5 新图集），preserved/destroyed
                记 None（N/A），仅统计低模自身新增缝。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_seam_breakage_params, _SEAM_BREAKAGE_LEGACY_KEYS,
        legacy, options, "seam_breakage")
    bbox_diag = cfg["bbox_diag"]
    uv_sep, threed, atlas_new = cfg["uv_sep"], cfg["threed"], cfg["atlas_new"]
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

    preserved = destroyed = unmatched = 0
    if not atlas_new and h_seams:
        mesh = (Vh_w, Fh_w, Vl_w, Fl_w, low_UVc)
        preserved, destroyed, unmatched = _classify_source_seams(
            mesh, h_seams, max_dist, uv_sep, position_tol)
    added = _count_added_seams(Vh_w, Vl_w, h_seams, l_seams, max_dist)

    source_n = max(len(h_seams), 1)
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
