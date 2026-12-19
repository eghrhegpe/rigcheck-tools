# -*- coding: utf-8 -*-
"""test_metrics_calibration.py — 度量族（边长/位移/每顶点/判词）的解析校准

**它钉什么**：
  ① `edge_delta_mm` 带符号、mm、静置长度用米；
  ② `stretch_stats` 绝对量与相对量分流，**短边（<8mm）不进相对统计**；
  ③ 短边豁免项（<2mm）只报不判：`amax` 仍是全部边，`eff_max` 才是 ≥2mm 口径；
  ④ `disp_stats` 返回**米**（与 mm 族不同，调用侧必须 ×1000）—— 曾有人在这里漏乘；
  ⑤ `per_vertex_max` 一条边两端都记、多边取最大；
  ⑥ `verdict_of` 全部边界：9.0 是 PASS、13.5 是 WARN 上界、13.51 起 FAIL。

跑法：`python _rigcheck/tests/test_metrics_calibration.py`
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from skirt import skirt_calib_metrics as C  # noqa: E402

FAILS = []
for name, exp, got, tol in C.CASES:
    if abs(got - exp) > max(tol, 1e-3):
        FAILS.append(f"{name} :: 真值 {exp} / 读数 {got}")

if FAILS:
    print(f"FAIL {len(FAILS)} / {len(C.CASES)}")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print(f"PASS {len(C.CASES)} 项")
