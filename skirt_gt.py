# -*- coding: utf-8 -*-
"""skirt_gt.py — GT 复量的判词层（吃腿率/覆盖率/腿吃裙率/IoU）。

只做「读数 → 判词」，阈值在 criteria/skirt_gt.json。Blender 端
（skirt_gt_merged.py）只负责量，输出 score/penalties 便于两套参数对照。
"""
from __future__ import annotations

import os
from pathlib import Path

import criteria as C

CRIT_PATH = Path(os.environ.get("SKIRT_GT_CRITERIA")
                 or Path(__file__).resolve().parent / "criteria" / "skirt_gt.json")
_CACHE: dict = {}


def crit(path=None) -> C.Criteria:
    key = str(path or CRIT_PATH)
    if key not in _CACHE:
        _CACHE[key] = C.load(key)
    return _CACHE[key]


def judge(eat_legs: float, coverage: float, leg_eat_skirt: float, iou: float,
          criterion=None, crit_path=None) -> dict:
    c = criterion or crit(crit_path)
    m = {"eat_legs": float(eat_legs), "coverage": float(coverage),
         "leg_eat_skirt": float(leg_eat_skirt), "iou": float(iou)}
    ev = C.evaluate(c, m)
    if ev["blocking"] or ev["missing"]:
        level = "FAIL"
    else:
        level = "PASS" if ev["score"] >= c.pass_score else "WARN"
    return {"level": level, "score": ev["score"],
            "penalty": round(max(0.0, 100.0 - ev["score"]), 2),
            "blocking": ev["blocking"], "missing": ev["missing"], "rows": ev["rows"],
            "criteria_hash": C.fingerprint(c), "measured": m}
