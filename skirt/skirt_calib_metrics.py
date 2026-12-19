"""度量族校准台（与 pen/pen_calib.py 同思路：解析真值，不碰资产，秒级）。

覆盖 `skirt_metrics` 里全部会进判词的函数：
  edge_delta_mm / stretch_stats / disp_stats / per_vertex_max / verdict_of

为什么必须单独校准：这些函数本身没有几何自由度，答案可以手算。
一旦它们出错（符号反、单位混、分母用错），上层所有判词一起错，且看上去"很专业"。
本线已经栽过一次同类事故（穿透取最浅），所以度量层要逐个钉死。

用法：
  python3 skirt/skirt_calib_metrics.py            # 打印，全过退出 0
  python3 skirt/skirt_calib_metrics.py --strict   # 任一失败退出 1
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys
from pathlib import Path

import numpy as np

from skirt import skirt_metrics as SM    # noqa: E402

CASES = []
D = 0.001  # 1mm


def case(name, expect, got, tol=1e-6):
    CASES.append((name, float(expect), float(got), tol))


# ── edge_delta_mm：带符号增量 + 静置长度 ─────────────────────────────
rest = np.array([[0, 0, 0], [0.010, 0, 0]], float)
e = np.array([[0, 1]])
case("边长 10->15mm 增量 = +5", 5.0, SM.edge_delta_mm(rest, np.array([[0, 0, 0], [0.015, 0, 0]]), e)[0][0])
case("边长 10->8mm 增量 = -2（带符号）", -2.0, SM.edge_delta_mm(rest, np.array([[0, 0, 0], [0.008, 0, 0]]), e)[0][0])
case("边长不变 = 0", 0.0, SM.edge_delta_mm(rest, rest, e)[0][0])
case("静置长度单位是米", 0.010, SM.edge_delta_mm(rest, rest, e)[1][0])

# ── stretch_stats：绝对量与相对量分流 ────────────────────────────────
# 单边 10mm -> 15mm：绝对 5mm、相对 +50%
p99, smax, amax, ap99, nbig, ex = SM.stretch_stats(np.array([[0, 0, 0], [0.015, 0, 0]]), rest, e)
case("绝对 max = 5mm", 5.0, amax)
case("绝对 p99 = 5mm", 5.0, ap99)
case("相对 max = +0.5", 0.5, smax)
case(">5mm 边数 = 0（严格大于）", 0.0, nbig)

# 短边：5mm 边拉到 10mm -> 绝对 5mm，但相对统计豁免（min_len 8mm）
r2 = np.array([[0, 0, 0], [0.005, 0, 0]], float)
p99, smax2, amax2, ap992, nbig2, ex2 = SM.stretch_stats(np.array([[0, 0, 0], [0.010, 0, 0]]), r2, e)
case("短边 5->10 绝对 = 5", 5.0, amax2)
case("短边不进相对统计（max 应为 0）", 0.0, smax2)
case("5mm 边不属豁免区（计数 0）", 0.0, ex2["exempt_edges"])
case("5mm 边不在豁免区（最坏 0）", 0.0, ex2["exempt_max_mm"])

# 短边豁免不影响主判据：eff_max 是 ≥2mm 口径，amax 仍是全部边
case("eff_max（≥2mm 口径）在纯短边场景回落为全量", 5.0, ex2["eff_max_mm"])

# 真·短边：1.5mm 拉到 5mm（增量 3.5mm）-> 计入豁免区
r3 = np.array([[0, 0, 0], [0.0015, 0, 0]], float)
_ = SM.stretch_stats(np.array([[0, 0, 0], [0.005, 0, 0]]), r3, e)
case("1.5mm 短边拉 3.5mm -> 豁免计数 1", 1.0, _[5]["exempt_edges"])
case("1.5mm 短边豁免区最坏 3.5mm", 3.5, _[5]["exempt_max_mm"])
case("1.5mm 短边 eff_max 回落全量 3.5", 3.5, _[5]["eff_max_mm"])
case("1.5mm 短边绝对 max 仍报 3.5（主判据不吃豁免）", 3.5, _[2])

# ── disp_stats：整体平移 ─────────────────────────────────────────────
P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
# 注意：disp_stats 返回**米**（与 edge_delta_mm 的 mm 不同族），调用侧必须 *1000
case("整体平移 10mm -> max 0.010m", 0.010, SM.disp_stats(P + np.array([0.010, 0, 0]), P)[0])
case("整体平移 10mm -> mean 0.010m", 0.010, SM.disp_stats(P + np.array([0.010, 0, 0]), P)[2])

# ── per_vertex_max：一条边两端都记最大 ───────────────────────────────
vmax = SM.per_vertex_max(np.array([5.0]), np.array([[0, 1]]), 3)
case("边 0-1 拉伸 5mm -> v0 = 5", 5.0, vmax[0])
case("边 0-1 拉伸 5mm -> v1 = 5", 5.0, vmax[1])
case("未接边的顶点 = 0", 0.0, vmax[2])

# 多边取最大
vmax2 = SM.per_vertex_max(np.array([3.0, 9.0]), np.array([[0, 1], [1, 2]]), 3)
case("顶点 1 命中 3 与 9 -> 取 9", 9.0, vmax2[1])

# ── verdict_of：单一判据边界 ─────────────────────────────────────────
case("8mm vs gate 9 -> PASS", 0.0, 0.0 if SM.verdict_of(8.0, 0, 1000, 9.0) == "PASS" else 1.0)
case("9mm 边界 -> PASS（<=）", 0.0, 0.0 if SM.verdict_of(9.0, 0, 1000, 9.0) == "PASS" else 1.0)
case("10mm 少量超 -> WARN", 0.0, 0.0 if SM.verdict_of(10.0, 2, 1000, 9.0) == "WARN" else 1.0)
case("10mm 超量过多 -> FAIL", 0.0, 0.0 if SM.verdict_of(10.0, 500, 1000, 9.0) == "FAIL" else 1.0)
case("14mm(=1.5x gate) 少量 -> WARN 上界", 0.0, 0.0 if SM.verdict_of(13.5, 0, 1000, 9.0) == "WARN" else 1.0)
case("超出 1.5x gate -> FAIL", 0.0, 0.0 if SM.verdict_of(13.51, 0, 1000, 9.0) == "FAIL" else 1.0)
case("20mm -> FAIL", 0.0, 0.0 if SM.verdict_of(20.0, 0, 1000, 9.0) == "FAIL" else 1.0)


def main():
    strict = "--strict" in sys.argv
    bad = 0
    print(f"{'用例':46s} {'真值':>9s} {'读数':>9s}  判定")
    for name, exp, got, tol in CASES:
        good = abs(got - exp) <= max(tol, 1e-3)
        bad += not good
        print(f"{name:46s} {exp:9.4f} {got:9.4f}  {'PASS' if good else 'FAIL'}")
    print(f"\nSUMMARY {len(CASES) - bad}/{len(CASES)}")
    return 1 if (strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
