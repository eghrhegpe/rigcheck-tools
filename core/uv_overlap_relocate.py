# -*- coding: utf-8 -*-
"""UV 跨 chart 重叠消解：占用栅格、空闲平移搜索、事务式平移与小 chart 缩放学。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import numpy as np
from core.uv_legalize_compat import facade as _facade

from core import uv_injectivity as inj
from core import uv_params as _uv_params
from core.uv_chart_partition import (
    _chart_uv_ids, _chart_uv_ownership, split_shared_uv_indices,
)
from core.uv_overlap_audit import _scan_cross_chart_overlaps


def _chart_tris(VT, F, FT, faces):
    out = []
    for fi in faces:
        fi = int(fi); f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        for k in range(1, len(f) - 1):
            pts = np.array([VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]], float)
            if abs((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                   - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0])) > 2e-12:
                out.append(pts)
    return out


def _pair_overlap(ta, tb, area_tol=1e-12, eps=1e-12):
    n = 0; s = 0.0
    for a in ta:
        amin, amax = a.min(0), a.max(0)
        for b in tb:
            if (b[:, 0].max() < amin[0] - eps or b[:, 0].min() > amax[0] + eps
                    or b[:, 1].max() < amin[1] - eps or b[:, 1].min() > amax[1] + eps):
                continue
            ok, ar = inj.tri_positive_overlap(a, b, area_tol=area_tol, eps=eps)
            if ok:
                n += 1; s += ar
    return n, s


def _scale_chart(VT, faces, F, FT, factor):
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return
    p = VT[tids]; cen = p.mean(0)
    VT[tids] = (p - cen) * factor + cen


def _chart_repair_target(a, b, groups, movable):
    return min((c for c in (a, b) if movable[c]), key=lambda c: (len(groups[c]), c), default=None)


def _chart_bbox_from_ids(VT, ids):
    p = VT[ids]
    return p.min(0), p.max(0)


def _chart_collides_all(VT, tgt, groups, bboxes, F, FT, area_tol=1e-12, eps=1e-12,
                        *, candidate_bbox=None):
    """精确检查 target chart 是否与任意其它 chart 有正面积 UV 相交（bbox 预筛）。"""
    tlo, thi = bboxes[tgt] if candidate_bbox is None else candidate_bbox
    ta = _chart_tris(VT, F, FT, groups[tgt])
    for oc, faces in enumerate(groups):
        if oc == tgt:
            continue
        olo, ohi = bboxes[oc]
        if (ohi[0] < tlo[0] - eps or olo[0] > thi[0] + eps
                or ohi[1] < tlo[1] - eps or olo[1] > thi[1] + eps):
            continue
        tb = _chart_tris(VT, F, FT, faces)
        n, _s = _pair_overlap(ta, tb, area_tol=area_tol, eps=eps)
        if n:
            return True
    return False


def _raster_occupancy(VT, F, FT, exclude_faces, grid_res):
    """栅格化除 exclude_faces 外所有三角面到 grid_res² 占位图（返回 0/1 uint8；失败返回 None）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    R = int(grid_res); P = R - 1
    img = Image.new('L', (R, R), 0); dr = ImageDraw.Draw(img)
    exclude = set(int(x) for x in exclude_faces)
    for fi in range(len(F)):
        if fi in exclude:
            continue
        pts = [(float(VT[int(t)][0]) * P, float(VT[int(t)][1]) * P) for t in FT[fi]]
        if len(pts) >= 3:
            dr.polygon(pts, fill=1)
    return np.asarray(img, dtype=np.uint8)


