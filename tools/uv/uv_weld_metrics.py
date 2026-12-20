# -*- coding: utf-8 -*-
"""uv_weld_metrics.py — 三角形/畸变指标、面合法性审计与缝长诊断。"""
import numpy as np
from core import uv_geom as _geom
from core import uv_injectivity as _inj
from tools.uv.uv_weld_topology import _pairs_vt


def _triangles(F, FT):
    """把面扇区三角化成 (vt_a, vt_b, vt_c)，与 uv_injectivity 同口径。"""
    tris = []
    for fi in range(len(F)):
        ft = [int(x) for x in FT[fi]]
        for k in range(1, len(ft) - 1):
            tris.append((ft[0], ft[k], ft[k + 1]))
    return tris


def _tri_signed_area2(uv, tri):
    a, b, c = tri
    p0, p1, p2 = uv[a], uv[b], uv[c]
    return float(_geom.tri_area2(p0[0], p0[1], p1[0], p1[1], p2[0], p2[1]))


def _distortion(uv, rest_uv, tris):
    """受影响三角形边长拉伸/压缩与面积变形综合分位（只统计非退化 rest）。"""
    vals = []
    area_rat = []
    for tri in tris:
        a, b, c = tri
        for i, j in ((a, b), (b, c), (c, a)):
            l0 = float(np.linalg.norm(rest_uv[i] - rest_uv[j]))
            if l0 < 1e-12:
                continue
            l1 = float(np.linalg.norm(uv[i] - uv[j]))
            vals.append(l1 / l0)
        ar0 = abs(_tri_signed_area2(rest_uv, tri))
        ar1 = abs(_tri_signed_area2(uv, tri))
        if ar0 > 1e-16:
            area_rat.append(ar1 / ar0)
    if not vals:
        return {"p50": 1.0, "p95": 1.0, "p99": 1.0, "max": 1.0, "area_p99": 1.0, "score": 0.0}
    v = np.asarray(vals, float)
    # 偏离 1 的幅度比；压缩与拉伸同罚
    dev = np.abs(v - 1.0)
    score = float(np.mean(dev * dev))
    return {"p50": float(np.quantile(v, 0.5)), "p95": float(np.quantile(v, 0.95)),
            "p99": float(np.quantile(v, 0.99)), "max": float(v.max()),
            "area_p99": float(np.quantile(area_rat, 0.99)) if area_rat else 1.0,
            "score": score}


def _legal_on_faces(V, uv, F, FT, faces):
    """用 uv_injectivity.audit_faces 精确检查面集；返回 (ok, info)。"""
    if not faces:
        return True, {"flipped": 0, "degenerate": 0, "overlaps": 0}
    audit = _inj.audit_faces(V, uv, F, FT, faces=sorted(set(int(x) for x in faces)),
                             include_pairs=False, compute_overlaps=True)
    # 整岛镜像不算翻转（与已有 canonical 口径一致）；但逐面 canonical 翻面必须为 0。
    ok = (audit.get("canonical_flipped_faces", 0) == 0
          and audit.get("degenerate_triangles", 0) == 0
          and audit.get("canonical_mixed_sign_faces", 0) == 0
          and audit.get("overlap_pairs", 0) == 0)
    return bool(ok), {
        "flipped": int(audit.get("canonical_flipped_faces", 0)),
        "degenerate": int(audit.get("degenerate_triangles", 0)),
        "overlaps": int(audit.get("overlap_pairs", 0)),
        "mixed": int(audit.get("canonical_mixed_sign_faces", 0)),
        "whole_island_mirrored": bool(audit.get("canonical_whole_island_mirrored", False)),
    }


def _faces_for_vts(F, FT, vts):
    vts = set(int(x) for x in vts)
    return [fi for fi, ft in enumerate(FT) if any(int(t) in vts for t in ft)]


def _distortion_limits(ref_dist, distortion_tol):
    """畸变预算的单一来源：相对上一合法状态允许有限退化，并保留绝对上限。"""
    return (
        max(ref_dist["p99"] * (1.0 + distortion_tol), 1.15),
        max(ref_dist["max"] * (1.0 + 2.0 * distortion_tol), 1.8),
        max(ref_dist["area_p99"] * (1.0 + 2.0 * distortion_tol), 2.0),
    )


def _distortion_within_limit(dist, ref_dist, distortion_tol):
    """精确闭合候选的畸变预算：相对上一合法状态允许微小退化，但保留绝对上限。"""
    p99_lim, max_lim, area_lim = _distortion_limits(ref_dist, distortion_tol)
    return bool(
        dist["p99"] <= p99_lim
        and dist["max"] <= max_lim
        and dist["area_p99"] <= area_lim
    )


def _rounded_distortion(dist):
    return {k: round(v, 8) if isinstance(v, float) else v for k, v in dist.items()}


def seam_cut_length_mm(V, cut_edges):
    """切口 3D 长度（mm）——与 uv_seam_metrics 的缝长同口径：按 3D 边长累加。
    注意这不是 UV 两侧间距；UV 间距只用于求解器内部闭合监测。"""
    V = np.asarray(V, float)
    return float(sum(float(np.linalg.norm(V[int(e[0])] - V[int(e[1])])) for e in cut_edges) * 1000.0)


def seam_uv_gap(uv, pairs):
    """待焊角点对的当前 UV 间距之和（UV 单位，仅求解器内部闭合诊断；不是 3D 缝长）。"""
    return float(sum(float(np.linalg.norm(uv[int(a)] - uv[int(b)])) for a, b in _pairs_vt(pairs)))
