"""skirt_mesh_proxy_eval.py — 网格代理候选离线评估（ProxyCapabilityStudy P0，RESEARCH ONLY）

纪律（用户裁决）：
  · 只在**同一套冻结真值 + 同一套冻结负样本**上比较，不为候选重选真值点、不动区域范围；
  · 每个候选自己声明能力，`deep_interior` 一律 UNSUPPORTED_CAPABILITY（开放补片没有体积语义）；
  · 区域分开报（waist/thigh/knee/hip），不给全局合成分数；
  · 逐点报距离与命中，同时标注「表面邻近命中 ≠ 事件级检出」。

接触容差 `TOL_MM = 10.0` 是**声明值**（布料厚度量级），不按读数调；另附 tol=0 对照。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import time

import numpy as np

SCHEMA = "skirt_mesh_proxy_eval/1"
TOL_MM = 10.0
REGIONS = ("waist", "thigh", "knee", "hip")


def point_triangle_distance(P, A, B, C):
    """向量化：P(N,3) 到三角面 (A,B,C 各 M,3) 的最近距离（mm），返回 (N,M)。"""
    v0 = B - A
    v1 = C - A
    v2 = P[:, None, :] - A[None, :, :]

    d00 = np.einsum("mk,mk->m", v0, v0)[None, :]
    d01 = np.einsum("mk,mk->m", v0, v1)[None, :]
    d11 = np.einsum("mk,mk->m", v1, v1)[None, :]
    d20 = np.einsum("nmk,mk->nm", v2, v0)
    d21 = np.einsum("nmk,mk->nm", v2, v1)

    denom = d00 * d11 - d01 * d01
    denom = np.where(np.abs(denom) < 1e-12, 1e-12, denom)
    v = (d11 * d20 - d01 * d21) / denom
    w = (d00 * d21 - d01 * d20) / denom
    u = 1.0 - v - w
    inside = (u >= 0) & (v >= 0) & (w >= 0)
    closest = A[None, :, :] + v[..., None] * v0[None, :, :] + w[..., None] * v1[None, :, :]
    d_plane = np.linalg.norm(P[:, None, :] - closest, axis=-1)

    def seg(p, a, b):
        p = p[:, None, :]
        ab = b - a
        t = np.einsum("nmk,mk->nm", p - a[None, :, :], ab) / np.maximum(
            np.einsum("mk,mk->m", ab, ab)[None, :], 1e-12)
        t = np.clip(t, 0.0, 1.0)
        c = a[None, :, :] + t[..., None] * ab[None, :, :]
        return np.linalg.norm(p - c, axis=-1)

    d_edge = np.minimum(np.minimum(seg(P, A, B), seg(P, B, C)), seg(P, C, A))
    return np.where(inside, d_plane, d_edge)


def load_mesh(cand):
    V = np.array(cand["verts"], dtype=float) * 1000.0
    F = np.array(cand["faces"], dtype=int)
    return V, F


def nearest(V, F, P, chunk=1500):
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    out = np.empty(len(P))
    for i in range(0, len(P), chunk):
        out[i:i + chunk] = point_triangle_distance(P[i:i + chunk].astype(float), A, B, C).min(axis=1)
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--frozen-truth", required=True)
    ap.add_argument("--negatives", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cand = read_json(a.candidates)
    truth = read_json(a.frozen_truth)
    neg = read_json(a.negatives)

    pts = truth["points"]
    P_truth = np.array([p["world_position"] for p in pts], dtype=float) * 1000.0
    neg_pts = [n for n in neg["points"] if n.get("validity", "VALID") == "VALID"]

    result = {}
    for name, c in cand["candidates"].items():
        V, F = load_mesh(c)
        t0 = time.perf_counter()
        d_truth = nearest(V, F, P_truth)
        dt = time.perf_counter() - t0
        per_point = []
        for p, d in zip(pts, d_truth):
            per_point.append({"sample_id": p["sample_id"], "region": p["region"],
                              "distance_to_proxy_mm": round(float(d), 3),
                              "hit_at_tol%d" % int(TOL_MM): bool(d <= TOL_MM),
                              "hit_at_tol0": bool(d <= 0.05),
                              "truth_class": p["truth_class"]})
        fp, neg_count = {}, {}
        for region in REGIONS:
            rp = [n["world_position"] for n in neg_pts if n["region"] == region]
            neg_count[region] = len(rp)
            if not rp:
                fp[region] = None
                continue
            Pn = np.array(rp, dtype=float) * 1000.0
            dn = nearest(V, F, Pn)
            fp[region] = {"hits": int((dn <= TOL_MM).sum()), "negatives": len(rp),
                          "fp_rate": round(float((dn <= TOL_MM).mean()), 5)}
        knee_hits = sum(1 for r in per_point if r["region"] == "knee" and r["hit_at_tol%d" % int(TOL_MM)])
        result[name] = {
            "geometry_digest": c["geometry_digest"], "topology_digest": c["topology_digest"],
            "declared_capability": c["declared_capability"], "closed": c["closed"],
            "vertex_count": c["vertex_count"], "face_count": c["uv_face_count"],
            "knee_points": 5, "knee_hits": knee_hits,
            "knee_surface_recall": round(knee_hits / 5.0, 4),
            "deep_recall": "UNSUPPORTED_CAPABILITY",
            "false_positive_by_region": fp,
            "query_cost_ms_per_1000_points": round(dt / max(len(pts), 1) * 1000.0, 6),
            "per_point": per_point,
        }

    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "tol_mm": TOL_MM, "tol_declared_not_fitted": True,
           "truth": {"source": a.frozen_truth, "points": len(pts),
                     "classes": sorted({p["truth_class"] for p in pts})},
           "negatives": {"source": a.negatives, "points": len(neg_pts),
                         "fingerprint": neg.get("rules", {}).get("fingerprint")},
           "candidates": result,
           "comparison_note": ("表面邻近命中 ≠ 事件级检出：真值点是深埋顶点，"
                               "表面代理负责的是「该处是否发生了穿越事件」，两者不是同一个查询"),
           "capability_table": {"CAPSULE_SURFACE": "已实现，膝部 0/5（posed）",
                                "MESH_SURFACE_PROXIMITY": "本轮候选，逐点距离见 per_point",
                                "DEEP_INTERIOR": "UNSUPPORTED_CAPABILITY",
                                "PELVIS_GLUTE": "UNQUERYABLE"},
           "production_integration": "NOT_APPROVED"}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("MESH_PROXY_EVAL %s" % a.out)
    for name, r in result.items():
        fpv = {k: (None if v is None else v["hits"]) for k, v in r["false_positive_by_region"].items()}
        print("  %-22s knee=%d/5 recall=%.2f FP=%s cost=%.4fms/1k" % (
            name, r["knee_hits"], r["knee_surface_recall"], fpv, r["query_cost_ms_per_1000_points"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
