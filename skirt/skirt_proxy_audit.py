"""skirt_proxy_audit.py — ProxyShapeAudit（第十三轮，只读）

产出三块证据，**不产生任何候选半径、不改代理几何**：

  miss_audit      每个真值点（重点：未覆盖的膝部点）到各胶囊的轴线距离、端点距离、
                  表面有符号距离、代理解剖侧、最近代理 id
  radius_audit    透传 `skirt_proxy_radius_audit` 的分布结果（P50/P75/P90/P95 与参与顶点）
  negative_audit  负样本的区域分布、密度参照、以及被代理判 HIT 的 FP 身份（样本 id 列表）

    python3 skirt/skirt_proxy_audit.py --truth gt.json --spec spec.json \
        --negatives neg.json --radius radius.json --out shape_audit.json
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import argparse
import json

import skirt_proxy_coverage as PC

SCHEMA = "skirt_proxy_shape_audit/1"


def _caps(spec):
    return [c for c in spec.get("proxies", []) if c["type"] == "capsule"]


def miss_audit(truth, spec):
    caps = _caps(spec)
    rows = []
    for p in truth.get("points", []):
        pos = PC._vec(p["world_position"])
        best = None
        per = {}
        for c in caps:
            dist = PC.point_segment_distance_mm(pos, PC._vec(c["a"]), PC._vec(c["b"]))
            radius_mm = float(c["radius_m"]) * 1000.0
            signed = dist - radius_mm
            da = PC.point_segment_distance_mm(pos, PC._vec(c["a"]), PC._vec(c["a"]))
            db = PC.point_segment_distance_mm(pos, PC._vec(c["b"]), PC._vec(c["b"]))
            per[c["id"]] = {"axis_mm": round(dist, 2), "surface_signed_mm": round(signed, 2),
                            "endpoint_a_mm": round(da, 2), "endpoint_b_mm": round(db, 2),
                            "proxy_side": c.get("anatomical_side"),
                            "hit": signed <= float(c.get("tol_mm", 0.0))}
            if best is None or signed < best[1]:
                best = (c["id"], signed)
        rows.append({"sample_id": p["sample_id"], "region": p["region"],
                     "depth_mm": p["depth_mm"], "by_proxy": per,
                     "nearest_proxy": best[0] if best else None,
                     "nearest_signed_mm": round(best[1], 2) if best else None,
                     "covered_by_any": any(v["hit"] for v in per.values())})
    return rows


def negative_audit(negatives, spec, coverage):
    caps = _caps(spec)
    rules = (negatives or {}).get("rules")
    by_region = {}
    for n in (negatives or {}).get("points", []):
        r = by_region.setdefault(n["region"], {"count": 0})
        r["count"] += 1
    # FP：被代理判 HIT 的负样本——逐点复算（与 coverage 的 Precision 同口径）
    fp = {}
    if negatives is not None:
        for region, pts in _group_region(negatives).items():
            for c in caps:
                hits = [pt for pt in pts
                        if PC.capsule_query(PC._vec(pt["world_position"]), c)[0] == PC.HIT]
                if hits:
                    fp.setdefault(region, {})[c["id"]] = {
                        "fp": len(hits),
                        "examples": [h["sample_id"] for h in hits[:5]],
                    }
    return {"rules": rules, "counts_by_region": by_region,
            "fp_by_region": fp,
            "precision_ref": (coverage or {}).get("precision_by_region"),
            "density_note": ("负样本密度参照 = 各区域负样本数 / 该区域真值点数；"
                             "密度本身不参与 Precision 公式，只用于判断区域间是否失衡")}


def _group_region(negatives):
    out = {}
    for n in negatives.get("points", []):
        out.setdefault(n["region"], []).append(n)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--negatives", default=None)
    ap.add_argument("--radius", default=None)
    ap.add_argument("--coverage", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    truth = read_json(a.truth)
    spec = read_json(a.spec)
    neg = read_json(a.negatives) if a.negatives else None
    rad = read_json(a.radius) if a.radius else None
    cov = read_json(a.coverage) if a.coverage else None

    doc = {"schema": SCHEMA,
           "readonly": True,
           "note": "只读形状诊断：不含 candidate_radius，不修改 spec；用于区分『形状错』与『构造规则/负样本定义错』",
           "miss_audit": miss_audit(truth, spec),
           "radius_audit": rad,
           "negative_audit": negative_audit(neg, spec, cov),
           "proxies": [{"proxy_id": c["id"], "anatomical_side": c.get("anatomical_side"),
                        "baseline_radius_mm": round(float(c["radius_m"]) * 1000, 2),
                        "proxy_source": c.get("proxy_source"),
                        "proxy_driver_bone": c.get("proxy_driver_bone"),
                        "radius_method": c.get("proxy_radius_method"),
                        "candidate_radius_mm": None} for c in _caps(spec)]}
    uncovered = [r for r in doc["miss_audit"] if not r["covered_by_any"]]
    doc["summary"] = {"truth_points": len(doc["miss_audit"]),
                      "uncovered": len(uncovered),
                      "uncovered_by_region": _counts(uncovered),
                      "uncovered_nearest": _nearest(uncovered)}
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    print("SHAPEAUDIT %s points=%d uncovered=%d %s" % (
        a.out, doc["summary"]["truth_points"], doc["summary"]["uncovered"],
        doc["summary"]["uncovered_by_region"]))
    return 0


def _counts(rows):
    out = {}
    for r in rows:
        out[r["region"]] = out.get(r["region"], 0) + 1
    return out


def _nearest(rows):
    out = {}
    for r in rows:
        pid = r["nearest_proxy"] or "none"
        out[pid] = out.get(pid, 0) + 1
    return out


if __name__ == "__main__":
    raise SystemExit(main())