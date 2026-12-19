"""穿透检测器的校准台（解析真值，不碰任何资产，秒级跑完）。

为什么存在：本仓多次出现「先出假数、再按假数改网格、改不动再改阈值」的循环
（ADR-009 二十.235/236/237 三处改口径）。根因是**判据从未被校准**。
3dneko 用 `dojo_truth.json` 做这件事；本文件是同一思路的最小实现：
用几何上可解析算出答案的场景，验证穿透检测的**语义**是否与声明一致。

覆盖范围（重要，不许含糊）：
- 被测对象是**判定语义**：inner/outer 容差、多层命中的取舍、双层遮挡、空集。
- 不测 bpy `BVHTree` 的求交实现本身；它只提供射线命中，语义在调用侧。
  BVHTree 的正确性由「合成场景在 blender 内复跑 + v23 实测交叉」兜底。

用法：
  python3 pen/pen_calib.py        # 打印 9 项，全过退出 0
  python3 pen/pen_calib.py --strict   # 同上，任一失败退出 1（供 testrun 调用）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys

import numpy as np


def ray_tri(o, d, v0, v1, v2):
    """Möller–Trumbore，独立实现（故意不复用业务代码，用于互校）"""
    e1, e2 = v1 - v0, v2 - v0
    p = np.cross(d, e2)
    det = e1 @ p
    if abs(det) < 1e-12:
        return None
    inv = 1.0 / det
    tv = o - v0
    u = (tv @ p) * inv
    if u < -1e-9 or u > 1 + 1e-9:
        return None
    q = np.cross(tv, e1)
    v = (d @ q) * inv
    if v < -1e-9 or u + v > 1 + 1e-9:
        return None
    t = (e2 @ q) * inv
    return t if t > 1e-9 else None


def quad(x, half=0.30):
    """垂直于 +X 的方片（平面 x=const，y-z 内展开），两个三角形"""
    c = np.array([x, 0.0, 0.0])
    ey, ez = np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
    p = [c + ey * half + ez * half, c - ey * half + ez * half,
         c - ey * half - ez * half, c + ey * half - ez * half]
    return [(p[0], p[1], p[2]), (p[0], p[2], p[3])]


def cast(origin, dirv, tris, max_t):
    ts = []
    for (a, b, c) in tris:
        t = ray_tri(origin, dirv, a, b, c)
        if t is not None and t <= max_t:
            ts.append(t)
    return sorted(ts)


def detect(d_body, ts, inside_tol=0.0015, outer_tol=0.001, depth_win=None):
    """穿透判定：无外侧覆盖 + 存在内侧命中 -> 返回最深穿透 mm。

    与 skirt_stress_pose.pen_bvh 同语义：inner 取 t < d-inside_tol（**不设下界**），
    outer 取 >= d-outer_tol；多层命中取 **min(inner)**（最深 = 最坏值）。

    depth_win 曾取 30mm，实测会把深穿截断：深蹲同一姿势 20/30/42/60/80mm 窗
    分别报 19.6/29.7/41.7/49.4/49.4mm，60mm 后饱和。故默认 None = 不截断。
    """
    lo = (d_body - depth_win) if depth_win else -1.0
    inner = [t for t in ts if lo < t < d_body - inside_tol]
    outer = [t for t in ts if t >= d_body - outer_tol]
    if inner and not outer:
        return (d_body - min(inner)) * 1000.0
    return 0.0


D_BODY = 0.050  # 身体表面顶点距轴心（体表半径）

CASES = []

for R, expect, name in [
    (0.030, 20.0, "内侧20mm -> 报20"),
    (0.045, 5.0, "内侧5mm -> 报5"),
    (0.048, 2.0, "内侧2mm -> 报2"),
    (0.0495, 0.0, "内侧0.5mm（容差内）-> 报0"),
    (0.0502, 0.0, "外侧0.2mm -> 报0"),
    (0.052, 0.0, "外侧2mm -> 报0"),
    (0.060, 0.0, "外侧10mm -> 报0"),
]:
    ts = cast(np.zeros(3), np.array([1.0, 0, 0]), quad(R), 0.11)
    CASES.append((name, expect, detect(D_BODY, ts)))

# 双层遮挡：内 0.045 + 外 0.060 -> 有外侧覆盖，不算穿透
ts = cast(np.zeros(3), np.array([1.0, 0, 0]), quad(0.045) + quad(0.060), 0.11)
CASES.append(("双层 内0.045+外0.060 -> 报0", 0.0, detect(D_BODY, ts)))

# 多层都插入：0.030 与 0.045 都在体内 -> 取最深 20（不是最浅 5）
ts = cast(np.zeros(3), np.array([1.0, 0, 0]), quad(0.030) + quad(0.045), 0.11)
CASES.append(("多层 0.030+0.045 -> 报20（取最深）", 20.0, detect(D_BODY, ts)))

CASES.append(("深穿 45mm（不许被窗截断）-> 报45", 45.0, detect(D_BODY,
              cast(np.zeros(3), np.array([1.0, 0, 0]), quad(0.005), 0.11))))

CASES.append(("空集 -> 报0", 0.0, detect(D_BODY, [])))


def main():
    strict = "--strict" in sys.argv
    ok = 0
    print(f"{'用例':38s} {'真值':>7s} {'读数':>7s}  判定")
    for name, expect, got in CASES:
        good = abs(got - expect) < 0.05
        ok += good
        print(f"{name:38s} {expect:7.2f} {got:7.2f}  {'PASS' if good else 'FAIL'}")
    print(f"\nSUMMARY {ok}/{len(CASES)}")
    if strict and ok != len(CASES):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
