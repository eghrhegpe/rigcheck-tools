"""skirt_event_metrics.py — 膝部有效事件 Recall 重算（EventTruthAudit P1.3）

分母只用**资格集合**里 ELIGIBLE 的事件；范围外单独计数、不进分母；未分类单独计数、不静默丢弃。
全场景 recall 保留但标 `reference_only`。
Precision 一律 `NOT_ESTABLISHED`（负样本范围尚不具代表性，用户裁决）。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json

SCHEMA = "skirt_event_metrics/1"
SENS = ("5mm", "10mm", "20mm")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--eligibility", required=True)
    ap.add_argument("--event-eval", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    elig = read_json(a.eligibility)
    ev = read_json(a.event_eval)
    status = {e["event_id"]: e["eligibility_status"] for e in elig["events"]}
    eligible = [e for e in elig["events"] if e["eligibility_status"] == "ELIGIBLE"]
    out_of_scope = [e for e in elig["events"] if e["eligibility_status"] == "OUT_OF_SCOPE"]
    unclassified = [e for e in elig["events"] if e["eligibility_status"] == "UNCLASSIFIED"]

    fams = {}
    for name, f in ev["families"].items():
        per = f["per_event"]
        hits_elig = [r for r in per if status.get(r["event_id"]) == "ELIGIBLE" and r["hit_at_declared_tol"]]
        miss_elig = [r for r in per if status.get(r["event_id"]) == "ELIGIBLE" and not r["hit_at_declared_tol"]]
        hits_all = [r for r in per if r["hit_at_declared_tol"]]
        # 容差敏感性（仅膝部有效事件）
        sens = {}
        for k in SENS:
            tol = float(k.replace("mm", ""))
            sens[k] = sum(1 for r in per
                          if status.get(r["event_id"]) == "ELIGIBLE" and r["distance_mm"] <= tol)
        fams[name] = {
            "knee_eligible_events": len(eligible),
            "knee_hits": len(hits_elig),
            "knee_event_recall": round(len(hits_elig) / len(eligible), 4) if eligible else None,
            "knee_miss_event_ids": [r["event_id"] for r in miss_elig],
            "knee_miss_count": len(miss_elig),
            "global_recall_reference_only": f["event_recall"],
            "out_of_scope_events": len(out_of_scope),
            "unclassified_events": len(unclassified),
            "tolerance_sensitivity_knee": sens,
            "per_event_distance_mm": {r["event_id"]: r["distance_mm"] for r in per},
            "precision": "NOT_ESTABLISHED",
            "precision_why": "负样本定义与采样范围尚不具代表性；补片邻域内无负样本，胶囊误命中 3292 条",
        }

    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "measurement": {"tol_mm": ev["tol_mm"], "tol_status": "FROZEN_RESEARCH_PARAM",
                           "tol_not_a_quality_threshold": True},
           "eligibility": {"rule_revision": elig["rule_revision"], "knee_band_mm": elig["knee_band_mm"],
                           "counts": elig["counts"], "rule_independent_of_proxy": True},
           "families": fams,
           "note": ("膝部事件 Recall = 命中且 ELIGIBLE / 全部 ELIGIBLE；"
                    "范围外与未分类单列；全场景 recall 仅参考，不用于评价膝带局部代理")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("EVENT_METRICS %s eligible=%d out=%d unclassified=%d" % (
        a.out, len(eligible), len(out_of_scope), len(unclassified)))
    for n, f in fams.items():
        print("  %-22s knee=%d/%d recall=%s miss=%d sens=%s" % (
            n, f["knee_hits"], f["knee_eligible_events"], f["knee_event_recall"],
            f["knee_miss_count"], f["tolerance_sensitivity_knee"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
