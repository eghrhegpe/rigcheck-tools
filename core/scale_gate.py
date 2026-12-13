"""面积统计门槛：把「蝶形报警」按面面积分成质量报警与微面观察两组。

这不是质量判据，是**统计校准**。4 mm² 只表示「在当前资产精度（obj 量化 0.49 mm）
下，低于这个面积的面，其法线读数主要由量化误差决定」，不代表这些面没有几何问题。

三条硬规则：
  · 原始读数全部保留（raw 永不删），过滤只发生在派生视图
  · 门槛值必须带 basis 与来源，避免被当成普适标准抄走
  · 低于门槛的面单独计数，不消失、不静默
"""
from __future__ import annotations

import numpy as np

AREA_THRESHOLD_MM2 = 4.0
THRESHOLD_BASIS = "EMPIRICAL_CALIBRATION"
THRESHOLD_SOURCE = "obj 量化步长 0.49 mm；≤10 mm² 桶的 ≥90° 密度比 ≥100 mm² 高三数量级"


def split_by_area(areas_mm2, flags=None, threshold=AREA_THRESHOLD_MM2):
    """→ dict：raw 全量、qualified（≥门槛）、micro（<门槛）三组视图。

    flags 为空时只做面积分组；给了布尔数组时同时给各组的真值计数。
    """
    a = np.asarray(areas_mm2, dtype=float)
    big = a >= threshold
    out = {
        "threshold_mm2": float(threshold),
        "threshold_basis": THRESHOLD_BASIS,
        "threshold_source": THRESHOLD_SOURCE,
        "raw_total": int(a.size),
        "raw_geometry_findings_preserved": True,
        "qualified_total": int(big.sum()),
        "micro_total": int((~big).sum()),
        "micro_area_sum_mm2": round(float(a[~big].sum()), 3),
        "qualified_area_sum_mm2": round(float(a[big].sum()), 3),
    }
    if flags is not None:
        f = np.asarray(flags, dtype=bool)
        out.update({
            "qualified_flagged": int((f & big).sum()),
            "micro_flagged": int((f & ~big).sum()),
            "filtered_from_alerts": int((f & ~big).sum()),
        })
    return out
