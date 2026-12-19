# -*- coding: utf-8 -*-
"""anim_verdict.py — 动作片「读数 → 判据输入 → 判定」的纯函数层（不 import bpy）。

为什么单独一层：
    `anim_clip_suite.py` 只在 Blender 里能跑，CI 抓不到它的单位错误。
    这里把「米→毫米、NaN 滑移、stride=0 不判反关节」这三件事固定下来，
    并直接吃 `criteria/anim_clip.json`，判词与分数都在纯 Python 里可测。
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from infrastructure.registry import criteria as C


def _crit_path():
    """判据文件位置：本脚本目录下（未搬迁）→ 仓库根 criteria/（族目录化之后）。"""
    here = Path(__file__).resolve().parent
    for p in (here / "criteria" / "anim_clip.json", here.parent / "criteria" / "anim_clip.json"):
        if p.exists():
            return p
    return here.parent / "criteria" / "anim_clip.json"


CRIT_PATH = Path(os.environ.get("ANIM_CLIP_CRITERIA")
                 or _crit_path())
_CACHE: dict = {}


def crit(path=None) -> C.Criteria:
    # key 带 mtime+size（2026-12-13，同 _TREES 那类坑）：只按路径记的话，
    # 同进程里改完判据再读会拿回旧对象——测试「改阈值再验」就变成假绿。
    p = str(path or CRIT_PATH)
    try:
        _st = os.stat(p)
        key = (p, _st.st_mtime_ns, _st.st_size)
    except OSError:
        key = None
    if key is not None and key in _CACHE:
        return _CACHE[key]
    _v = C.load(p)
    if key is not None:
        _CACHE[key] = _v
    return _v


def metrics(*, rom: dict, bob: float, head_disp: float, stride: float, phase_corr: float,
            knee_fwd: float, stance_knee: dict, slip: dict, foot_minz: dict,
            jerk: float, p99: float) -> dict:
    """Blender 单位（米/度/比值）→ 判据单位（mm/deg/ratio）。"""
    slips = [v for v in slip.values() if v is not None and not math.isnan(v)]
    return {
        "gate_p99": float(p99),
        "stride_mm": float(stride) * 1000.0,
        "knee_fwd_mm": float(knee_fwd) * 1000.0,
        "rom_deg_max": float(max(rom.values())),
        "rom_deg_min": float(min(rom.values())),
        "bob_mm": float(bob) * 1000.0,
        "head_disp_mm": float(head_disp) * 1000.0,
        "phase_corr": float(phase_corr),
        "stance_knee_deg": float(max(stance_knee.values())) if stance_knee else float("nan"),
        "slip_mm_max": float(max(slips)) if slips else float("nan"),
        "foot_minz_mm_min": float(min(foot_minz.values())) * 1000.0,
        "jerk_deg": float(jerk),
    }


def decide(*, rom: dict, bob: float, head_disp: float, stride: float, phase_corr: float,
           knee_fwd: float, stance_knee: dict, slip: dict, foot_minz: dict,
           jerk: float, p99: float, baseline: dict | None = None,
           crit_path=None) -> dict:
    m = metrics(rom=rom, bob=bob, head_disp=head_disp, stride=stride, phase_corr=phase_corr,
                knee_fwd=knee_fwd, stance_knee=stance_knee, slip=slip, foot_minz=foot_minz,
                jerk=jerk, p99=p99)
    ev = C.evaluate(crit(crit_path), m, baseline=baseline)
    ev["metrics"] = m
    return ev
