"""skirt_event_eval.py — 事件级真值上的三家族对照（第十三轮 P0.3，RESEARCH ONLY）

同一套事件真值、同一坐标系、同一帧、同一容差规则，比较：
  posed thigh/shin 胶囊（spec 冻结半径） / knee_band_patch / knee_band_simplified

指标分列，不合成：
  event_recall / event_miss_count / event_false_positive_count / event_precision
  deep_penetration_count（独立）/ deep_recall（无能力时 UNSUPPORTED_CAPABILITY）

Precision 规则：预测命中为 0 时分母无效 → None，不许用「零 FP」伪造高精度。
容差：TOL 为声明值；另附 5/10/20 mm 敏感性，保留原始距离，不挑最好看的那个当正式值。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json

import numpy as np

import skirt_proxy_coverage as C
import skirt_mesh_proxy_eval as M

SCHEMA = "skirt_event_eval/1"
TOL_MM = 10.0
SENSITIVITY = (5.0, 10.0, 20.0)
REGIONS = ("waist", "thigh", "knee", "hip")


def capsule_signed(p_mm, cap):
    p = [p_mm[0] / 1000.0, p_mm[1] / 1000.0, p_mm[2] / 1000.0]
    d = C.point_segment_distance_mm(p, cap["a"], cap["b"])
    return d - cap["radius_m"] * 1000.0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True)
    ap.add_argument("--pose-spec", required=True)
    ap.add_argument("--mesh-candidates", required=True)
    ap.add_argument("--negatives", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    ev = read_json(a.events)
    spec = read_json(a.pose_spec)
    cand = read_json(a.mesh_candidates)
    neg = read_json(a.negatives)
    caps = [c for c in spec["proxies"] if c["type"] == "capsule"]
    events = ev["points"]
    P = np.array([e["crossing_position"] for e in events], dtype=float) * 1000.0 if events else np.zeros((0, 3))
    neg_pts = [n for n in neg["points"] if n.get("validity", "VALID") == "VALID"]

    families = {}
    # 胶囊家族
    if len(P):
        d_cap = np.array([min(capsule_signed(p, c) for c in caps) for p in P])
        d_cap = np.minimum(d_cap, np.inf)
    else:
        d_cap = np.zeros(0)
    families["posed_capsules"] = {"distances": d_cap}

    for name, c in cand["candidates"].items():
        V, F = M.load_mesh(c)
        d = M.nearest(V, F, P) if len(P) else np.zeros(0)
        families[name] = {"distances": d, "mesh": (V, F)}

    out = {}
    for name, fam in families.items():
        d = fam["distances"]
        per_event = []
        for e, dist in zip(events, d):
            per_event.append({"event_id": e["event_id"], "region": e["anatomical_region"],
                              "crossing_depth_mm": e["crossing_depth_mm"],
                              "distance_mm": round(float(dist), 3),
                              "hit_at_declared_tol": bool(dist <= TOL_MM)})
        hits = int((d <= TOL_MM).sum()) if len(d) else 0
        # 负样本 FP：与事件同一容差规则
        fp, denom = {}, {}
        for region in REGIONS:
            rp = [n["world_position"] for n in neg_pts if n["region"] == region]
            if not rp:
                fp[region] = None
                continue
            if name == "posed_capsules":
                Pn = np.array(rp, dtype=float) * 1000.0
                dn = np.array([min(capsule_signed(p, c) for c in caps) for p in Pn])
            else:
                V, F = fam["mesh"]
                Pn = np.array(rp, dtype=float) * 1000.0
                dn = M.nearest(V, F, Pn)
            fp[region] = {"hits": int((dn <= TOL_MM).sum()), "negatives": len(rp)}
            denom[region] = True
        sens = {}
        for tol in SENSITIVITY:
            sens["%gmm" % tol] = int((d <= tol).sum()) if len(d) else 0
        out[name] = {
            "event_count": len(events),
            "event_hits": hits,
            "event_recall": round(hits / len(events), 4) if events else None,
            "event_miss_count": len(events) - hits,
            "event_false_positive_by_region": fp,
            "event_precision": (round(hits / (hits + sum(v["hits"] for v in fp.values() if v)), 4)
                                if (hits + sum(v["hits"] for v in fp.values() if v)) else None),
            "event_precision_status": ("COMPUTED" if (hits or any(v and v["hits"] for v in fp.values()))
                                       else "NO_PREDICTED_HIT"),
            "tolerance_sensitivity_hits": sens,
            "per_event": per_event,
            "deep_penetration_count": ev["event_count"] and len(ev.get("source_deep_samples") or []),
            "deep_recall": "UNSUPPORTED_CAPABILITY",
        }

    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "tol_mm": TOL_MM, "tol_declared_not_fitted": True,
           "events": {"source": a.events, "count": len(events),
                      "algorithm_revision": ev["algorithm_revision"],
                      "pose": ev["pose"]},
           "truth_note": ("事件位置是边与人体三角面的真实交点；深埋顶点只经 source_sample_ids 关联，"
                          "不作为事件坐标"),
           "families": out,
           "production_integration": "NOT_APPROVED"}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("EVENT_EVAL %s events=%d" % (a.out, len(events)))
    for name, r in out.items():
        print("  %-22s recall=%s miss=%s precision=%s(%s) sens=%s" % (
            name, r["event_recall"], r["event_miss_count"], r["event_precision"],
            r["event_precision_status"], r["tolerance_sensitivity_hits"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
