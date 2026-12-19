# -*- coding: utf-8 -*-
"""三角形应变张量检测（Experiment D，纯 numpy，不依赖 bpy）。

对每个三角形用边长 Gram 矩阵求局部 2×2 变形梯度平方奇异值：
  C = (Dmᵀ Dm)⁻¹ (Dsᵀ Ds)
主拉伸 s1,s2 = sqrt(eig(C))，因此对任意 3D 旋转严格不变；
可区分拉伸(s1)、压缩(s2)、剪切(s1-s2 / 各向异性)与面积变化(det ratio)。
"""
from __future__ import annotations

import math

import numpy as np

_EPS = 1e-12
_NEUTRAL = {"valid": False, "stretch_max": 1.0, "compression_min": 1.0,
            "shear": 0.0, "anisotropy": 0.0, "area_ratio": 1.0,
            "singular_values": [1.0, 1.0]}


def _tri3(x):
    a = np.asarray(x, dtype=np.float64)
    if a.shape == (3, 2):
        a = np.hstack([a, np.zeros((3, 1), dtype=np.float64)])
    if a.shape != (3, 3):
        raise ValueError("triangle must be 3 points in 2D/3D: %r" % (a.shape,))
    return a


def triangle_strain(rest_tri, def_tri):
    """返回单三角形应变度量；退化三角形返回 valid=False 的中性值。"""
    r = _tri3(rest_tri)
    p = _tri3(def_tri)
    dm = np.column_stack([r[1] - r[0], r[2] - r[0]])
    ds = np.column_stack([p[1] - p[0], p[2] - p[0]])
    gm = dm.T @ dm
    gs = ds.T @ ds
    if float(np.linalg.det(gm)) <= _EPS:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    try:
        c = np.linalg.solve(gm, gs)
        eig = np.linalg.eigvals(c)
    except np.linalg.LinAlgError:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    if np.max(np.abs(np.imag(eig))) > 1e-6:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    vals = np.clip(np.sort(np.real(eig))[::-1], 0.0, None)
    s1, s2 = math.sqrt(float(vals[0])), math.sqrt(float(vals[1]))
    area_ratio = math.sqrt(max(float(np.linalg.det(gs) / np.linalg.det(gm)), 0.0))
    return {
        "valid": True,
        "stretch_max": s1,
        "compression_min": s2,
        "shear": s1 - s2,
        "anisotropy": math.log(s1 / max(s2, _EPS)) if s1 > _EPS else 0.0,
        "area_ratio": area_ratio,
        "singular_values": [s1, s2],
    }


