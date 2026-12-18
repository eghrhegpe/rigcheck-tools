"""skirt_proxy_remeasure.py — 姿态身份修正后的重算与证据装配（第十三轮 P0.2–P0.5）

一次吃四份输入，产出**一份可审计的测量证据**，而不是再散落一堆数字：

  rest_spec   ：冻结的静置代理（身份基线，半径来源）
  posed_spec  ：同一 spec 的当前帧端点（skirt_proxy_pose_capsules 产出）
  truth       ：真值集合（其 pose 必须与 posed_spec 的 pose_binding 一致，否则拒绝）
  negatives    ：负样本集合（可选）

硬约束（用户裁决）：

  · 姿态不一致直接抛 POSE_IDENTITY_MISMATCH，不做「近似匹配」；
  · 半径不同则抛 RADIUS_CHANGED——本轮只许改轴线；
  · 旧结果标 INVALID_POSE_MISMATCH + superseded_by，不删不改数值；
  · Precision 不再用 waist 主导的混合分母冒充整体，按代理作用域分区报告，
    waist 单列 over-coverage 并明确「不属于肢体代理精度」。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import hashlib
import json

import skirt_proxy_coverage as C

SCHEMA = "skirt_proxy_coverage/3"
VALIDITY_SCHEMA = "skirt_measurement_validity/1"

# 代理作用域：一个肢体胶囊对它管不到的区域没有「精度」可言
PROXY_SCOPE = {"thigh": ("hip", "thigh"), "shin": ("thigh", "knee")}


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _check_pose(truth, posed):
    pb = posed.get("pose_binding") or {}
    tp = truth.get("pose") or {}
    if not pb:
        raise ValueError("POSE_IDENTITY_MISSING")
    if int(pb.get("frame", -1)) != int(truth.get("frame", -2)):
        raise ValueError("POSE_IDENTITY_MISMATCH:frame")
    if pb.get("driver_bone") != tp.get("bone"):
        raise ValueError("POSE_IDENTITY_MISMATCH:bone")
    if abs(float(pb.get("angle_deg", -1)) - float(tp.get("angle_deg", -2))) > 1e-6:
        raise ValueError("POSE_IDENTITY_MISMATCH:angle")
    if pb.get("axis") != tp.get("axis"):
        raise ValueError("POSE_IDENTITY_MISMATCH:axis")
    return pb


def _check_radius(rest, posed):
    r = {c["id"]: c["radius_m"] for c in rest["proxies"] if c["type"] == "capsule"}
    p = {c["id"]: c["radius_m"] for c in posed["proxies"] if c["type"] == "capsule"}
    if r != p:
        raise ValueError("RADIUS_CHANGED:本轮只允许更新轴线端点")
    return r


def scoped_precision(cov, negatives, caps):
    """按代理作用域重算 Precision；waist 不进肢体代理分母。"""
    out = {}
    neg_all = [n for n in negatives.get("points", []) if n.get("validity", "VALID") == "VALID"]
    for c in caps:
        scope = PROXY_SCOPE.get(c.get("segment"), ("thigh", "knee", "hip"))
        tp = sum(v.get(c["id"], {}).get(C.HIT, 0) for r, v in cov["matrix"].items() if r in scope)
        negs = [n["world_position"] for n in neg_all if n["region"] in scope]
        fp = len(C._catch_hits(negs, [c])[c["id"]]) if negs else 0
        waist = [n["world_position"] for n in neg_all if n["region"] == "waist"]
        fp_w = len(C._catch_hits(waist, [c])[c["id"]]) if waist else 0
        out[c["id"]] = {
            "scope_regions": list(scope),
            "tp": tp, "fp": fp, "negatives_in_scope": len(negs),
            "precision_scoped": round(tp / (tp + fp), 4) if (tp + fp) else None,
            "precision_status": "COMPUTED" if (tp + fp) else "NO_NEGATIVE_IN_SCOPE",
            "waist_hits_outside_scope": fp_w,
            "waist_overcoverage_note": "腰部命中单列，不属于肢体代理精度；若要判它，需要腰部专职代理",
        }
    return out


def knee_gap(cov, truth):
    rows = []
    for rec in cov["per_point"]:
        if rec["region"] != "knee":
            continue
        best = min((v["signed_mm"], pid) for pid, v in rec["by_proxy"].items()
                   if v.get("signed_mm") is not None)
        rows.append({"sample_id": rec["sample_id"], "depth_mm": rec["depth_mm"],
                     "nearest_proxy": best[1], "nearest_signed_mm": best[0],
                     "covered": best[0] <= 0})
    return {"points": len(rows), "covered": sum(1 for r in rows if r["covered"]),
            "miss": sum(1 for r in rows if not r["covered"]),
            "gap_mm_range": ([min(r["nearest_signed_mm"] for r in rows),
                              max(r["nearest_signed_mm"] for r in rows)] if rows else None),
            "rows": rows}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rest-spec", required=True)
    ap.add_argument("--posed-spec", required=True)
    ap.add_argument("--truth", required=True)
    ap.add_argument("--negatives", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--driver-side", default=None)
    ap.add_argument("--supersedes", default="baselines/skirt_proxy_coverage_card2_flex50L_f30.json")
    a = ap.parse_args(argv)
    rest = read_json(a.rest_spec)
    posed = read_json(a.posed_spec)
    truth = read_json(a.truth)
    neg = read_json(a.negatives) if a.negatives else None

    pb = _check_pose(truth, posed)
    radius = _check_radius(rest, posed)

    old = C.evaluate(truth, rest, negatives=neg, driver_side=a.driver_side)
    new = C.evaluate(truth, posed, negatives=neg, driver_side=a.driver_side)
    caps = [c for c in posed["proxies"] if c["type"] == "capsule"]

    doc = {
        "schema": SCHEMA,
        "decision": "posed_proxy_remeasurement",
        "pose_binding": pb,
        "identity": {
            "pose_frame_id": pb["pose_frame_id"],
            "pose_transform_digest": pb["pose_transform_digest"],
            "proxy_geometry_digest": pb["proxy_geometry_digest"],
            "proxy_radius_revision": pb["proxy_radius_revision"],
            "radius_mm": {k: round(v * 1000, 3) for k, v in radius.items()},
            "truth_set_digest": digest(truth.get("points")),
            "negative_set_digest": digest((neg or {}).get("points")) if neg else None,
            "rest_spec_digest": digest(rest.get("proxies")),
            "measurement_version": C.__dict__.get("MEASUREMENT_VERSION", "skirt_pen_core.depths/vertex-normal/v1"),
            "coordinate_frame": "blender-scene-world/+Z-up/meters",
        },
        "invalidated": {
            "artifact": a.supersedes,
            "measurement_validity": "INVALID_POSE_MISMATCH",
            "invalid_reason": "TRUTH_PROXY_POSE_MISMATCH",
            "superseded_by": "posed_proxy_remeasurement",
            "note": "失效的是这批数字作为代理形状证据的资格，不是脚本没产出过它们；原文件不改写",
        },
        "rest_baseline_recall_by_region": old["recall_by_region"],
        "rest_baseline_precision_by_region": old["precision_by_region"],
        "posed": {
            "matrix": new["matrix"],
            "recall_by_region": new["recall_by_region"],
            "precision_by_region": new["precision_by_region"],
            "side_stats": new["side_stats"],
            "uncovered": [{"sample_id": r["sample_id"], "region": r["region"], "depth_mm": r["depth_mm"],
                           "by_proxy": {k: v for k, v in r["by_proxy"].items() if v.get("class") == C.MISS}}
                          for r in new["per_point"]
                          if not any(v.get("hit") is True for v in r["by_proxy"].values())],
        },
        "scoped_precision": scoped_precision(new, neg, caps) if neg else None,
        "knee_gap_posed": knee_gap(new, truth),
        "truth_points": new["truth"]["points"],
        "separation_note": new["separation_note"],
        "status": {
            "proxy_shape": "UNJUDGED", "knee_coverage": "OPEN",
            "pen_gate_thresholds": None, "overall": "INSUFFICIENT_EVIDENCE",
            "knee_proxy_research": "APPROVED_RESEARCH_ONLY", "knee_proxy_integration": "NOT_APPROVED",
        },
    }
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)

    def flat(d):
        return {("%s/%s" % (r, p)): (None if v is None else round(v, 3))
                for r, row in d.items() for p, v in row.items()}
    print("REMEASURE %s" % a.out)
    print("  pose=%s geom=%s radius_rev=%s" % (pb["pose_transform_digest"],
                                               pb["proxy_geometry_digest"], pb["proxy_radius_revision"]))
    print("  rest_recall=%s" % flat(old["recall_by_region"]))
    print("  posed_recall=%s" % flat(new["recall_by_region"]))
    print("  uncovered=%d knee_gap=%s" % (len(doc["posed"]["uncovered"]),
                                          {k: doc["knee_gap_posed"][k] for k in ("points", "covered", "gap_mm_range")}))
    if doc["scoped_precision"]:
        print("  scoped_precision=%s" % {k: v["precision_scoped"] for k, v in doc["scoped_precision"].items()})
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
