"""MIN_WARP 三角化：四边面选「相邻两三角共面度更好」的那条对角线。

与 Blender 三个内置策略都不同，别混：
  · BEAUTY       优化三角形最小角（不是共面度），对细长蝶形常选错（实测 79%）
  · SHORT_EDGE   按对角线**长度**选，与 warp 无关
  · MIN_WARP     按 warp 选：warp = 两个三角法线夹角，选小的那条

四条保护规则：
  1. 只处理四边面；三角与 N-gon 原样通过，不改它们的三角化策略
  2. 只允许拓扑合法的对角线：目标对角线不能被别的面占用（含边界边）
  3. 退化三角形不强行选：任一三角面积相对过小 → degenerate，按固定顺序保留 AC
  4. 平局确定性：|warp_ac − warp_bd| 小于容差时，选顶点编号小的那条对角线

两种三角化都 ≥90° 时输出 UNRESOLVED_WARP，**不宣称修复**——只是没有更差。
"""
from __future__ import annotations

import numpy as np

from . import topo

MIN_WARP_THRESHOLD_DEG = 90.0
TIE_EPS_DEG = 1e-6
AREA_REL_EPS = 1e-9


def _tri_normal_wlen(P, i, j, k):
    n = np.cross(P[j] - P[i], P[k] - P[i])
    L = float(np.linalg.norm(n))
    return (n / L if L > 1e-30 else n), L


def _warp(P, t1, t2):
    """三角 t1/t2（顶点在四边形局部下标）法线夹角 → 度（0–90）。

    不取 abs：折叠角保留 0–180。取 abs 会把 150° 折痕压成 30°，
    并让「恰好 90°」变成钳位假象（2026-12-13 实测踩过）。
    正常四边形的两个三角同向，dot>0；dot<0 本身就是违反绕向一致。
    任一三角退化时返回 180（不可判定，按最坏处理）。
    """
    n1, l1 = _tri_normal_wlen(P, *t1)
    n2, l2 = _tri_normal_wlen(P, *t2)
    if l1 < 1e-30 or l2 < 1e-30:
        return 180.0
    return float(np.degrees(np.arccos(np.clip(float(n1 @ n2), -1.0, 1.0))))


def _tri_area(P, i, j, k):
    return 0.5 * float(np.linalg.norm(np.cross(P[j] - P[i], P[k] - P[i])))


def min_warp_triangulate(V, faces, *, threshold_deg=MIN_WARP_THRESHOLD_DEG):
    """→ (tris, report)。四边面输出 2 个三角，其余原样输出。"""
    V = np.asarray(V, dtype=float)
    faces = [tuple(int(x) for x in f) for f in faces]

    E, C = topo.face_edge_counts(faces)
    Cmap = {(int(a), int(b)): int(n) for (a, b), n in zip(E, C)}

    claimed = {}   # 已分配出去的对角线：两个 quad 共用同一条对角线会让它被 4 个三角用
    tris = []
    resolved = unresolved = degenerate = illegal = passthrough = 0
    warp_before, warp_after, unresolved_ids = [], [], []

    for fi, f in enumerate(faces):
        if len(f) != 4:
            tris.append(f)
            passthrough += 1
            continue
        a, b, c, d = f
        P = V[[a, b, c, d]]

        w_ac = _warp(P, (0, 1, 2), (0, 2, 3))
        w_bd = _warp(P, (0, 1, 3), (1, 2, 3))
        before = max(w_ac, w_bd)
        warp_before.append(before)

        qarea = _tri_area(P, 0, 1, 2) + _tri_area(P, 0, 2, 3)
        deg = (qarea < 1e-30 or
               _tri_area(P, 0, 1, 2) <= AREA_REL_EPS * qarea or
               _tri_area(P, 0, 2, 3) <= AREA_REL_EPS * qarea or
               _tri_area(P, 0, 1, 3) <= AREA_REL_EPS * qarea or
               _tri_area(P, 1, 2, 3) <= AREA_REL_EPS * qarea)

        # 规则 4：平局按顶点编号；规则 3：退化按固定顺序保留 AC
        if deg:
            pick_ac = True
        elif abs(w_ac - w_bd) <= TIE_EPS_DEG:
            pick_ac = min(a, c) <= min(b, d)
        else:
            pick_ac = w_ac <= w_bd

        if pick_ac:
            tri = [(a, b, c), (a, c, d)]
            w = w_ac
            tgt = (a, c)
        else:
            tri = [(a, b, d), (b, c, d)]
            w = w_bd
            tgt = (b, d)

        # 规则 2：目标对角线已被别的面占用（含边界边、已分配的对角线）→ 退回另一条
        key = (min(tgt), max(tgt))
        if Cmap.get(key, 0) > 0 or key in claimed:
            if pick_ac:
                tri, w, tgt = [(a, b, d), (b, c, d)], w_bd, (b, d)
            else:
                tri, w, tgt = [(a, b, c), (a, c, d)], w_ac, (a, c)
            key = (min(tgt), max(tgt))
            illegal += 1
        claimed[key] = fi

        if deg:
            degenerate += 1
        elif w >= threshold_deg:
            unresolved += 1
            unresolved_ids.append(fi)
        else:
            resolved += 1
        warp_after.append(w)
        tris.extend(tri)

    report = {
        "policy": "MIN_WARP",
        "threshold_deg": float(threshold_deg),
        "n_faces_in": len(faces),
        "n_tris_out": len(tris),
        "resolved": resolved,
        "unresolved_warp": unresolved,
        "degenerate": degenerate,
        "illegal_fallback": illegal,
        "passthrough": passthrough,
        "max_warp_before": round(max(warp_before), 3) if warp_before else 0.0,
        "max_warp_after": round(max(warp_after), 3) if warp_after else 0.0,
        "n_warp_gt_threshold_before": int(sum(1 for x in warp_before if x >= threshold_deg)),
        "n_warp_gt_threshold_after": int(sum(1 for x in warp_after if x >= threshold_deg)),
        "unresolved_face_ids": unresolved_ids[:50],
    }
    return tris, report


def verify_triangulation(faces, tris, report=None):
    """修复后检查：三角化不许改任何拓扑量，也不许让 warp 变差。

    `ok` 为假时，这次三角化不能记作「修复成功」（顶多算「未恶化」）。
    """
    E0, C0 = topo.face_edge_counts(faces)
    E1, C1 = topo.face_edge_counts(tris)
    b0, b1 = int((C0 == 1).sum()), int((C1 == 1).sum())
    nm0, nm1 = int((C0 >= 3).sum()), int((C1 >= 3).sum())
    nv0 = len({v for f in faces for v in f})
    nv1 = len({v for f in tris for v in f})

    checks = {
        "n_verts_same": nv0 == nv1,
        "boundary_edges_same": b0 == b1,
        "nonmanifold_not_increased": nm1 <= nm0,
    }
    if report:
        checks["max_warp_not_worse"] = report["max_warp_after"] <= report["max_warp_before"] + 1e-6
        checks["no_new_over_threshold"] = (
            report["n_warp_gt_threshold_after"] <= report["n_warp_gt_threshold_before"])
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "boundary_edges_before": b0, "boundary_edges_after": b1,
        "nonmanifold_before": nm0, "nonmanifold_after": nm1,
        "verts_before": nv0, "verts_after": nv1,
    }