def batch_triangle_strain(rest_vertices, def_vertices, triangles):
    """向量化逐三角形应变（numpy，适合逐帧整网格调用）。

    返回 dict of ndarray: valid/stretch_max/compression_min/shear/anisotropy/area_ratio。
    与 triangle_strain 同口径；rest 退化三角形 valid=False 并取中性值；
    动态塌缩（def 退化）保留 valid=True，s2/area_ratio→0，计为极端压缩。
    """
    rv = np.asarray(rest_vertices, dtype=np.float64)
    dv = np.asarray(def_vertices, dtype=np.float64)
    tr = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    if len(tr) == 0:
        z = np.zeros(0, dtype=np.float64)
        return {"valid": np.zeros(0, dtype=bool), "stretch_max": z + 1.0,
                "compression_min": z + 1.0, "shear": z, "anisotropy": z,
                "area_ratio": z + 1.0}
    r = rv[tr]                       # (T,3,3)
    p = dv[tr]
    dm = np.stack([r[:, 1] - r[:, 0], r[:, 2] - r[:, 0]], axis=2)  # (T,3,2)
    ds = np.stack([p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]], axis=2)
    gm = np.einsum("tki,tkj->tij", dm, dm)
    gs = np.einsum("tki,tkj->tij", ds, ds)
    detm = gm[:, 0, 0] * gm[:, 1, 1] - gm[:, 0, 1] * gm[:, 1, 0]
    dets = gs[:, 0, 0] * gs[:, 1, 1] - gs[:, 0, 1] * gs[:, 1, 0]
    valid = detm > _EPS
    safe = np.where(valid, detm, 1.0)
    # inv(gm) @ gs 的解析式（2x2），避免逐三角形 solve
    a00 = gm[:, 1, 1] / safe; a01 = -gm[:, 0, 1] / safe
    a10 = a01; a11 = gm[:, 0, 0] / safe
    c00 = a00 * gs[:, 0, 0] + a01 * gs[:, 1, 0]
    c01 = a00 * gs[:, 0, 1] + a01 * gs[:, 1, 1]
    c10 = a10 * gs[:, 0, 0] + a11 * gs[:, 1, 0]
    c11 = a10 * gs[:, 0, 1] + a11 * gs[:, 1, 1]
    trc = c00 + c11
    detc = c00 * c11 - c01 * c10
    disc = np.sqrt(np.clip(trc * trc - 4.0 * detc, 0.0, None))
    l1 = np.clip((trc + disc) * 0.5, 0.0, None)
    l2 = np.clip((trc - disc) * 0.5, 0.0, None)
    s1 = np.sqrt(l1); s2 = np.sqrt(l2)
    area = np.sqrt(np.clip(dets / safe, 0.0, None))
    shear = s1 - s2
    aniso = np.where(s1 > _EPS, np.log(np.maximum(s1, _EPS) / np.maximum(s2, _EPS)), 0.0)
    out = {"valid": valid, "stretch_max": s1, "compression_min": s2,
           "shear": shear, "anisotropy": aniso, "area_ratio": area}
    if not np.all(valid):
        bad = ~valid
        out["stretch_max"] = np.where(bad, 1.0, out["stretch_max"])
        out["compression_min"] = np.where(bad, 1.0, out["compression_min"])
        out["shear"] = np.where(bad, 0.0, out["shear"])
        out["anisotropy"] = np.where(bad, 0.0, out["anisotropy"])
        out["area_ratio"] = np.where(bad, 1.0, out["area_ratio"])
    return out


def mesh_triangle_strains(rest_vertices, def_vertices, triangles, triangle_ids=None):
    """逐三角形应变；返回 list[dict]（含 triangle_id），退化三角形保留 valid=False。"""
    rv = np.asarray(rest_vertices, dtype=np.float64)
    dv = np.asarray(def_vertices, dtype=np.float64)
    out = []
    for k, tri in enumerate(triangles or ()):
        ti = int(triangle_ids[k]) if triangle_ids is not None else int(k)
        idx = [int(i) for i in tri]
        row = triangle_strain(rv[idx], dv[idx])
        row["triangle_id"] = ti
        out.append(row)
    return out


def _quantile(vals, q):
    if not vals:
        return 0.0
    a = sorted(float(v) for v in vals)
    if len(a) == 1:
        return a[0]
    pos = (len(a) - 1) * float(q)
    lo = int(math.floor(pos)); hi = int(math.ceil(pos))
    w = pos - lo
    return a[lo] * (1.0 - w) + a[hi] * w


def strain_stats(rows, stretch_p99_threshold=1.2, shear_p99_threshold=0.35):
    """按三角形集合聚合应变（与三角形顺序/材质拆件无关），并给出最差三角形。"""
    valid = [r for r in (rows or ()) if r.get("valid", True)]
    if not valid:
        return {"triangles": 0, "valid_triangles": 0, "stretch_p99": 1.0,
                "stretch_max": 1.0, "compression_min": 1.0, "shear_max": 0.0,
                "shear_p99": 0.0, "area_ratio_min": 1.0, "area_ratio_max": 1.0,
                "worst": None, "over_threshold": 0}
    s1 = [float(r["stretch_max"]) for r in valid]
    s2 = [float(r["compression_min"]) for r in valid]
    sh = [float(r["shear"]) for r in valid]
    ar = [float(r["area_ratio"]) for r in valid]
    worst = max(valid, key=lambda r: (float(r["stretch_max"]), -int(r.get("triangle_id", 0))))
    over = sum(1 for r in valid
               if float(r["stretch_max"]) > stretch_p99_threshold
               or float(r["shear"]) > shear_p99_threshold
               or float(r["compression_min"]) < 1.0 / max(stretch_p99_threshold, _EPS))
    return {
        "triangles": len(rows or ()),
        "valid_triangles": len(valid),
        "stretch_p99": _quantile(s1, 0.99),
        "stretch_max": max(s1),
        "compression_min": min(s2),
        "shear_max": max(sh),
        "shear_p99": _quantile(sh, 0.99),
        "area_ratio_min": min(ar),
        "area_ratio_max": max(ar),
        "worst": dict(worst),
        "over_threshold": over,
    }


