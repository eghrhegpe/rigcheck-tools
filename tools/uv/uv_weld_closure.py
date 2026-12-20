# -*- coding: utf-8 -*-
"""uv_weld_closure.py — 闭缝候选审计、共享拓扑与封闭求解/松弛策略。"""
import collections
import math
import numpy as np
from core import uv_injectivity as _inj
from dataclasses import dataclass
from dataclasses import fields as _dataclass_fields
from dataclasses import replace
from tools.uv.uv_weld_topology import _pairs_vt, _union_find, facade_attr
from tools.uv.uv_weld_metrics import (
    _distortion,
    _distortion_limits,
    _distortion_within_limit,
    _faces_for_vts,
    _legal_on_faces,
    _rounded_distortion,
)
from tools.uv.uv_weld_rigid import _repair_merged_seam_targets, _snap_merge_seam_mode


_CLOSURE_MODES = ("mean", "median", "first", "last")


_RELAX_ALPHAS = (1.0, 0.75, 0.5, 0.25)


_ClosureContext = collections.namedtuple(
    "_ClosureContext", "V F FT orig tris all_faces pairs")


@dataclass(frozen=True)
class SeamWeldOptions:
    rings: object = 4
    max_rings: object = None
    increments: tuple = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8, 25.6)
    preserve: float = 0.15
    arap_weight: float = 1.0
    iterations: int = 6
    overlap_area_tol: float = 1e-12
    distortion_tol: float = 0.02
    max_alpha_steps: int = 8
    prealign_refine: bool = True


_WeldOptions = SeamWeldOptions


def normalize_seam_weld_options(options=None, **overrides):
    """合并 dataclass / dict / 关键字覆盖并校验范围；未知键显式报错。"""
    valid = {f.name for f in _dataclass_fields(SeamWeldOptions)}
    if options is None:
        merged = {}
    elif isinstance(options, SeamWeldOptions):
        merged = {f.name: getattr(options, f.name) for f in _dataclass_fields(options)}
    elif isinstance(options, dict):
        merged = dict(options)
    else:
        raise TypeError('options must be SeamWeldOptions, dict, or None')
    unknown = (set(merged) | set(overrides)) - valid
    if unknown:
        raise ValueError('unknown seam weld option(s): %s' % ', '.join(sorted(unknown)))
    merged.update(overrides)
    opts = SeamWeldOptions(**merged)
    increments = () if opts.increments is None else tuple(float(x) for x in opts.increments)
    if any((not math.isfinite(x)) or x < 0 for x in increments):
        raise ValueError('increments must be finite non-negative numbers')
    if float(opts.preserve) < 0 or float(opts.arap_weight) < 0 or int(opts.iterations) < 0:
        raise ValueError('preserve, arap_weight and iterations must be non-negative')
    if float(opts.overlap_area_tol) < 0 or float(opts.distortion_tol) < 0:
        raise ValueError('overlap_area_tol and distortion_tol must be non-negative')
    if int(opts.max_alpha_steps) < 1:
        raise ValueError('max_alpha_steps must be at least 1')
    if opts.rings is not None and int(opts.rings) < 0:
        raise ValueError('rings must be non-negative or None')
    if opts.max_rings is not None and int(opts.max_rings) < 1:
        raise ValueError('max_rings must be positive or None')
    return replace(opts, increments=increments)


def _audit_closure_candidate(ctx, uv, ft, ref_dist, distortion_tol):
    """对精确闭合候选统一走合法性审计 + 畸变预算比；三处候选搜索共用。"""
    ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(ctx.V, uv, ctx.F, ft, ctx.all_faces)
    dist = _distortion(uv, ctx.orig, ctx.tris)
    return ok, info, dist, _distortion_within_limit(dist, ref_dist, distortion_tol)


def _make_closure_result(mode, fields, relax_alpha=None):
    uv, ft, info, dist = fields
    res = {"mode": mode, "uv": uv, "ft": ft, "info": info, "dist": dist}
    if relax_alpha is not None:
        res["relaxed"] = True
        res["relax_alpha"] = relax_alpha
    return res


