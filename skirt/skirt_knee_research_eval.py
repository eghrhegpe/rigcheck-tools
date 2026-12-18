"""skirt_knee_research_eval.py — 膝部候选离线对照（第十三轮 P1.2，RESEARCH ONLY）

裁决原文：候选只在离线评估副本里比较，不接求解器、不改基线；必须同时报告
膝部 Recall、其他区域误覆盖、代理体积变化和跨侧命中。

四组对照：
  C0  posed thigh/shin（现状）
  C1  knee_mesh_capsule_p90（网格膝带、关节角平分线轴、径向 P90）
  C1d knee_mesh_capsule_p50_DIAGNOSTIC（只作半径口径敏感性诊断，不是候选）
  C2  knee_mesh_chain2（同带切两段）

体积按解析公式 πr²L + 4/3πr³ 计；「误覆盖」= 候选在膝以外区域（waist/thigh/hip）命中的负样本数。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import math

import skirt_proxy_coverage as C

SCHEMA = "skirt_knee_candidate_eval/1"
OUT_OF_SCOPE = ("waist", "thigh", "hip")


def volume_mm3(cap):
    r = cap["radius_m"] * 1000.0
    a, b = cap["a"], cap["b"]
    L = math.dist(a, b) * 1000.0
    return math.pi * r * r * L + 4.0 / 3.0 * math.pi * r ** 3


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--pose-spec", required=True)
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--truth", required=True)
    ap.add_argument("--negatives", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--driver-side", default="RIGHT")
    a = ap.parse_args(argv)
    posed = read_json(a.pose_spec)
    cand = read_json(a.candidates)
    truth = read_json(a.truth)
    neg = read_json(a.negatives)
    base_caps = [c for c in posed["proxies"] if c["type"] == "capsule"]
    base_vol = sum(volume_mm3(c) for c in base_caps)
    neg_pts = [n for n in neg["points"] if n.get("validity", "VALID") == "VALID"]

    knee_truth = [p for p in truth["points"] if p["region"] == "knee" and p.get("validity", "VALID") == "VALID"]
    rows = {}

    def run(tag, cands):
        spec = dict(posed)
        spec["proxies"] = base_caps + cands
        cov = C.evaluate(truth, spec, negatives=neg, driver_side=a.driver_side)
        knee_rows = [r for r in cov["per_point"] if r["region"] == "knee"]
        covered = sum(1 for r in knee_rows
                      if any(v.get("hit") is True for k, v in r["by_proxy"].items()
                             if not cands or k in {c["id"] for c in cands}))
        cov_any = sum(1 for r in knee_rows if any(v.get("hit") is True for v in r["by_proxy"].values()))
        # 候选在膝以外的误覆盖：只数候选自己制造的 FP
        extra_fp = {}
        if cands:
            for region in OUT_OF_SCOPE:
                pts = [n["world_position"] for n in neg_pts if n["region"] == region]
                hits = C._catch_hits(pts, cands) if pts else {c["id"]: set() for c in cands}
                u = set()
                for v in hits.values():
                    u |= v
                base_hits = C._catch_hits(pts, base_caps) if pts else {}
                base_u = set()
                for v in base_hits.values():
                    base_u |= v
                extra_fp[region] = len(u - base_u)
        vol = sum(volume_mm3(c) for c in cands)
        cross = None
        if cov.get("side_stats"):
            cross = cov["side_stats"]["hit_by_cross_side"]
        rows[tag] = {
            "candidate_ids": [c["id"] for c in cands],
            "knee_truth_points": len(knee_rows),
            "knee_covered_by_candidate": covered,
            "knee_recall_candidate_only": round(covered / len(knee_rows), 4) if knee_rows else None,
            "knee_covered_by_any": cov_any,
            "knee_recall_total": round(cov_any / len(knee_rows), 4) if knee_rows else None,
            "extra_false_positive_outside_knee": extra_fp,
            "candidate_volume_mm3": round(vol, 1),
            "volume_vs_base_pct": round(vol / base_vol * 100.0, 2) if base_vol else None,
            "cross_side_hits": cross,
            "radius_mm": {c["id"]: round(c["radius_m"] * 1000, 1) for c in cands},
        }

    run("C0_posed_base", [])
    for name, caps in cand["candidates"].items():
        run(name, caps)

    # 需要多大半径才能覆盖这 5 个点：直接量点到候选轴线的距离，避免「再放大一点试试」
    need = []
    ref = cand["candidates"].get("knee_mesh_capsule_p90") or []
    if ref:
        cap = ref[0]
        for p in knee_truth:
            d = C.point_segment_distance_mm(p["world_position"], cap["a"], cap["b"])
            need.append({"sample_id": p["sample_id"], "depth_mm": p["depth_mm"],
                         "dist_to_knee_axis_mm": round(d, 2),
                         "required_radius_mm": round(d, 2),
                         "gap_vs_p90_mm": round(d - cap["radius_m"] * 1000.0, 2)})
    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "knee_points_required_radius": need,
           "pose_binding": posed.get("pose_binding"),
           "candidate_spec_digest": cand.get("candidate_geometry_digest"),
           "base_volume_mm3": round(base_vol, 1),
           "comparison": rows,
           "verdict_rule": ("任何候选只要把膝部 recall 从 0 提上去、同时把 waist/thigh/hip 误覆盖推高，"
                            "就不能算改进；radius 口径敏感性（p50）只用于判断 P90 是否被异常宽顶点抬高"),
           "note": "研究副本，不接求解器、不改基线；正式接入需单独批准"}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("KNEE_EVAL %s base_vol=%.0fmm3" % (a.out, base_vol))
    for tag, r in rows.items():
        print("  %-34s knee=%s total=%s r=%s extraFP=%s vol+%s%% cross=%s" % (
            tag, r["knee_recall_candidate_only"], r["knee_recall_total"], r["radius_mm"],
            r["extra_false_positive_outside_knee"], r["volume_vs_base_pct"], r["cross_side_hits"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