def strain_defects(rest_vertices, def_vertices, triangles, *,
                   mesh="", part="", frame=0, triangle_ids=None,
                   stretch_threshold=1.2, shear_threshold=0.35,
                   dominant_bones=None, weight_gradient=None):
    """输出证据结构 Defect(part, frame, triangle_id, stretch/compression/shear, ...)。"""
    rows = mesh_triangle_strains(rest_vertices, def_vertices, triangles, triangle_ids)
    defects = []
    for k, r in enumerate(rows):
        if not r.get("valid", True):
            continue
        if not (r["stretch_max"] > stretch_threshold or r["shear"] > shear_threshold
                or r["compression_min"] < 1.0 / max(stretch_threshold, _EPS)):
            continue
        ti = int(r.get("triangle_id", k))
        defects.append({
            "kind": "strain", "mesh": mesh, "part": part, "frame": int(frame),
            "triangle_id": ti, "stretch_max": round(float(r["stretch_max"]), 4),
            "compression_min": round(float(r["compression_min"]), 4),
            "shear": round(float(r["shear"]), 4),
            "area_ratio": round(float(r["area_ratio"]), 4),
            "dominant_bones": list((dominant_bones or {}).get(ti, [])),
            "weight_gradient": (weight_gradient or {}).get(ti),
        })
    return defects


def filter_triangle_indices(rest_vertices, triangles, min_edge=0.0015,
                            min_area=1e-6, min_quality=0.1):
    """返回 rest 三角形中适合应变测量的布尔掩码（过滤微短边/近退化/细长条）。

    与边长闸门保留 >=1.5mm 边同口径；质量因子 q=4√3·area/Σedge²（等边=1）。
    """
    rv = np.asarray(rest_vertices, dtype=np.float64)
    tr = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    if not len(tr):
        return np.zeros(0, dtype=bool)
    a = rv[tr[:, 0]]; b = rv[tr[:, 1]]; c = rv[tr[:, 2]]
    e1 = np.linalg.norm(a - b, axis=1)
    e2 = np.linalg.norm(b - c, axis=1)
    e3 = np.linalg.norm(c - a, axis=1)
    el = np.minimum.reduce([e1, e2, e3])
    ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    q = 4.0 * math.sqrt(3.0) * ar / np.maximum(e1 * e1 + e2 * e2 + e3 * e3, 1e-18)
    return (el >= float(min_edge)) & (ar >= float(min_area)) & (q >= float(min_quality))


def _tri_rest_areas(rest_vertices, triangles):
    rv = np.asarray(rest_vertices, dtype=np.float64)
    tr = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    if not len(tr):
        return np.zeros(0, dtype=np.float64)
    a = rv[tr[:, 0]]; b = rv[tr[:, 1]]; c = rv[tr[:, 2]]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def expand_vertex_region(seed_vertices, triangles, rings=1):
    """按三角形拓扑把缺陷核心顶点向外扩 rings 环（修复区域），返回排序后的顶点号。"""
    tr = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    adj = {}
    for t in tr:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        adj.setdefault(a, set()).update((b, c))
        adj.setdefault(b, set()).update((a, c))
        adj.setdefault(c, set()).update((a, b))
    cur = {int(v) for v in (seed_vertices or ())}
    for _ in range(max(0, int(rings))):
        nxt = set(cur)
        for v in cur:
            nxt.update(adj.get(v, ()))
        if nxt == cur:
            break
        cur = nxt
    return sorted(cur)


