# -*- coding: utf-8 -*-
"""test_defect_guard.py — 形变「假干净」守卫回归（R26 事故 / R40 补测试）

**它钉什么**：
  ① `refused_empty_deform()` 的四种组合：deform 全 skip 拒、有姿态放、零选定不误拒、
     结构模式不受影响；
  ② **调用点不许把合取式再抄一遍**——`defect_export.py` 必须调单源判据，
     旧的 `if mode == "deform" and sel and not poses_out` 内联式不许回潮。

**为什么要有它**：2026-12-01 实测（R26）拿旧骨架 probe 喂新骨架指针 GLB，
0 条姿态跑成、却写出 `seam_worst_mm`「在场但恒 0」，前端 `seamFull=(!=null)`
把它读成「全量真值·干净」——最危险件的缝病被报成无缝病。守卫本体 12-01 就加了，
但直到 R40 复核仍**没有一处测试咬住它**（`grep REFUSED_EMPTY test_*.py` = 0）。

纯 stdlib：defect_export 顶层 import bpy，不能直接 import，所以判据单源放
`rigcheck_util`，调用点用源码断言钉住。
跑法：
    python _rigcheck\\test_defect_guard.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import refused_empty_deform  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond):
    if not cond:
        FAILS.append(f"{name}: 条件不成立")


# ── ① 判据四态 ──
check("deform 全 skip ⇒ 拒出件", refused_empty_deform("deform", 3, 0), True)
check("deform 有姿态 ⇒ 放行", refused_empty_deform("deform", 3, 1), False)
check("deform 零选定 ⇒ 不误拒", refused_empty_deform("deform", 0, 0), False)
check("结构模式 ⇒ 不受影响", refused_empty_deform("structure", 3, 0), False)

# ── ② 调用点单源（源码断言，防内联回潮）──
src = (HERE / "defect" / "defect_export.py").read_text(encoding="utf-8", errors="replace")
check_true("defect_export 调单源判据", "refused_empty_deform(mode, len(sel), len(poses_out))" in src)
check_true("旧内联合取式已删",
           'if mode == "deform" and sel and not poses_out:' not in src)

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（6 项：判据四态 + 调用点单源 + 旧内联式已删）")