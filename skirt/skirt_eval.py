# -*- coding: utf-8 -*-
"""skirt_eval.py — 裙绑定判词的纯函数层：四签名 + 静止判据，全部吃 criteria/skirt_verdict.json。

为什么单独一层：
    `skirt_verdict.py` 只能在 Blender 里跑（BVH/依赖图/渲染），它原来把
    drag 1.6/1.9、stiff 3.0/1.5、poke 30/50、rest 1.0、撕裂 1.5×/0.5% 全写成字面量。
    CI 抓不到，也没法按角色标定。这里把「读数 → 判词」搬成纯函数，
    判据常数只留在 JSON 里，Blender 端只负责量。

判法（与旧内联逻辑逐分支等价，tests/test_skirt_eval.py 用 oracle 钉住）：
    每项 → PASS / WARN / FAIL / N/A
    总 level：任一项 FAIL → FAIL；否则任一项 WARN 或静止>1.0 → WARN；否则 PASS
"""
from __future__ import annotations

import os
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import criteria as C

CRIT_PATH = Path(os.environ.get("SKIRT_CRITERIA")
                 or Path(__file__).resolve().parent.parent / "criteria" / "skirt_verdict.json")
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


def tear_state(max_mm: float, over_gate: int, n_edges: int, gate: float,
               criterion=None) -> str:
    """撕裂三档：常数（warn_ratio / over_frac）来自 criteria.params.tear。"""
    p = (criterion or crit()).params.get("tear", {})
    warn_ratio = float(p.get("warn_ratio", 1.5))
    over_frac = float(p.get("over_frac", 0.005))
    if max_mm <= gate:
        return "PASS"
    if max_mm <= warn_ratio * gate and over_gate <= max(1, int(over_frac * n_edges)):
        return "WARN"
    return "FAIL"


def judge(*, rest_mm_max: float, drag_ratio: float, turn_own_mm: float, has_spring: bool,
          tear_mm_max: float, tear_p99: float, tear_big: int, tear_gate: float,
          over_gate_edges: int, n_edges: int, exempt_edges: int, exempt_max_mm: float,
          eff_max_mm: float, pen_points: int, pen_src: str, pen_ok: bool,
          crit=None, crit_path=None) -> dict:
    c = crit or globals()["crit"](crit_path)

    def st(rule_id: str, value, na: bool = False) -> str:
        if na:
            return "N/A"
        rule = c.rule(rule_id)
        return C.state_of(rule, value)

    cards = [
        {"name": "拖", "state": st("drag", drag_ratio),
         "body": f"45°/30° 位移比 {drag_ratio:.2f}（≈2 线性=跟腿走，饱和=不跟）"},
        {"name": "僵",
         "state": st("stiff", turn_own_mm, na=not has_spring),
         "body": (f"身体转 35° 时裙摆相对身体的独立位移 {turn_own_mm:.1f}mm（<1.5 像硬壳）"
                  if has_spring else
                  "无 spring 数据，本项不判（单骨驱动下裙随身体刚转是预期的）")},
        {"name": "撕", "state": tear_state(tear_mm_max, over_gate_edges, n_edges, tear_gate, c),
         "body": (f"max {tear_mm_max:.1f} / p99 {tear_p99:.1f} / gate {tear_gate:.1f}mm；"
                  f">5mm {tear_big} 条；<2mm 豁免 {exempt_edges} 条"
                  f"(最坏 {exempt_max_mm:.1f}, ≥2mm 口径 {eff_max_mm:.1f})")},
        {"name": "穿", "state": st("poke", pen_points, na=not pen_ok),
         "body": (f"最差穿透点数 {pen_points}（{pen_src}；>30 记 WARN，>50 判 FAIL）"
                  if pen_ok else
                  "多件模式或裙面为空，BVH 穿透不适用（不报 0，避免假绿）")},
    ]

    fail = any(x["state"] == "FAIL" for x in cards)
    warn = any(x["state"] == "WARN" for x in cards) or rest_mm_max > c.rule("rest").terms[0]["limit"]
    level = "FAIL" if fail else ("WARN" if warn else "PASS")

    return {"level": level, "cards": cards, "criteria_hash": C.fingerprint(c),
            "readings": {"rest_mm_max": rest_mm_max, "drag_ratio": drag_ratio,
                         "turn_own_mm": turn_own_mm, "tear_mm_max": tear_mm_max,
                         "tear_gate": tear_gate, "pen_points": pen_points}}
