# -*- coding: utf-8 -*-
"""uv_weld_rigid.py — 合法步长搜索、组件刚体预对齐、接缝目标修复与预对齐入口。"""
import collections
import math
import numpy as np
from core import uv_params as _uv_params
from dataclasses import dataclass
from tools.uv.uv_weld_topology import (
    _REQUIRED,
    _pairs_vt,
    _raise_missing_required,
    _seam_component_groups,
    _union_find,
    _vt_components,
    facade_attr,
)
from tools.uv.uv_weld_metrics import _legal_on_faces, seam_uv_gap


_SEARCH_LEGAL_ALPHA_DEFAULTS = {
    "apply_fn": _REQUIRED, "max_alpha_steps": _REQUIRED, "refine": True,
}


_SEARCH_LEGAL_ALPHA_LEGACY_KEYS = ("apply_fn", "max_alpha_steps", "refine")


normalize_search_legal_alpha_params = _uv_params.make_param_normalizer(
    _SEARCH_LEGAL_ALPHA_DEFAULTS, "_search_legal_alpha")


def _search_legal_alpha(V, uv, F, FT, all_faces, *legacy, **options):
    """在 [0,1] 上搜索最大的合法插值步长。

    refine=True 时先试满步，再在 [0,1] 二分上界，找到 0.5~1 之间更接近
    合法边界的步长；refine=False 保留旧的 1, 1/2, 1/4... 粗步长作为独立备选。
    所有试验仍走同一 _legal_on_faces 审计；找不到合法正步长返回 (0, None, None)。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_search_legal_alpha_params, _SEARCH_LEGAL_ALPHA_LEGACY_KEYS,
        legacy, options, "_search_legal_alpha")
    _raise_missing_required("_search_legal_alpha",
                            ("apply_fn", "max_alpha_steps"), cfg)
    apply_fn, max_alpha_steps = cfg["apply_fn"], cfg["max_alpha_steps"]
    refine = cfg["refine"]
    steps = max(1, int(max_alpha_steps))
    cand = apply_fn(1.0)
    ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, cand, F, FT, all_faces)
    if ok:
        return 1.0, cand, info
    if not refine:
        alpha = 0.5
        for _ in range(steps - 1):
            cand = apply_fn(alpha)
            ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, cand, F, FT, all_faces)
            if ok:
                return alpha, cand, info
            alpha *= 0.5
        return 0.0, None, None
    lo, hi = 0.0, 1.0
    best_a, best_uv, best_info = 0.0, None, None
    for _ in range(steps - 1):
        alpha = 0.5 * (lo + hi)
        if alpha <= 1e-12:
            break
        cand = apply_fn(alpha)
        ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, cand, F, FT, all_faces)
        if ok:
            lo = alpha
            best_a, best_uv, best_info = alpha, cand, info
        else:
            hi = alpha
        if hi - lo <= 1e-7:
            break
    return best_a, best_uv, best_info


_FIT_COMPONENT_PAIR_DEFAULTS = {
    "audit_cfg": _REQUIRED, "group_info": _REQUIRED,
    "full_step_only": False, "alpha_refine": True,
}


_FIT_COMPONENT_PAIR_LEGACY_KEYS = (
    "audit_cfg", "group_info", "full_step_only", "alpha_refine",
)


normalize_fit_component_pair_params = _uv_params.make_param_normalizer(
    _FIT_COMPONENT_PAIR_DEFAULTS, "_fit_component_pair")


def _fit_component_pair(geom, vts_a, vts_b, cross_pairs, all_pairs, *legacy, **options):
    cfg = _uv_params.bind_legacy_options(
        normalize_fit_component_pair_params, _FIT_COMPONENT_PAIR_LEGACY_KEYS,
        legacy, options, "_fit_component_pair")
    _raise_missing_required("_fit_component_pair",
                            ("audit_cfg", "group_info"), cfg)
    audit_cfg, group_info = cfg["audit_cfg"], cfg["group_info"]
    full_step_only, alpha_refine = cfg["full_step_only"], cfg["alpha_refine"]
    V, uv, F, FT = geom
    all_faces, max_alpha_steps = audit_cfg
    gap_before = round(seam_uv_gap(uv, all_pairs), 8)
    ginfo = dict(group_info)
    P = np.array([uv[a] for a, _b in cross_pairs], float)  # 目标（岛 A）
    Q = np.array([uv[b] for _a, b in cross_pairs], float)  # 待移（岛 B）
    pc, qc = P.mean(axis=0), Q.mean(axis=0)
    Pa, Qa = P - pc, Q - qc
    cross = float(np.sum(Qa[:, 0] * Pa[:, 1] - Qa[:, 1] * Pa[:, 0]))
    dot = float(np.sum(Qa[:, 0] * Pa[:, 0] + Qa[:, 1] * Pa[:, 1]))
    theta = math.atan2(cross, dot)
    ginfo["rotation_deg"] = round(math.degrees(theta), 6)
    ginfo["gap_before"] = round(gap_before, 8)
    if abs(theta) <= 1e-12 and float(np.linalg.norm(pc - qc)) <= 1e-12:
        ginfo["gap_after"] = ginfo["gap_before"]
        return uv.copy(), ginfo
    # 两个孤立岛只决定「相对刚体变换」；变换整体落在哪个位置上是自由的。
    # 依次尝试：只移 B 到 A（s=0）、只移 A 到 B（s=1）、两边各让一半（s=0.5）。
    # 布局很满时，某一侧目标位置可能压到第三个岛，换一种分配即可保持接缝贴合且不重叠。
    if abs(theta) > 1e-12:
        cth, sth = math.cos(theta), math.sin(theta)
        Rfull = np.array([[cth, -sth], [sth, cth]], float)
        try:
            center = np.linalg.solve(np.eye(2) - Rfull, pc - Rfull @ qc)
        except Exception:
            center = 0.5 * (pc + qc)
    else:
        center = None
    translation = pc - qc

    def _apply_split(split, alpha):
        cand = uv.copy()
        if center is None:
            cand[vts_b] += (1.0 - split) * alpha * translation
            cand[vts_a] -= split * alpha * translation
            return cand
        for vts, ang in (((vts_b, (1.0 - split) * alpha * theta)),
                         ((vts_a, -split * alpha * theta))):
            if abs(ang) <= 1e-15:
                continue
            ca, sa = math.cos(ang), math.sin(ang)
            Rm = np.array([[ca, -sa], [sa, ca]], float)
            cand[vts] = (uv[vts] - center) @ Rm.T + center
        return cand

    best_cand = None
    best_ginfo = None
    for split in (0.0, 1.0, 0.5):
        if full_step_only:
            a, cand, finfo = _search_legal_alpha(
                V, uv, F, FT, all_faces,
                lambda alpha, sp=split: _apply_split(sp, alpha), 1, refine=alpha_refine)
        else:
            a, cand, finfo = _search_legal_alpha(
                V, uv, F, FT, all_faces,
                lambda alpha, sp=split: _apply_split(sp, alpha), max_alpha_steps,
                refine=alpha_refine)
        if a > 0.0:
            gap_after = round(seam_uv_gap(cand, all_pairs), 8)
            if best_ginfo is None or a > best_ginfo["accepted_alpha"]:
                best_cand = cand
                best_ginfo = dict(ginfo)
                best_ginfo.update({"accepted_alpha": float(a),
                                   "placement_split": float(split),
                                   "audit": finfo, "gap_after": gap_after})
            if a >= 1.0:
                ginfo.update(best_ginfo)
                return cand, ginfo
    if best_cand is not None:
        ginfo.update(best_ginfo)
        return best_cand, ginfo
    ginfo["gap_after"] = ginfo["gap_before"]
    ginfo["audit"] = {"rejected": True}
    return None, ginfo


@dataclass(frozen=True)
class _ComponentMeshContext:
    V: object
    F: object
    FT: object
    comp: object
    groups: object
    pairs2: object


_ALIGN_COMPONENT_GROUP_DEFAULTS = {
    "all_faces": _REQUIRED, "max_alpha_steps": _REQUIRED, "alpha_refine": True,
}


_ALIGN_COMPONENT_GROUP_LEGACY_KEYS = ("all_faces", "max_alpha_steps", "alpha_refine")


normalize_align_component_group_params = _uv_params.make_param_normalizer(
    _ALIGN_COMPONENT_GROUP_DEFAULTS, "_align_component_group")


def _align_component_group(mesh_ctx, uv, group_comps, *legacy, **options):
    """对单个接缝组做刚体预对齐；两分量用 Procrustes 旋转+平移，多分量用平移最小二乘。"""
    cfg = _uv_params.bind_legacy_options(
        normalize_align_component_group_params, _ALIGN_COMPONENT_GROUP_LEGACY_KEYS,
        legacy, options, "_align_component_group")
    _raise_missing_required("_align_component_group",
                            ("all_faces", "max_alpha_steps"), cfg)
    V, F, FT = mesh_ctx.V, mesh_ctx.F, mesh_ctx.FT
    comp, groups, pairs2 = mesh_ctx.comp, mesh_ctx.groups, mesh_ctx.pairs2
    all_faces, max_alpha_steps = cfg["all_faces"], cfg["max_alpha_steps"]
    alpha_refine = cfg["alpha_refine"]
    gset = set(group_comps)
    grp_pairs = [(a, b) for a, b in pairs2
                 if comp[a] in gset and comp[b] in gset and comp[a] != comp[b]]
    ginfo = {"components": list(group_comps), "accepted_alpha": 0.0}
    if not grp_pairs:
        return None, ginfo
    if len(group_comps) == 2:
        c_a, c_b = group_comps
        # 锚定先出现的面，而非较小的 vt 编号；同一网格重编号不应互换落位优先级。
        first = next(comp[t] for face in FT for t in face if comp[t] in gset)
        if first == c_b:
            c_a, c_b = c_b, c_a
        # 切口对按 vt 编号排序，方向可能交错。统一为 A→B，不能丢掉反向对。
        cross_pairs = [(a, b) if comp[a] == c_a else (b, a) for a, b in grp_pairs]
        geom = (V, uv, F, FT)
        audit_cfg = (all_faces, max_alpha_steps)
        best, info = _fit_component_pair(
            geom, groups[c_a], groups[c_b], cross_pairs, grp_pairs,
            audit_cfg=audit_cfg, group_info=ginfo, alpha_refine=alpha_refine)
        # 三点近似刚体并不总有唯一可用落位。完整拟合撞到邻岛时，
        # 试有界的三个双点拟合；仍以全部接缝点的残差选取，不跳过整图审计。
        if len(cross_pairs) == 3 and info["accepted_alpha"] < 1.0:
            for drop in range(3):
                trial, trial_info = _fit_component_pair(
                    geom, groups[c_a], groups[c_b],
                    cross_pairs[:drop] + cross_pairs[drop + 1:], grp_pairs,
                    audit_cfg=audit_cfg, group_info=ginfo, full_step_only=True,
                    alpha_refine=alpha_refine)
                if (trial_info["accepted_alpha"] == 1.0
                        and trial_info["gap_after"] < info["gap_after"]):
                    best, info = trial, trial_info
        return best, info
    # 多分量连通组：平移最小二乘，保持局部形状不变
    idx = {c: i for i, c in enumerate(group_comps)}
    k = len(group_comps)
    A = np.zeros((k, k), float)
    rhs = np.zeros((k, 2), float)
    lam = 1e-6
    for a, b in grp_pairs:
        ca, cb = comp[a], comp[b]
        ia, ib = idx[ca], idx[cb]
        A[ia, ia] += 1.0
        A[ib, ib] += 1.0
        A[ia, ib] -= 1.0
        A[ib, ia] -= 1.0
        d = uv[a] - uv[b]
        rhs[ia] -= d
        rhs[ib] += d
    A += np.eye(k) * lam
    try:
        t = np.linalg.solve(A, rhs)
    except Exception:
        t = np.linalg.lstsq(A, rhs, rcond=None)[0]
    ginfo["translation_max"] = float(np.max(np.abs(t))) if k else 0.0
    ginfo["gap_before"] = round(seam_uv_gap(uv, grp_pairs), 8)
    comp_vts = [groups[c] for c in group_comps]

    def _apply_group_translation(alpha):
        cand = uv.copy()
        for ci, vts in enumerate(comp_vts):
            cand[vts] += alpha * t[ci]
        return cand

    a, cand, finfo = _search_legal_alpha(
        V, uv, F, FT, all_faces, _apply_group_translation, max_alpha_steps,
        refine=alpha_refine)
    if a > 0.0:
        ginfo["accepted_alpha"] = float(a)
        ginfo["audit"] = finfo
        ginfo["gap_after"] = round(seam_uv_gap(cand, grp_pairs), 8)
        return cand, ginfo
    ginfo["gap_after"] = ginfo["gap_before"]
    ginfo["audit"] = {"rejected": True}
    return None, ginfo


def _snap_merge_seam_mode(uv, FT, pairs2, mode="mean"):
    """按指定代表坐标合并切口两侧 vt：mean/median/first/last。

    mean 保持两侧对称；first/last 保留某一侧角点原坐标，适用于极小三角形上
    平均位置刚好压翻另一侧的情况（最终合法性/畸变口径仍严格审计，不降低门槛）。
    """
    n = max(len(uv), max((max(p) for p in pairs2), default=0) + 1)
    find, union = facade_attr("tools.uv.uv_incremental_weld", "_union_find", _union_find)(n)
    for a, b in pairs2:
        union(a, b)
    merged = np.asarray(uv, float).copy()
    groups = collections.defaultdict(list)
    for a, b in pairs2:
        groups[find(a)].extend([a, b])
    for root, vs in groups.items():
        uniq = sorted(set(vs))
        vals = merged[uniq]
        if mode == "mean":
            p = vals.mean(axis=0)
        elif mode == "median":
            p = np.median(vals, axis=0)
        elif mode == "first":
            p = vals[0]
        elif mode == "last":
            p = vals[-1]
        else:
            raise ValueError("unknown snap merge mode: %s" % (mode,))
        merged[uniq] = p
    new_FT = [[find(int(t)) for t in ft] for ft in FT]
    return merged, new_FT


def _snap_merge_seam(uv, FT, pairs2):
    """把切口两侧角点投影到同一平均 UV 坐标，并合并 VT 索引；用于刚体预对齐后的精确复核。"""
    return _snap_merge_seam_mode(uv, FT, pairs2, "mean")


def _repair_merged_seam_targets(cur_uv, rest_uv, pairs2, tris, overlap_fn=None,
                                 quality_fn=None):
    """逐接缝组选择目标坐标，消除精确合并后的小面积翻转。

    全局 mean/median/first/last 让所有接缝组共用同一种代表点规则；这里允许每个
    接缝组在其成员坐标/均值/中位数中独立选目标，用坐标下降最小化翻转三角形数
    与翻转幅度。结果仍由调用方走完整合法性+畸变审计，不改变验收门槛。
    """
    n = max(len(cur_uv), max((max(p) for p in pairs2), default=0) + 1)
    find, union = facade_attr("tools.uv.uv_incremental_weld", "_union_find", _union_find)(n)
    for a, b in pairs2:
        union(a, b)
    grouped = collections.defaultdict(list)
    for a, b in pairs2:
        grouped[find(a)].extend([a, b])
    groups = [sorted(set(vs)) for vs in grouped.values() if vs]
    if not groups:
        return cur_uv.copy(), {"groups": 0, "passes": 0}
    tri = np.asarray(tris, int)
    if tri.size:
        r0 = rest_uv[tri[:, 0]]
        r1 = rest_uv[tri[:, 1]]
        r2 = rest_uv[tri[:, 2]]
        rest_area = ((r1[:, 0] - r0[:, 0]) * (r2[:, 1] - r0[:, 1])
                     - (r1[:, 1] - r0[:, 1]) * (r2[:, 0] - r0[:, 0]))
    else:
        rest_area = np.zeros((0,), float)
    safe_rest = np.where(np.abs(rest_area) < 1e-16, 1.0, rest_area)

    def apply_targets(targets):
        uv = cur_uv.copy()
        for vs, p in zip(groups, targets):
            uv[vs] = p
        return uv

    def score_uv(uv, targets):
        if tri.size == 0:
            bad_count = 0
            bad_mag = 0.0
        else:
            p0 = uv[tri[:, 0]]
            p1 = uv[tri[:, 1]]
            p2 = uv[tri[:, 2]]
            area = ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
                    - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
            ratio = area / safe_rest
            invalid = (ratio <= 1e-7) & (np.abs(rest_area) >= 1e-16)
            bad_count = int(invalid.sum())
            bad_mag = float(np.sum(np.clip(1e-5 - np.abs(ratio), 0.0, None)))
        overlap_count = int(overlap_fn(uv)) if overlap_fn is not None else 0
        # 次目标：在缺陷数相同的候选里优先选畸变预算比最低者；最后才用离均值的位移兜底。
        quality = float(quality_fn(uv)) if quality_fn is not None else 0.0
        tie = 0.0
        for vs, p in zip(groups, targets):
            mean_p = cur_uv[vs].mean(axis=0)
            tie += float(np.sum((p - mean_p) ** 2))
        return bad_count + overlap_count, bad_count, overlap_count, quality, bad_mag, tie

    group_candidates = []
    group_means = []
    for vs in groups:
        vals = cur_uv[vs]
        mean_p = vals.mean(axis=0)
        cands = [mean_p, np.median(vals, axis=0), vals[0], vals[-1]]
        for v in vals:
            cands.append(np.asarray(v, float))
        # 去重（1e-9 内视为同一点）；再在均值与结构性候选之间插入内部点，
        # 让坐标下降可以选到“不压翻且畸变更小”的中间落位，而非只有端点/均值。
        uniq_cands = []
        for p in cands:
            if not any(float(np.linalg.norm(p - q)) < 1e-9 for q in uniq_cands):
                uniq_cands.append(np.asarray(p, float))
        base_cands = list(uniq_cands[:5])
        for q in base_cands[1:]:
            for t in (0.25, 0.5, 0.75):
                p = mean_p + t * (q - mean_p)
                if not any(float(np.linalg.norm(p - r)) < 1e-9 for r in uniq_cands):
                    uniq_cands.append(np.asarray(p, float))
        group_candidates.append(uniq_cands)
        group_means.append(mean_p)

    starts = [
        list(group_means),
        [cur_uv[vs][0].copy() for vs in groups],
        [cur_uv[vs][-1].copy() for vs in groups],
    ]
    best_uv = None
    best_score = None
    total_passes = 0
    for targets in starts:
        targets = [np.asarray(p, float).copy() for p in targets]
        uv = apply_targets(targets)
        cur_score = score_uv(uv, targets)
        for _pass in range(4):
            total_passes += 1
            changed = False
            for gi, vs in enumerate(groups):
                for cand in group_candidates[gi]:
                    if float(np.linalg.norm(cand - targets[gi])) < 1e-9:
                        continue
                    old_p = targets[gi]
                    targets[gi] = cand
                    trial = apply_targets(targets)
                    sc = score_uv(trial, targets)
                    if sc < cur_score:
                        uv, cur_score = trial, sc
                        changed = True
                    else:
                        targets[gi] = old_p
            if not changed:
                break
        if best_score is None or cur_score < best_score:
            best_score = cur_score
            best_uv = uv.copy()
    return best_uv, {"groups": len(groups), "passes": total_passes,
                     "bad_triangles": int(best_score[1]) if best_score else None,
                     "overlap_pairs": int(best_score[2]) if best_score else None}


_RIGID_PREALIGN_DEFAULTS = {
    "all_faces": _REQUIRED, "max_alpha_steps": 20, "alpha_refine": True,
}


_RIGID_PREALIGN_LEGACY_KEYS = ("all_faces", "max_alpha_steps", "alpha_refine")


normalize_rigid_prealign_params = _uv_params.make_param_normalizer(
    _RIGID_PREALIGN_DEFAULTS, "rigid_prealign_uv")


def rigid_prealign_uv(V, uv, F, FT, pairs, *legacy, **options):
    """按 UV 连通分量求最佳刚体预对齐，再进入合法/重叠审计。

    单接缝组：两分量用 2D Procrustes（只允许 det=+1 的旋转+平移，不缩放）；多分量用平移
    最小二乘。多接缝组（多个彼此不相连的切口/岛对）逐组独立做上述对齐，并逐组走全局合法性
    检查，避免把互不相关的旋转岛绑在同一个平移最小二乘里。任何 alpha 都非法则不采用。
    返回 (new_uv, info)。同一连通分量内的自切口不受影响（留给局部 ARAP）。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_rigid_prealign_params, _RIGID_PREALIGN_LEGACY_KEYS,
        legacy, options, "rigid_prealign_uv")
    _raise_missing_required("rigid_prealign_uv", ("all_faces",), cfg)
    all_faces, max_alpha_steps = cfg["all_faces"], cfg["max_alpha_steps"]
    alpha_refine = cfg["alpha_refine"]
    uv = np.asarray(uv, float)
    pairs2 = _pairs_vt(pairs)
    comp, groups = _vt_components(F, FT, len(uv))
    involved = sorted({comp[a] for a, b in pairs2 if comp[a] != comp[b]}
                      | {comp[b] for a, b in pairs2 if comp[a] != comp[b]})
    info = {"accepted_alpha": 0.0, "components": len(involved),
            "gap_before": round(seam_uv_gap(uv, pairs2), 8)}
    if not involved:
        info["gap_after"] = info["gap_before"]
        return uv.copy(), info
    seam_groups = _seam_component_groups(comp, pairs2)
    info["seam_groups"] = len(seam_groups)
    mesh_ctx = _ComponentMeshContext(V, F, FT, comp, groups, pairs2)
    if len(seam_groups) > 1:
        work = uv.copy()
        group_infos = []
        any_accepted = False
        for grp in seam_groups:
            cand, ginfo = _align_component_group(
                mesh_ctx, work, grp, all_faces, max_alpha_steps, alpha_refine=alpha_refine)
            group_infos.append(ginfo)
            if cand is not None:
                work = cand
                any_accepted = True
        info["groups"] = group_infos
        info["rotations_deg"] = [g.get("rotation_deg") for g in group_infos
                                 if g.get("rotation_deg") is not None]
        accepted = [g.get("accepted_alpha", 0.0) for g in group_infos
                    if g.get("accepted_alpha", 0.0) > 0.0]
        info["accepted_alpha"] = max(accepted) if any_accepted and accepted else (1.0 if any_accepted else 0.0)
        if any_accepted:
            info["audit"] = next((g.get("audit") for g in reversed(group_infos)
                                  if g.get("accepted_alpha", 0.0) > 0.0), None)
            info["gap_after"] = round(seam_uv_gap(work, pairs2), 8)
            return work, info
        info["gap_after"] = info["gap_before"]
        info["audit"] = {"rejected": True}
        return uv.copy(), info
    k = len(involved)
    # 常见情形：一条切口连接两个 UV 岛。布局重排可能不仅平移，还会旋转岛；
    # 用 2D Procrustes（只允许 det=+1 的旋转+平移，不缩放）先刚体对齐，仍走合法/重叠检查。
    if k == 2:
        best, ginfo = _align_component_group(
            mesh_ctx, uv, involved, all_faces, max_alpha_steps, alpha_refine=alpha_refine)
        for key in ("rotation_deg", "accepted_alpha", "audit", "gap_after", "placement_split"):
            if key in ginfo:
                info[key] = ginfo[key]
        if best is None:
            info.setdefault("gap_after", info["gap_before"])
            info.setdefault("audit", {"rejected": True})
            return uv.copy(), info
        return best, info
    idx = {c: i for i, c in enumerate(involved)}
    A = np.zeros((k, k), float)
    rhs = np.zeros((k, 2), float)
    lam = 1e-6
    for a, b in pairs2:
        ca, cb = comp[a], comp[b]
        if ca == cb:
            continue
        ia, ib = idx[ca], idx[cb]
        A[ia, ia] += 1.0
        A[ib, ib] += 1.0
        A[ia, ib] -= 1.0
        A[ib, ia] -= 1.0
        d = uv[a] - uv[b]
        rhs[ia] -= d
        rhs[ib] += d
    A += np.eye(k) * lam
    try:
        t = np.linalg.solve(A, rhs)
    except Exception:
        t = np.linalg.lstsq(A, rhs, rcond=None)[0]
    info["translation_max"] = float(np.max(np.abs(t))) if k else 0.0
    comp_vts = [groups[c] for c in involved]

    def _apply_translation(alpha):
        cand = uv.copy()
        for ci, vts in enumerate(comp_vts):
            cand[vts] += alpha * t[ci]
        return cand

    a, cand, finfo = _search_legal_alpha(
        V, uv, F, FT, all_faces, _apply_translation, max_alpha_steps,
        refine=alpha_refine)
    if a > 0.0:
        info["accepted_alpha"] = float(a)
        info["audit"] = finfo
        info["gap_after"] = round(seam_uv_gap(cand, pairs2), 8)
        return cand, info
    info["gap_after"] = info["gap_before"]
    info["audit"] = {"rejected": True}
    return uv.copy(), info
