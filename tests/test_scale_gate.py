"""面积门槛的负控：原始读数不许被删、门槛带来源、分组互斥且并集等于全量。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

from core import scale_gate as S

FAIL = []


def ck(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + extra if extra else ""))
    if not cond:
        FAIL.append(name)


areas = np.array([0.17, 0.9, 1.5, 3.9, 4.0, 10.0, 120.0, 1303.6])
flags = np.array([1, 1, 1, 1, 1, 0, 0, 0], bool)

r = S.split_by_area(areas, flags)
ck("raw_total 不因过滤减少", r["raw_total"] == 8, str(r["raw_total"]))
ck("raw 保留声明", r["raw_geometry_findings_preserved"] is True)
ck("分组并集等于全量", r["qualified_total"] + r["micro_total"] == r["raw_total"])
ck("门槛含等号：4.0 归入 qualified", r["qualified_total"] == 4, str(r["qualified_total"]))
ck("micro 计数", r["micro_total"] == 4, str(r["micro_total"]))
ck("qualified_flagged 只数 ≥门槛", r["qualified_flagged"] == 1, str(r["qualified_flagged"]))
ck("filtered_from_alerts = micro 里的 flag", r["filtered_from_alerts"] == 4, str(r["filtered_from_alerts"]))
ck("门槛带 basis", r["threshold_basis"] == "EMPIRICAL_CALIBRATION")
ck("门槛带来源", bool(r["threshold_source"]))
ck("面积和分组之和等于总和", abs(r["qualified_area_sum_mm2"] + r["micro_area_sum_mm2"]
                              - float(areas.sum())) < 1e-6)

# 空输入不炸
e = S.split_by_area(np.zeros(0), np.zeros(0, bool))
ck("空输入安全", e["raw_total"] == 0 and e["qualified_total"] == 0)

# 不给 flags 时不出 flagged 字段
r2 = S.split_by_area(areas)
ck("无 flags 时不算 flagged", "qualified_flagged" not in r2)

print()
print("FAILED:", FAIL if FAIL else "无")
raise SystemExit(1 if FAIL else 0)
