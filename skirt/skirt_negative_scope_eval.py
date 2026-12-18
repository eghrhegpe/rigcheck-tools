"""skirt_negative_scope_eval.py — 负样本资格集合上的误覆盖重放（P0.3）

三个代理用**同一套冻结负样本、同一坐标系、同一容差**。输出分开报，不合成一个分数：

  误命中数 / 误覆盖率（micro）/ 分区域率 / 分侧别率 / 分姿态率 / 未分类率
  宏平均（等权每区域）+ 面积加权 + 原始顶点级（对照去重级）

所有权重方案在 `configs/skirt_negative_scope.json` 里先于代理结果冻结。
全部结果标 `DIAGNOSTIC_ONLY`：负样本代表性尚未被证明。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json

import numpy as np

import skirt_proxy_coverage as C
import skirt_mesh_proxy_eval as M

SCHEMA = "skirt_negative_scope_eval/1"
TOL_MM = 10.0
REGIONS = ("waist", "hip", "thigh", "knee")


def cap_signed(p_mm, cap):
    p = [p_mm[0] / 1000.0, p_mm[1] / 1000.0, p_mm[2] / 1000.0]
    return C.point_segment_distance_mm(p, cap["a"], cap["b"]) - cap["radius_m"] * 1000.0


def rates(flags, samples, area=False):
    if not samples:
        return None
    if area:
        w = np.array([s["area_mm2"] for s in samples], dtype=float)
        return float((flags * w).sum() / w.sum()) if w.sum() > 0 else None
    return float(flags.mean())


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--negatives", required=True)
    ap.add_argument("--pose-spec", required=True)
    ap.add_argument("--mesh-candidates", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    neg = read_json(a.negatives)
    spec = read_json(a.pose_spec)
    cand = read_json(a.mesh_candidates)
    caps = [c for c in spec["proxies"] if c["type"] == "capsule"]

    samples = neg["samples"]
    confirmed = [s for s in samples if s["eligibility_status"] == "CONFIRMED_NEGATIVE"]
    uncertain = [s for s in samples if s["eligibility_status"] == "NEAR_SURFACE_UNCERTAIN"]
    unclass = [s for s in samples if s["eligibility_status"] == "UNCLASSIFIED"]

    families = {"posed_capsules": None}
    for name, c in cand["candidates"].items():
        V, F = M.load_mesh(c)
        families[name] = (V, F)

    def hit_flags(kind, pts_mm):
        if kind == "posed_capsules":
            return np.array([min(cap_signed(p, c) for c in caps) <= TOL_MM for p in pts_mm])
        V, F = families[kind]
        d = M.nearest(V, F, np.array(pts_mm, dtype=float))
        return d <= TOL_MM

    def block(pts):
        pos = [s["world_position"] for s in pts]
        P = np.array(pos, dtype=float) * 1000.0
        out = {}
        for kind in families:
            f = hit_flags(kind, P)
            per_region = {}
            for r in REGIONS:
                idx = [i for i, s in enumerate(pts) if s["anatomical_region"] == r]
                per_region[r] = ({"hits": int(f[idx].sum()), "negatives": len(idx),
                                  "rate": round(float(f[idx].mean()), 5)} if idx else None)
            per_side = {}
            for side in ("RIGHT", "LEFT"):
                idx = [i for i, s in enumerate(pts) if s["anatomical_side"] == side]
                per_side[side] = ({"hits": int(f[idx].sum()), "negatives": len(idx),
                                   "rate": round(float(f[idx].mean()), 5)} if idx else None)
            per_pose = {neg["pose"]["pose_id"]: round(float(f.mean()), 5) if len(pts) else None}
            region_rates = [v["rate"] for v in per_region.values() if v]
            sub = [s for s in pts]
            out[kind] = {
                "hits": int(f.sum()), "negatives": len(pts),
                "rate_micro": round(float(f.mean()), 5) if len(pts) else None,
                "rate_macro_region": round(sum(region_rates) / len(region_rates), 5) if region_rates else None,
                "rate_area_weighted": (round(rates(f, sub, area=True), 5) if len(pts) else None),
                "by_region": per_region, "by_side": per_side, "by_pose": per_pose,
            }
        return out

    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "status": "DIAGNOSTIC_ONLY",
           "why_diagnostic_only": "负样本代表性尚未证明；不得作为代理质量结论或 PenGate 依据",
           "tol_mm": TOL_MM, "tol_declared_not_fitted": True,
           "negatives": {"source": a.negatives, "rule_revision": neg["rule_revision"],
                         "counts_raw": neg["counts_raw"], "counts_dedup": neg["counts_dedup"],
                         "confirmed_negative_dedup": len(confirmed),
                         "near_surface_uncertain_dedup": len(uncertain),
                         "unclassified_dedup": len(unclass),
                         "unclassified_rate": round((len(uncertain) + len(unclass)) / max(len(samples), 1), 5),
                         "weights": neg["rule"]["weights"]},
           "denominator": "CONFIRMED_NEGATIVE（20mm 栅格去重后）",
           "families": block(confirmed),
           "uncertain_reported_separately": {
               kind: {"hits": v["hits"], "negatives": v["negatives"], "rate": v["rate_micro"]}
               for kind, v in block(uncertain).items()} if uncertain else None,
           "note": ("误覆盖率 = 误命中 / 确认负样本；微平均、宏平均（等权区域）、面积加权三条口径同时给；"
                    "原始顶点级与 20mm 去重级分开，避免顶点密度当独立样本数")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("NEG_SCOPE_EVAL %s confirmed=%d uncertain=%d unclassified_rate=%s" % (
        a.out, len(confirmed), len(uncertain), doc["negatives"]["unclassified_rate"]))
    for kind, v in doc["families"].items():
        print("  %-22s hits=%d/%d micro=%s macro=%s area=%s" % (
            kind, v["hits"], v["negatives"], v["rate_micro"], v["rate_macro_region"], v["rate_area_weighted"]))
        print("      regions", {r: (None if x is None else x["rate"]) for r, x in v["by_region"].items()})
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
