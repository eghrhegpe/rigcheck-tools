#!/usr/bin/env python3
"""汇总 results.csv：按路线给中位 / p10 / p90 读数，写 summary.json 与 summary.md。"""
import csv
import json
import os
import statistics

ROOT = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/C"
MEAS = os.path.join(ROOT, "measurements")

METRICS = [
    "face_reuse_frac", "area_weighted_reuse", "texel_valid_hit",
    "seam_preserved_frac", "seam_destroyed_frac", "seam_added_frac",
    "cross_chart_frac", "uncovered", "charts", "flipped_faces",
    "out_canvas", "covered_frac", "overlap_frac", "dev_rms",
    "defect_area_frac", "reuse_dev_texel_median",
]
ROUTES = ["R1", "R2", "R3", "R4", "R5"]


def pct(vals, q):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def main():
    rows = list(csv.DictReader(open(os.path.join(MEAS, "results.csv"), encoding="utf-8")))
    for r in rows:
        for k, v in list(r.items()):
            try:
                r[k] = float(v) if v not in ("", None) else None
            except (TypeError, ValueError):
                pass

    summary = {}
    for route in ROUTES:
        sub = [r for r in rows if r["route"] == route]
        if not sub:
            continue
        entry = {"n": len(sub)}
        for m in METRICS:
            vals = [r[m] for r in sub if r[m] is not None]
            if not vals:
                entry[m] = None
                continue
            entry[m] = dict(
                median=round(statistics.median(vals), 4),
                p10=round(pct(vals, 0.10), 4),
                p90=round(pct(vals, 0.90), 4),
            )
        summary[route] = entry

    json.dump(summary, open(os.path.join(MEAS, "summary.json"), "w"), ensure_ascii=False, indent=1)

    def g(e, m, k="median"):
        x = e.get(m)
        return "-" if x is None else x[k]

    lines = ["| 路线 | n | 面复用中位 | 面积加权复用 | texel 命中 | 缝保留 | 缝破坏 | 缝新增 | 跨缝面 | charts | 翻转面 | 覆盖 | 重叠 | 缺陷面积 | 几何 RMS |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for route in ROUTES:
        e = summary.get(route)
        if not e:
            continue
        lines.append("| %s | %d | %.3f | %.3f | %.3f | %s | %s | %.3f | %.3f | %.0f | %.1f | %.3f | %.3f | %.3f | %.4f |" % (
            route, e["n"], g(e, "face_reuse_frac"), g(e, "area_weighted_reuse"),
            g(e, "texel_valid_hit"),
            ("N/A" if e["seam_preserved_frac"] is None else "%.3f" % g(e, "seam_preserved_frac")),
            ("N/A" if e["seam_destroyed_frac"] is None else "%.3f" % g(e, "seam_destroyed_frac")),
            g(e, "seam_added_frac"), g(e, "cross_chart_frac"),
            g(e, "charts"), g(e, "flipped_faces"), g(e, "covered_frac"),
            g(e, "overlap_frac"), g(e, "defect_area_frac"), g(e, "dev_rms")))
    open(os.path.join(MEAS, "summary.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("WROTE summary.json / summary.md")


if __name__ == "__main__":
    main()