def _find_free_shifts(VT, F, FT, faces, occ, grid_res, pad_px=2, top_k=8):
    """在占位图 occ 的空闲区域为 chart 找保持原尺寸/朝向的平移（返回 [(delta_u, delta_v), ...] 按离原位近到远）。

    occ 应已排除该 chart 自身；先对 occupancy 做 pad_px 膨胀（给切缝留间距），再把 chart 自身形状
    栅格成模板做 FFT 互相关；相关为 0 的位置即模板不压占任何其它 chart 的像素。scipy/PIL 缺失或
    无空闲位置时返回 []，调用方回退到最小缩放。
    """
    try:
        from PIL import Image, ImageDraw
        from scipy.ndimage import binary_dilation
        from scipy.signal import fftconvolve
    except Exception:
        return []
    R = int(grid_res); P = R - 1
    dilated = binary_dilation(occ.astype(bool), structure=np.ones((2 * pad_px + 1, 2 * pad_px + 1), dtype=bool))
    if dilated.all():
        return []
    ids = _chart_uv_ids(FT, faces)
    if not ids:
        return []
    p = VT[ids]; mn = p.min(0); mx = p.max(0)
    bw = int(np.ceil((mx[0] - mn[0]) * P)) + 1
    bh = int(np.ceil((mx[1] - mn[1]) * P)) + 1
    margin = 4
    canvas_w = min(R, bw + 2 * margin); canvas_h = min(R, bh + 2 * margin)
    tm_img = Image.new('L', (canvas_w, canvas_h), 0); td = ImageDraw.Draw(tm_img)
    for fi in faces:
        pts = [(float((VT[int(t)][0] - mn[0]) * P) + margin,
                float((VT[int(t)][1] - mn[1]) * P) + margin) for t in FT[int(fi)]]
        if len(pts) >= 3:
            td.polygon(pts, fill=1)
    tm = np.asarray(tm_img, dtype=np.float32)
    ys, xs = np.nonzero(tm > 0)
    if len(ys) == 0:
        # 亚像素极小 UV 面在栅格上没落点：退化为 bbox 中心 1×1 模板
        tmc = np.ones((1, 1), dtype=np.float32)
        y0 = x0 = margin + max(0, min(canvas_h, canvas_w) // 2)
        # 用真实局部中心作为基准偏移
        cy = int(round(float(np.mean((VT[ids][:, 1] - mn[1]) * P)))) + margin
        cx = int(round(float(np.mean((VT[ids][:, 0] - mn[0]) * P)))) + margin
        y0, x0 = min(max(cy, 0), canvas_h - 1), min(max(cx, 0), canvas_w - 1)
    else:
        y0, x0 = int(ys.min()), int(xs.min())
        tmc = tm[y0:int(ys.max()) + 1, x0:int(xs.max()) + 1]
    th, tw = tmc.shape
    if th > R or tw > R:
        return []
    # 相关：valid 输出 (R-th+1, R-tw+1)，==0 即模板覆盖的像素均在空闲区
    conv = fftconvolve(dilated.astype(np.float32), tmc[::-1, ::-1], mode='valid')
    free = conv < 0.5
    if not free.any():
        return []
    fy, fx = np.nonzero(free)
    base_x = float(mn[0] * P + x0 - margin)
    base_y = float(mn[1] * P + y0 - margin)
    pref_x = base_x  # 原位模板左上角对应的列
    pref_y = base_y
    d2 = (fx - pref_x) ** 2 + (fy - pref_y) ** 2
    if len(d2) > top_k:
        order = np.argpartition(d2, top_k - 1)[:top_k]
        order = order[np.argsort(d2[order])]
    else:
        order = np.argsort(d2)
    out = []
    for k in order:
        col = float(fx[k]); row = float(fy[k])
        du = (col - base_x) / P
        dv = (row - base_y) / P
        if abs(du) < 1e-12 and abs(dv) < 1e-12:
            continue
        out.append((du, dv))
    return out


def _chart_bboxes(VT, ids_by_chart):
    return [_chart_bbox_from_ids(VT, ids) if ids else (np.zeros(2), np.zeros(2))
            for ids in ids_by_chart]


_CHART_TRANSLATION_DEFAULTS = {
    "grid_res": 2048, "pad_px": 2, "unit_tile": False, "max_shift": None,
}
normalize_chart_translation_params = _uv_params.make_param_normalizer(
    _CHART_TRANSLATION_DEFAULTS, "verified_chart_translation")


def _verified_chart_translation(VT, F, FT, groups, tgt, ids, bboxes, params=None, **overrides):
    cfg = normalize_chart_translation_params(params, **overrides)
    grid_res = cfg["grid_res"]; pad_px = cfg["pad_px"]
    unit_tile = cfg["unit_tile"]; max_shift = cfg["max_shift"]
    occ = _facade()._raster_occupancy(VT, F, FT, groups[tgt], grid_res)
    if occ is None:
        return None
    for du, dv in _facade()._find_free_shifts(VT, F, FT, groups[tgt], occ, grid_res, pad_px=pad_px):
        if max_shift is not None and np.hypot(du, dv) > max_shift:
            continue
        trial = VT.copy()
        trial[ids] += np.array([du, dv], float)
        box = _chart_bbox_from_ids(trial, ids)
        if unit_tile and (np.any(box[0] < -1e-12) or np.any(box[1] > 1 + 1e-12)):
            continue
        if not _chart_collides_all(trial, tgt, groups, bboxes, F, FT, candidate_bbox=box):
            return trial, box, [float(du), float(dv)]
    return None


def relocate_uv_chart_transaction(VT, F, FT, target_face, *, max_shift, grid_res=2048, pad_px=2):
    """尝试独立平移目标面的 chart；仅在消除该 chart 所有跨岛相交时返回新 (VT, FT)。

    返回 (VT, FT, receipt)。不修改 3D 拓扑；不保证整张图集合法。
    max_shift 为 UV 平面位移上限；只有显式传 None 才允许任意距离。
    无可用位置时返回原 UV 数组和原角点索引，不保留临时拆分。
    """
    if not 0 <= target_face < len(F) or grid_res < 2 or pad_px < 0:
        raise ValueError('invalid target face or relocation raster parameters')
    if max_shift is not None and (not np.isfinite(max_shift) or max_shift < 0):
        raise ValueError('max_shift must be finite and nonnegative or None')
    uv = np.asarray(VT, dtype=float)
    if uv.ndim != 2 or uv.shape[1] != 2 or not np.isfinite(uv).all():
        raise ValueError('relocation requires finite UV coordinates')
    if len(F) != len(FT) or any(len(f) != len(ft) for f, ft in zip(F, FT)):
        raise ValueError('relocation requires one UV index per face corner')
    groups = inj.chart_groups_from_corners(F, FT)
    tgt = next(i for i, faces in enumerate(groups) if target_face in faces)
    ids_by_chart = [_chart_uv_ids(FT, faces) for faces in groups]
    if any(ids and ids[-1] >= len(uv) for ids in ids_by_chart):
        raise ValueError('relocation requires valid UV indices')
    bboxes = _chart_bboxes(uv, ids_by_chart)
    receipt = dict(target_face=int(target_face), target_chart=tgt, added_uvs=0,
                   max_shift=None if max_shift is None else float(max_shift))
    if not _chart_collides_all(uv, tgt, groups, bboxes, F, FT):
        return VT, FT, dict(receipt, status='NO_OVERLAP')
    staged_uv, staged_ft = split_shared_uv_indices(uv, FT, [groups[tgt]])
    ids = _chart_uv_ids(staged_ft, groups[tgt])
    # Index isolation has not changed per-corner positions, so original bboxes remain valid.
    move = _verified_chart_translation(staged_uv, F, staged_ft, groups, tgt, ids, bboxes,
                                       grid_res=grid_res, pad_px=pad_px,
                                       unit_tile=True, max_shift=max_shift)
    if move is None:
        return VT, FT, dict(receipt, status='NO_VALID_PLACEMENT')
    moved, _, delta = move
    return moved, staged_ft, dict(receipt, status='RELOCATED', delta=delta, added_uvs=len(moved) - len(uv))


def relocate_cross_uv_overlaps(V, VT, F, FT, groups=None, grid_res=2048, pad_px=2,
                               search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3),
                               max_iters=30):
    """优先平移碰撞 chart 到空闲区域（保持尺寸/形状/畸变不变），放不下才最小缩放。

    只移动独占 UV 索引的 chart；未修复的碰撞由最终审计判断。
    返回 (VT2, fixes)；fixes 每条含 action='relocate'（带 delta）或 'shrink' / 'both'。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    ids_by_chart, movable = _chart_uv_ownership(FT, groups)
    bboxes = _chart_bboxes(VT2, ids_by_chart)

    def _collides_with_tmp(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    for it in range(max_iters):
        cross, saturated = _scan_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        pair_area = {}; colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); progressed = False
        for (a, b), ar_pair in pairs:
            if a in seen or b in seen:
                continue
            tgt = _chart_repair_target(a, b, groups, movable)
            if tgt is None:
                continue
            others = [oc for oc in colliders.get(tgt, {b}) if oc != tgt]
            move = _verified_chart_translation(VT2, F, FT, groups, tgt, ids_by_chart[tgt],
                                               bboxes, grid_res=grid_res, pad_px=pad_px)
            if move is not None:
                VT2, bboxes[tgt], delta = move
                fixes.append(dict(action='relocate', step=it, target=tgt, delta=delta,
                                  factor=1.0, pair=(a, b), area=float(ar_pair)))
                seen.add(tgt); progressed = True
                continue
            # 2) 无空闲位置：对全部碰撞对象做最小缩放搜索
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if saturated:
                    bbox = _chart_bbox_from_ids(VTt, ids_by_chart[tgt])
                    collides = _chart_collides_all(VTt, tgt, groups, bboxes, F, FT, candidate_bbox=bbox)
                else:
                    collides = _collides_with_tmp(VTt, tgt, others)
                if not collides:
                    VT2 = VTt
                    bboxes[tgt] = _chart_bbox_from_ids(VT2, ids_by_chart[tgt])
                    chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(action='shrink', step=it, target=tgt, factor=chosen, pair=(a, b), area=float(ar_pair)))
                seen.add(tgt); progressed = True
            elif not saturated and movable[a] and movable[b]:
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                bboxes[a] = _chart_bbox_from_ids(VT2, ids_by_chart[a])
                bboxes[b] = _chart_bbox_from_ids(VT2, ids_by_chart[b])
                fixes.append(dict(action='both', step=it, target='both', factor=0.95, pair=(a, b), area=float(ar_pair)))
                seen.add(a); seen.add(b); progressed = True
        if not progressed:
            break
    return VT2, fixes


def resolve_cross_uv_overlaps(V, VT, F, FT, groups=None, max_iters=30,
                              search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3)):
    """收缩可独立移动的较小 chart 消解跨 chart 微小重叠；返回 (VT2, fixes)。

    2026-12-18 优化：按 chart 对去重（原实现按三角对循环，同一对在单轮内会被反复 0.95 回退，
    导致少数 chart 被过度缩小、A p99 抬升）；每对只选较小 chart，对全部当前碰撞对象做
    可行缩放搜索（由大到小找最大可行因子），仍不可行才两者各缩 0.95 一次。最终仍以
    whole_atlas_audit 复核。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    ids_by_chart, movable = _chart_uv_ownership(FT, groups)

    def _collides_with(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    for it in range(max_iters):
        cross, saturated = _scan_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        if saturated:
            bboxes = _chart_bboxes(VT2, ids_by_chart)
        pair_area = {}
        colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); progressed = False
        for (a, b), _ar in pairs:
            if a in seen or b in seen:
                continue
            tgt = _chart_repair_target(a, b, groups, movable)
            if tgt is None:
                continue
            others = colliders.get(tgt, {b})
            others = [oc for oc in others if oc != tgt]
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if saturated:
                    bbox = _chart_bbox_from_ids(VTt, ids_by_chart[tgt])
                    collides = _chart_collides_all(VTt, tgt, groups, bboxes, F, FT, candidate_bbox=bbox)
                else:
                    collides = _collides_with(VTt, tgt, others)
                if not collides:
                    VT2 = VTt
                    if saturated:
                        bboxes[tgt] = bbox
                    chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(step=it, target=tgt, factor=chosen, pair=(a, b), area=float(_ar)))
                seen.add(tgt); progressed = True
            elif not saturated and movable[a] and movable[b]:
                # 单侧缩到 0.3 仍相交（多为近重合双层皮面）：双方各缩 0.95 一次，下一轮重算
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                fixes.append(dict(step=it, target='both', factor=0.95, pair=(a, b), area=float(_ar)))
                seen.add(a); seen.add(b); progressed = True
        if not progressed:
            break
    return VT2, fixes
