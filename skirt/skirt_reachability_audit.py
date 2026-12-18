"""skirt_reachability_audit.py — 负样本资格按可达域重分配（P0.2）

只改资格，不改几何、不重跑三家族质量排序：本轮交付的是**分母定义**，不是新的误覆盖率结论。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import sys

SCHEMA = "skirt_reachability_audit/1"
REGIONS = ("waist", "hip", "thigh", "knee")
CELL = 25.0


def cell_of(p):
    return (int(round(p[0] * 1000.0 / CELL)), int(round(p[1] * 1000.0 / CELL)),
            int(round(p[2] * 1000.0 / CELL)))


def classify(sample, concrete, ring):
    st = sample["eligibility_status"]
    if st != "CONFIRMED_NEGATIVE":
        return st
    c = cell_of(sample["world_position"])
    if c in concrete:
        return "REACHABLE_CONFIRMED_NEGATIVE"
    if c in ring:
        return "REACHABILITY_UNKNOWN"
    return "UNREACHABLE"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--negatives", required=True)
    ap.add_argument("--reachability", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    neg = read_json(a.negatives)
    rch = read_json(a.reachability)
    if rch.get("status") != "FROZEN":
        raise SystemExit("可达域未冻结")
    concrete = set(tuple(c) for c in rch["concrete"])
    ring = set(tuple(c) for c in rch["ring"])

    rows, tally = [], {}
    for s in neg["samples"]:
        st = classify(s, concrete, ring)
        tally[st] = tally.get(st, 0) + 1
        rows.append({"sample_id": s["sample_id"], "world_position": s["world_position"],
                     "anatomical_region": s["anatomical_region"],
                     "anatomical_side": s["anatomical_side"], "pose_id": s["pose_id"],
                     "reach_cell": list(cell_of(s["world_position"])),
                     "eligibility_status": st, "prior_status": s["eligibility_status"],
                     "area_mm2": s["area_mm2"]})

    by_region = {r: {k: 0 for k in ("REACHABLE_CONFIRMED_NEGATIVE", "REACHABILITY_UNKNOWN",
                                    "UNREACHABLE", "NEAR_SURFACE_UNCERTAIN", "CONFIRMED_POSITIVE")}
                 for r in REGIONS}
    by_side = {}
    for r in rows:
        by_region[r["anatomical_region"]][r["eligibility_status"]] += 1
        d = by_side.setdefault(r["anatomical_side"], {})
        d[r["eligibility_status"]] = d.get(r["eligibility_status"], 0) + 1

    total = len(rows)
    doc = {"schema": SCHEMA, "readonly": True, "status": "FROZEN",
           "decision": "RESEARCH_ONLY",
           "why": "可达域只覆盖本资产声明包络；跨资产未运行，故仍不能产出可比较的误覆盖率",
           "reachability_revision": rch["rule_revision"],
           "negatives_source": a.negatives,
           "prior_rule_revision": neg["rule_revision"],
           "counts": tally,
           "denominator": {"primary": tally.get("REACHABLE_CONFIRMED_NEGATIVE", 0),
                           "excluded": {k: v for k, v in tally.items()
                                        if k != "REACHABLE_CONFIRMED_NEGATIVE"},
                           "unknown_rate": round((tally.get("REACHABILITY_UNKNOWN", 0)
                                                  + tally.get("NEAR_SURFACE_UNCERTAIN", 0))
                                                 / max(total, 1), 4)},
           "by_region": by_region, "by_side": by_side, "total_samples": total,
           "cross_pose": {"holdout": rch["holdout_check"],
                          "observed_inside": {rch["observed_occupancy"]["pose"]["bone"]:
                                              rch["observed_occupancy"]["cells_not_in_reachability"]}},
           "cross_asset": {"status": "NOT_RUN",
                           "reason": "card3 与 card1 字节相同（非独立资产）；card1 驱动/姿态身份未单独冻结，"
                                     "混入汇总会把资产差异和驱动差异绑在一起",
                           "resume_condition": "至少两件几何不同且各自姿态身份冻结的资产"},
           "samples": rows,
           "note": "本轮只重分配资格，不重跑三家族误覆盖率；不据此选代理"}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("REACH_AUDIT %s total=%d" % (a.out, total))
    print("  counts", tally)
    print("  by_region", {r: v["REACHABLE_CONFIRMED_NEGATIVE"] for r, v in by_region.items()},
          "unreachable", {r: v["UNREACHABLE"] for r, v in by_region.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
