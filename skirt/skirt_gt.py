# -*- coding: utf-8 -*-
"""skirt_gt.py — GT 复量的判词层（吃腿率/覆盖率/腿吃裙率/IoU）。

只做「读数 → 判词」，阈值在 criteria/skirt_gt.json。Blender 端
（skirt_gt_merged.py）只负责量，输出 score/penalties 便于两套参数对照。
"""
from __future__ import annotations

import os
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
from infrastructure.registry import criteria as C

CRIT_PATH = Path(os.environ.get("SKIRT_GT_CRITERIA")
                 or Path(__file__).resolve().parent.parent / "criteria" / "skirt_gt.json")
_CACHE: dict = {}


def crit(path=None) -> C.Criteria:
    # 缓存口径只有一份实现（2026-12-14）：criteria.load_cached（mtime+size 作 key）
    return C.load_cached(path or CRIT_PATH, _CACHE)


CLAIM_PATH = Path(os.environ.get("SKIRT_CLAIM_PROFILES")
                   or Path(__file__).resolve().parent.parent / "criteria" / "claim_skirts.json")


def claim_profiles(path=None) -> list:
    """→ [(名字, (kr, kl, lo_off, hk))]，顺序按 JSON 里的书写顺序。"""
    import json
    doc = read_json(Path(path or CLAIM_PATH))
    return [(nm, (float(v["kr"]), float(v["kl"]), float(v["lo_off"]), float(v["hk"])))
            for nm, v in doc["profiles"].items()]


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
