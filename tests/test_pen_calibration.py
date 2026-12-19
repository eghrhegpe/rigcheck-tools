# -*- coding: utf-8 -*-
"""test_pen_calibration.py — 穿透检测器的语义校准（防「改阈值代替修缺陷」）

**它钉什么**：
  ① 10 个解析真值用例全部命中（内侧 20/5/2、容差内 0.5 报 0、外侧 0.2/2/10 报 0、
     双层遮挡报 0、空集报 0）；
  ② **多层命中必须取最深**（0.030 + 0.045 两层都插入时报 20，不是 5）——
     这条曾经写反过，读数少报 2.2mm，是本文件的回归靶子；
  ③ `detect` 与 `skirt_stress_pose.pen_bvh` 的容差同源（inside 1.5mm / outer 1.0mm / 窗 30mm）。

跑法：`python _rigcheck/tests/test_pen_calibration.py`
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from pen import pen_calib as C  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name} :: {detail}")


for cname, expect, got in C.CASES:
    check(cname, abs(got - expect) < 0.05, f"真值 {expect} / 读数 {got}")

# ② 语义回归：多层取最深，不许退回 max(inner)
_d = 0.050
_ts = C.cast(np.zeros(3), np.array([1.0, 0, 0]), C.quad(0.030) + C.quad(0.045), 0.11)
check("多层取最深", abs(C.detect(_d, _ts) - 20.0) < 0.05, f"读数 {C.detect(_d, _ts)}")

# ③ 容差同源：内侧 1.4mm 应判穿、1.6mm 应判不穿
_t1 = C.cast(np.zeros(3), np.array([1.0, 0, 0]), C.quad(_d - 0.0014), 0.11)
_t2 = C.cast(np.zeros(3), np.array([1.0, 0, 0]), C.quad(_d - 0.0016), 0.11)
check("容差内 1.4mm 不判", C.detect(_d, _t1) == 0, f"读数 {C.detect(_d, _t1)}")
check("超容差 1.6mm 判穿", C.detect(_d, _t2) > 0, f"读数 {C.detect(_d, _t2)}")

if FAILS:
    print(f"FAIL {len(FAILS)}")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print(f"PASS {len(C.CASES) + 3} 项")