def _try_repair_exact_merge(ctx, base_uv, rest_uv, ref_dist, distortion_tol):
    """对已通过合法性审计的 base_uv 尝试逐接缝组目标修复并精确合并。

    与主流程解耦：只要存在合法的 base_uv（刚体预对齐结果或局部 ARAP 的当前最好解），
    就可以独立尝试精确闭合；成功与否只由完整合法性、重叠和畸变预算决定。
    返回 (result_or_None, options)。result 含 mode/uv/ft/info/dist。
    """
    V, F, FT, tris, pairs = ctx.V, ctx.F, ctx.FT, ctx.tris, ctx.pairs
    _, repaired_FT = _snap_merge_seam_mode(base_uv, FT, pairs, "mean")
    seam_vts = sorted({int(t) for pr in pairs for t in pr})
    near_vts = set(seam_vts)
    for fi in _faces_for_vts(F, FT, seam_vts):
        near_vts.update(int(t) for t in FT[fi])
    local_faces = _faces_for_vts(F, FT, near_vts)

    def _overlap_count(uv_try):
        audit = _inj.audit_faces(
            V, uv_try, F, repaired_FT, faces=local_faces,
            include_pairs=False, compute_overlaps=True)
        return int(audit.get("overlap_pairs", 0))

    options = []
    trials = [("per_group_repair", None),
              ("per_group_repair_overlap", _overlap_count)]
    p99_lim, max_lim, area_lim = _distortion_limits(ref_dist, distortion_tol)

    # 与 _distortion 同口径的向量化预算比，供候选坐标下降排序使用；
    # 最终是否通过仍只由完整 _distortion + 严格预算判定，不能用近似分替代审计。
    tri_arr = np.asarray(tris, int)
    if tri_arr.size:
        r0 = rest_uv[tri_arr[:, 0]]
        r1 = rest_uv[tri_arr[:, 1]]
        r2 = rest_uv[tri_arr[:, 2]]
        rest_area = np.abs((r1[:, 0] - r0[:, 0]) * (r2[:, 1] - r0[:, 1])
                           - (r1[:, 1] - r0[:, 1]) * (r2[:, 0] - r0[:, 0]))
        edge_a = np.concatenate([tri_arr[:, 0], tri_arr[:, 1], tri_arr[:, 2]])
        edge_b = np.concatenate([tri_arr[:, 1], tri_arr[:, 2], tri_arr[:, 0]])
        rest_len = np.linalg.norm(rest_uv[edge_a] - rest_uv[edge_b], axis=1)
        valid_edge = rest_len >= 1e-12
        edge_a = edge_a[valid_edge]
        edge_b = edge_b[valid_edge]
        rest_len = rest_len[valid_edge]
        valid_area = rest_area > 1e-16
    else:
        rest_area = np.zeros((0,), float)
        edge_a = edge_b = np.zeros((0,), int)
        rest_len = np.zeros((0,), float)
        valid_area = np.zeros((0,), bool)

    def _quality(uv_try):
        if len(rest_len) == 0 and not valid_area.any():
            return 0.0
        q = 0.0
        if len(rest_len):
            v = np.linalg.norm(uv_try[edge_a] - uv_try[edge_b], axis=1) / rest_len
            q = max(q, float(np.quantile(v, 0.99)) / p99_lim, float(v.max()) / max_lim)
        if valid_area.any():
            p0 = uv_try[tri_arr[:, 0]]
            p1 = uv_try[tri_arr[:, 1]]
            p2 = uv_try[tri_arr[:, 2]]
            ar = np.abs((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
                        - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
            ar = ar[valid_area] / rest_area[valid_area]
            q = max(q, float(np.quantile(ar, 0.99)) / area_lim)
        return max(q, 0.0)

    for repair_mode, overlap_cb in trials:
        cand_uv, repair_info = _repair_merged_seam_targets(
            base_uv, rest_uv, pairs, tris, overlap_fn=overlap_cb,
            quality_fn=_quality)
        ok_cand, info_cand, dist_cand, dist_ok_cand = _audit_closure_candidate(
            ctx, cand_uv, repaired_FT, ref_dist, distortion_tol)
        options.append({"mode": repair_mode, "legal": bool(ok_cand),
                        "distortion_ok": bool(dist_ok_cand),
                        "bad_triangles": repair_info.get("bad_triangles"),
                        "overlap_pairs": repair_info.get("overlap_pairs")})
        if ok_cand and dist_ok_cand:
            return _make_closure_result(
                repair_mode, (cand_uv, repaired_FT, info_cand, dist_cand)), options
        if ok_cand:
            relax = _try_relax_closed_candidate(
                ctx, cand_uv, ref_dist, distortion_tol)
            if relax is not None:
                options[-1]["relaxed"] = True
                options[-1]["relax_alpha"] = relax["relax_alpha"]
                return _make_closure_result(
                    repair_mode,
                    (relax["uv"], relax["ft"], relax["info"], relax["dist"]),
                    relax["relax_alpha"]), options
    return None, options


def _rigid_align_uv_to_reference(uv, ref):
    """用不缩放刚体变换把闭缝松弛结果对齐回初始落位（仅消除平移/旋转规范自由度）。"""
    uv = np.asarray(uv, float)
    ref = np.asarray(ref, float)
    if len(uv) == 0:
        return uv.copy()
    cu, cr = uv.mean(axis=0), ref.mean(axis=0)
    P, Q = uv - cu, ref - cr
    cross = float(np.sum(P[:, 0] * Q[:, 1] - P[:, 1] * Q[:, 0]))
    dot = float(np.sum(P[:, 0] * Q[:, 0] + P[:, 1] * Q[:, 1]))
    if abs(cross) + abs(dot) <= 1e-15:
        return uv - cu + cr
    ang = math.atan2(cross, dot)
    c, s = math.cos(ang), math.sin(ang)
    R = np.array([[c, -s], [s, c]], float)
    return P @ R.T + cr


@dataclass(frozen=True)
class _ClosedSeamTopology:
    root_of: tuple[int, ...]
    merged_ft: list[list[int]]
    rest_triangles: tuple[tuple[int, int, int], ...]


def _closed_seam_topology(n, FT, pairs, rest_triangles):
    """Preserve ordered seam representatives and the unmerged rest mesh."""
    find, union = facade_attr("tools.uv.uv_incremental_weld", "_union_find", _union_find)(n)
    for a, b in _pairs_vt(pairs):
        union(a, b)
    root_of = tuple(find(i) for i in range(n))
    merged_ft = [[root_of[int(t)] for t in face] for face in FT]
    return _ClosedSeamTopology(root_of, merged_ft, tuple(rest_triangles))


def _solve_closed_uv(initial, rest_uv, topology, iterations=20, arap_weight=1.0):
    """在“接缝已合并”的拓扑上做 2D ARAP，保持精确闭缝并降低局部畸变。

    变量是 union-find 后的共享接缝组；三角形 rest 边仍取原始未合并的 rest_uv，
    所以合并后两侧被压坏的局部形状可以重新分配回各自岛内顶点。积分器沿用标准
    ARAP 边项（每个三角形每条边计一次），不加 preserve 锚点，最后用刚体对齐消掉
    全局平移/旋转规范自由度。返回展开回原 vt 长度的 UV。
    """
    initial = np.asarray(initial, float)
    rest_uv = np.asarray(rest_uv, float)
    roots = sorted(set(topology.root_of))
    rid = {r: i for i, r in enumerate(roots)}
    group_of = np.array([rid[root] for root in topology.root_of], int)
    n_groups = len(roots)
    groups = collections.defaultdict(list)
    for i, g in enumerate(group_of):
        groups[int(g)].append(i)
    init = np.zeros((n_groups, 2), float)
    for g, vs in groups.items():
        init[g] = initial[vs].mean(axis=0)

    mtris = [(int(group_of[a]), int(group_of[b]), int(group_of[c]), (a, b, c))
             for a, b, c in topology.rest_triangles]
    has_edges = any(not (mi == mj == mk) for mi, mj, mk, _old in mtris)
    if not has_edges:
        return initial.copy()

    try:
        from scipy import sparse
        from scipy.sparse.linalg import spsolve
    except Exception:  # pragma: no cover - scipy 是本仓库既有依赖
        raise

    uv = init.copy()
    for _it in range(max(1, int(iterations))):
        rot = {}
        for mi, mj, mk, old in mtris:
            a, b, c = old
            cross = dot = 0.0
            for i, j in ((a, b), (b, c), (c, a)):
                gi, gj = int(group_of[i]), int(group_of[j])
                if gi == gj:
                    continue
                x = rest_uv[j] - rest_uv[i]
                y = uv[gj] - uv[gi]
                cross += x[0] * y[1] - x[1] * y[0]
                dot += x[0] * y[0] + x[1] * y[1]
            ang = math.atan2(cross, dot)
            c, s = math.cos(ang), math.sin(ang)
            rot[old] = np.array([[c, -s], [s, c]], float)

        rows, cols, data = [], [], []
        rhs = np.zeros((n_groups, 2), float)
        for mi, mj, mk, old in mtris:
            a, b, c = old
            R = rot[old]
            for i, j in ((a, b), (b, c), (c, a)):
                gi, gj = int(group_of[i]), int(group_of[j])
                if gi == gj:
                    continue
                w = float(arap_weight)
                rows.extend((gi, gj, gi, gj))
                cols.extend((gi, gj, gj, gi))
                data.extend((w, w, -w, -w))
                r = R @ (rest_uv[j] - rest_uv[i])
                rhs[gi] -= r
                rhs[gj] += r
        A = sparse.coo_matrix((data, (rows, cols)), shape=(n_groups, n_groups)).tocsr()
        A = A + sparse.eye(n_groups, format="csr") * 1e-10
        X = spsolve(A, rhs)
        if X.ndim == 1:
            X = X.reshape(n_groups, 2)
        new = X
        if float(np.max(np.abs(new - uv))) < 1e-10:
            uv = new
            break
        uv = new

    expanded = uv[group_of]
    return _rigid_align_uv_to_reference(expanded, initial)


def _try_relax_closed_candidate(ctx, base_uv, ref_dist, distortion_tol, iterations=20):
    """对“合法但畸变超预算”的精确合并候选做闭缝 ARAP 松弛。

    仅接受仍满足同一合法性审计和同一畸变预算的候选；若满松弛步越界，则在
    从合法基态到满松弛解线段上尝试递减步长。返回含 compact 结果/诊断的 dict 或 None。
    """
    V, F, FT, orig, tris, all_faces, pairs = ctx
    base_uv = np.asarray(base_uv, float)
    topology = _closed_seam_topology(len(base_uv), FT, pairs, tris)
    rel_FT = topology.merged_ft
    ok0, _info0 = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, base_uv, F, rel_FT, all_faces)
    if not ok0:
        return None
    relaxed_uv = facade_attr("tools.uv.uv_incremental_weld", "_solve_closed_uv", _solve_closed_uv)(base_uv, orig, topology, iterations=iterations)
    for alpha in _RELAX_ALPHAS:
        cand_uv = relaxed_uv if alpha == 1.0 else base_uv + alpha * (relaxed_uv - base_uv)
        ok, info, dist, dist_ok = _audit_closure_candidate(
            ctx, cand_uv, rel_FT, ref_dist, distortion_tol)
        if ok and dist_ok:
            return {"uv": cand_uv, "ft": rel_FT, "info": info, "dist": dist,
                    "relaxed": True, "relax_alpha": float(alpha)}
    return None


def _try_exact_closure_modes(ctx, base_uv, ref_dist, distortion_tol,
                             record_distortion=False):
    """统一的精确合并候选搜索：四种 snap 模式 → 合法但超预算时闭缝松弛。

    返回 (result_or_None, options, tried_modes, first_snap)。
    与旧流程保持一致：遇到首个“合法且预算内”的直接候选立即停止；直接候选全失败时，
    按模式顺序对合法候选尝试闭缝松弛。所有验收走同一合法性与畸变预算。
    """
    FT, pairs = ctx.FT, ctx.pairs
    options = []
    legal_snaps = []
    tried_modes = []
    first_snap = None
    for mode in _CLOSURE_MODES:
        tried_modes.append(mode)
        u_mode, ft_mode = _snap_merge_seam_mode(base_uv, FT, pairs, mode)
        ok_mode, info_mode, dist_mode, dist_ok_mode = _audit_closure_candidate(
            ctx, u_mode, ft_mode, ref_dist, distortion_tol)
        option = {"mode": mode, "legal": bool(ok_mode),
                  "distortion_ok": bool(dist_ok_mode)}
        if record_distortion:
            option["distortion"] = _rounded_distortion(dist_mode)
        options.append(option)
        snap = {"mode": mode, "uv": u_mode, "ft": ft_mode, "ok": bool(ok_mode),
                "info": info_mode, "dist": dist_mode,
                "distortion_ok": bool(dist_ok_mode)}
        if first_snap is None:
            first_snap = snap
        if ok_mode:
            legal_snaps.append(snap)
        if ok_mode and dist_ok_mode:
            return (_make_closure_result(
                        mode, (u_mode, ft_mode, info_mode, dist_mode)),
                    options, tried_modes, first_snap)
    for snap in legal_snaps:
        relax = _try_relax_closed_candidate(ctx, snap["uv"], ref_dist, distortion_tol)
        if relax is not None:
            options.append({"mode": snap["mode"], "legal": True,
                            "distortion_ok": True, "relaxed": True,
                            "relax_alpha": relax["relax_alpha"]})
            return (_make_closure_result(
                        snap["mode"],
                        (relax["uv"], relax["ft"], relax["info"], relax["dist"]),
                        relax["relax_alpha"]),
                    options, tried_modes, first_snap)
    return None, options, tried_modes, first_snap
