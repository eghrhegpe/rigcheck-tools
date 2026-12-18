"""skirt_truth_semantics_report.py — 真值语义分类报告（第十三轮 P0，只读）

把逐点审计合成一份可用于裁决的报告，**不改正式 Recall 口径**：

  · 分类前后分母对照（surface / deep / both / unclassified）；
  · 双轨 Recall：surface 轨用 posed 胶囊覆盖结果重算；deep 轨返回 UNSUPPORTED_CAPABILITY
    （当前代理只声明表面覆盖能力，不给它伪造深埋 Recall，也不记 0）；
  · DEEP_MM 敏感性（20/30/50）——阈值是声明常量，敏感性只是让裁决者看见它有多敏感。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json

import skirt_truth_tags as T

SCHEMA = "skirt_truth_semantics_report/1"
SENSITIVITY = (20.0, 30.0, 50.0)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", required=True)
    ap.add_argument("--coverage", required=True, help="posed 重算证据（含 per_point 或 posed.matrix）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    audit = read_json(a.audit)
    cov = read_json(a.coverage)

    per = {r["sample_id"]: r for r in cov.get("per_point") or cov["posed"].get("per_point", [])}
    if not per:
        raise ValueError("覆盖率证据里没有 per_point，无法判断命中")

    def hit(sample_id):
        rec = per.get(sample_id)
        if rec is None:
            return None
        return any(v.get("hit") is True for v in rec["by_proxy"].values())

    denom = T.denominators(audit["points"])
    rows = []
    for r in denom["rows"]:
        h = hit(r["sample_id"])
        rows.append(dict(r, covered=h,
                         counts_in_surface=bool(r["truth_tags"]["surface_crossing"] is True),
                         counts_in_deep=bool(r["truth_tags"]["deep_interior"] is True)))

    surf = [r for r in rows if r["counts_in_surface"]]
    deep = [r for r in rows if r["counts_in_deep"]]
    tp_s = sum(1 for r in surf if r["covered"] is True)
    tp_d = sum(1 for r in deep if r["covered"] is True)

    sens = {}
    for mm in SENSITIVITY:
        d = T.denominators(audit["points"], deep_mm=mm)
        sens["%gmm" % mm] = {"deep_interior_denominator": d["deep_interior_denominator"],
                             "both": d["both"], "deep_only": d["deep_only"]}

    doc = {
        "schema": SCHEMA, "readonly": True,
        "region": audit.get("region"),
        "truth_identity": {"points": len(rows),
                           "source": "audit 逐点复核，未重采样、未移动点",
                           "depth_consistency_mm": (audit.get("depth_consistency") or {}).get("max_abs_delta_mm")},
        "denominators": {k: denom[k] for k in ("all_points", "surface_crossing_denominator",
                                                "deep_interior_denominator", "both", "surface_only",
                                                "deep_only", "unclassified",
                                                "unclassified_never_in_denominator")},
        "recall_surface": (round(tp_s / len(surf), 4) if surf else None),
        "recall_surface_detail": {"tp": tp_s, "fn": len(surf) - tp_s, "denominator": len(surf)},
        "recall_deep": "UNSUPPORTED_CAPABILITY",
        "recall_deep_why": ("当前代理只声明表面覆盖查询能力，深埋检测没有对应代理/判据；"
                            "记 0 会伪造缺陷，记 1 会伪造能力，因此返回 UNSUPPORTED_CAPABILITY"),
        "deep_interior_count": len(deep),
        "deep_interior_max_depth_mm": max((r["inside_depth_mm"] for r in deep), default=None),
        "sensitivity_deep_mm": sens,
        "rows": rows,
        "formal_recall_untouched": True,
        "note": ("本报告只给分母对照与分类证据，不改变正式 Recall 口径；"
                 "分类变更需人工审查后另行冻结"),
    }
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("TRUTH_REPORT %s points=%d surface=%d deep=%d both=%d unclassified=%d" % (
        a.out, len(rows), doc["denominators"]["surface_crossing_denominator"],
        doc["denominators"]["deep_interior_denominator"], doc["denominators"]["both"],
        doc["denominators"]["unclassified"]))
    print("  recall_surface=%s deep=%s" % (doc["recall_surface"], doc["recall_deep"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
