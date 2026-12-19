# -*- coding: utf-8 -*-
"""test_bone_solid.py — 广义缠绕数（bone_solid）的判据钉住。

背景（docs/778）：`bone_inside` 退到「到最近表面的距离」，因为它那套射线奇偶在开口壳上
没有定义。GWN 换了一条路：w(p) = Σ 三角形有符号立体角 / 4π，对开口/多层/自交都成立。
本测试钉住三件事：
  1. 立体角公式本身（Van Oosterom–Strackee）在已知构型上等于 π/2；
  2. `w=1` 必须还原成「在体内」，且**多层壳会叠成 w≈2**（这正是多层服装的读数特征）；
  3. `THIN` 这一档存在且不被当成失败——论文明确指出 GWN 对薄片会退化。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import registry  # noqa: E402  （分层后按名字解析，别拼根路径）
from bone.bone_solid import (SOLID_MIN, THIN_MIN, classify, sample_points,  # noqa: E402
                        solid_angle, winding_from_omega, dominant_piece, confidence_of, _tris_of)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()
FAILS, N = [], [0]


def check(name, got, want, tol=1e-6):
    N[0] += 1
    if isinstance(want, float) and isinstance(got, float):
        if abs(got - want) > tol:
            FAILS.append(f"{name}: got {got!r}, want {want!r}")
    elif got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # 单位化三轴三角形对原点张开 π/2 sr
    check("立体角 π/2", float(solid_angle(np.array([1., 0, 0]), np.array([0, 1., 0]),
                                          np.array([0, 0, 1.]))), float(np.pi / 2), 1e-9)
    # 反向一圈 ⇒ 符号翻转
    check("翻转符号", float(solid_angle(np.array([0, 0, 1.]), np.array([0, 1., 0]),
                                        np.array([1., 0, 0]))), float(-np.pi / 2), 1e-9)
    # 退化（三点共线）⇒ 0
    check("共线为零", float(solid_angle(np.array([1., 0, 0]), np.array([2., 0, 0]),
                                        np.array([3., 0, 0]))), 0.0, 1e-9)

    # 整圈 = 4π ⇒ w = 1；两圈 ⇒ 2（多层壳的读数特征）
    check("整圈=1", winding_from_omega(np.array([4 * np.pi])), 1.0, 1e-9)
    check("两层=2", winding_from_omega(np.array([4 * np.pi, 4 * np.pi])), 2.0, 1e-9)
    check("空=0", winding_from_omega(np.array([])), 0.0, 1e-9)

    # 分档边界
    check("0.5 算 SOLID", classify(0.5), "SOLID")
    check("0.49 算 THIN", classify(0.49), "THIN")
    check("0.1 算 THIN", classify(0.1), "THIN")
    check("0.09 算 OUT", classify(0.09), "OUT")
    check("负值算 OUT", classify(-0.34), "OUT")
    check("门限值", (SOLID_MIN, THIN_MIN), (0.5, 0.1))

    # 采样点
    pts = sample_points((0, 0, 0), (0, 0, 100))
    check("采样 7 点", len(pts), 7)
    check("去两端", (round(float(pts[0][2]), 1), round(float(pts[-1][2]), 1)), (8.0, 92.0))

    # 源码守卫：判定不许用 w_min（单点会飘），THIN 不许并进 OUT
    src = registry.find_script(Path(__file__).resolve().parent.parent, "bone_solid.py").read_text(encoding="utf-8")
    check("判定用中位数", "verdict=classify(w))" in src, True)
    check("THIN 独立成档", 'THIN_MIN = 0.1' in src, True)
    check("分件求和（可加）", "np.bincount(tri_piece" in src, True)
    # 第三轮：第二轮误删了 normals_audit 在用的 _tris_of，恢复为转发 bone_geom.world_mesh 的兼容别名
    check("_tris_of 兼容别名仍在", callable(_tris_of), True)
    check("strict 失败 rc=1 非 3", "return 3 if" not in src and "emit_rc(main())" in src, True)

    # 2026-12-19：piece 归属按全采样累计贡献 / 置信度降档
    check("归属取累计最大", dominant_piece({0: 1.2, 1: 3.5}, 7)[0], 1)
    check("w_piece 为均值", dominant_piece({0: 1.2, 1: 3.5}, 7)[1], 0.5, 1e-9)
    check("空归属", dominant_piece({}, 7)[0], None)
    # 第二轮：嵌套双壳贡献按构造相等（只差 1e-12 浮点噪声）→ 必须确定性地取最小 id
    check("并列壳取最小 id", dominant_piece({0: 7.000000000001, 1: 6.999999999999}, 7)[0], 0)
    check("并列壳反向插入也取最小 id", dominant_piece({1: 7.000000000001, 0: 6.999999999999}, 7)[0], 0)
    check("置信度-high", confidence_of("SOLID", 0, True), "high")
    check("置信度-mid", confidence_of("SOLID", 0, False), "mid")
    check("置信度-有外点降级", confidence_of("SOLID", 1, True), "low")
    check("非 SOLID 一律 low", confidence_of("THIN", 0, True), "low")

    if FAILS:
        print(f"FAIL {len(FAILS)}")
        for f in FAILS:
            print("  " + f)
        return 1
    print(f"OK bone_solid 判据 {N[0]} 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