def cluster_strain_events(events, rest_vertices, triangles, *, rings=1):
    """把逐帧超阈值三角形按空间（共享边连通）聚类成分可解释的缺陷区域。

    events 每项含 frame/triangle_id/stretch_max/compression_min/shear/area_ratio。
    聚类只合并在同一连通片上出现过的三角形；每个簇记录受影响帧、最坏帧、
    面积与向外扩 rings 环的 repair_region（交给权重修复器，避免只改坏顶点）。
    """
    evs = list(events or ())
    per_tri = {}
    frames_by_tri = {}
    for e in evs:
        ti = int(e["triangle_id"])
        frames_by_tri.setdefault(ti, set()).add(int(e.get("frame", 0)))
        cur = per_tri.get(ti)
        row = {"triangle_id": ti, "frame": int(e.get("frame", 0)),
               "stretch_max": float(e.get("stretch_max", 1.0)),
               "compression_min": float(e.get("compression_min", 1.0)),
               "shear": float(e.get("shear", 0.0)),
               "area_ratio": float(e.get("area_ratio", 1.0))}
        if cur is None:
            per_tri[ti] = row
        else:
            if row["stretch_max"] > cur["stretch_max"]:
                cur["stretch_max"] = row["stretch_max"]; cur["frame"] = row["frame"]
            cur["compression_min"] = min(cur["compression_min"], row["compression_min"])
            cur["shear"] = max(cur["shear"], row["shear"])
            cur["area_ratio"] = min(cur["area_ratio"], row["area_ratio"])
    if not per_tri:
        return []
    tr = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    # 共享边邻接
    edge_map = {}
    for ti, t in enumerate(tr):
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        for e in ((a, b), (b, c), (c, a)):
            key = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
            edge_map.setdefault(key, []).append(ti)
    adj = {}
    for owners in edge_map.values():
        if len(owners) > 1:
            for i in range(len(owners)):
                for j in range(i + 1, len(owners)):
                    a, b = owners[i], owners[j]
                    adj.setdefault(a, set()).add(b)
                    adj.setdefault(b, set()).add(a)
    active = set(per_tri)
    seen = set()
    areas = _tri_rest_areas(rest_vertices, tr)
    clusters = []
    for start in sorted(active):
        if start in seen:
            continue
        stack = [start]; seen.add(start); comp = []
        while stack:
            cur = stack.pop(); comp.append(cur)
            for nb in adj.get(cur, ()):
                if nb in active and nb not in seen:
                    seen.add(nb); stack.append(nb)
        comp.sort()
        tri_ids = [int(per_tri[t]["triangle_id"]) for t in comp]
        verts = sorted({int(v) for t in comp for v in tr[t]})
        worst_tri = max(comp, key=lambda t: (per_tri[t]["stretch_max"], -t))
        rows = [per_tri[t] for t in comp]
        frames = sorted({f for t in comp for f in frames_by_tri.get(t, ())})
        aff = sum(float(areas[t]) for t in comp if t < len(areas))
        clusters.append({
            "kind": "strain_cluster",
            "triangle_ids": tri_ids,
            "vertex_ids": verts,
            "worst_frame": int(per_tri[worst_tri]["frame"]),
            "worst_triangle_id": int(per_tri[worst_tri]["triangle_id"]),
            "affected_frames": frames,
            "max_stretch": round(max(r["stretch_max"] for r in rows), 4),
            "max_compression": round(min(r["compression_min"] for r in rows), 4),
            "max_shear": round(max(r["shear"] for r in rows), 4),
            "affected_area": round(aff, 6),
            "event_count": len(frames_by_tri.get(worst_tri, ())),
            "repair_region": expand_vertex_region(verts, tr, rings=rings),
        })
    clusters.sort(key=lambda c: (-c["max_stretch"], -c["affected_area"], c["triangle_ids"][0]))
    return clusters

