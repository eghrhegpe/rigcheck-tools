# -*- coding: utf-8 -*-
"""test_bone_inside.py — 「骨在不在皮里」（bone_inside）的判据钉住。

背景（docs/776）：这条一开始想做的是经典的「点在闭合体内」（射线奇偶）。实测发现
**这套资产 48 个壳全是开口曲面**（领口/袖口/踝口/裙摆都有边界边），parity 在合并体上
会穿过 6 层、在单壳上直接失效；用权重反推「骨属于哪件皮」也不成立（spine 的权重质量
落在裙片上）。所以最终口径只能退到**距离**：骨段到最近表面的有符号距离。本测试钉的就是
「退到距离」以后仍然要守住的那几条：
  1. `BARE` 只由距离触发，且门限是 --skin（默认 2mm）；
  2. 采样点排除骨的两端（关节头尾本来就在表面附近，算进去全是假红）；
  3. 壳划分用并查集，退化面不许把两个壳并成一个。
"""
import ast
import inspect
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import registry  # noqa: E402  （分层后按名字解析，别拼根路径）
try:                                                       # noqa: E402
    from bone.bone_inside import (CHAIN_RGBA, SAMPLE_T, _shoot, bone_chain, bone_verdict,  # noqa: E402
                             island_of_faces, pick_owner, sample_points, shot_color,
                             shot_legend)
except ImportError as _e:                                  # noqa: E402
    if "bpy" in str(_e):
        import unittest as _u
        raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）") from _e
    else:
        print(f"契约缺失：{_e}")
        print("  073f0cd（2026-12-11）把 488 行「距离口径」版换成 78 行 parity 脚本，")
        print("  sample_points / bone_verdict / island_of_faces / pick_owner /"
              " bone_chain / shot_color / shot_legend 七组已不在盘。")
        print("  本文件钉的是距离口径（docs/776），要先定口径再恢复或改写。")
    raise SystemExit(1)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()
FAILS, N = [], [0]


def check(name, got, want):
    N[0] += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # 采样：7 点、去两端、线性
    pts = sample_points((0, 0, 0), (0, 0, 100))
    check("采样数", len(pts), 7)
    check("采样比例", tuple(SAMPLE_T), (0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92))
    check("首点 z", round(float(pts[0][2]), 2), 8.0)
    check("末点 z", round(float(pts[-1][2]), 2), 92.0)
    check("中点 z", round(float(pts[3][2]), 1), 50.0)

    # 判定：默认（不给证明信息）保持旧距离口径向后兼容；主流程显式传 covered / n_valid
    check("贴皮外露", bone_verdict(5.0), "BARE")
    check("正好 2mm 不算露", bone_verdict(2.0), "OK")
    check("皮下 50mm", bone_verdict(-50.0), "OK")
    check("自定义门限", bone_verdict(-1.0, skin_mm=2.0), "OK")
    # 2026-12-19 判据修订（审查 P0）：没有闭合壳证明不给 OK；没有采样不算通过
    check("贴皮无闭合壳证明→UNVERIFIED", bone_verdict(1.5, covered=False, n_valid=7), "UNVERIFIED")
    check("闭合壳内证明→OK", bone_verdict(-5.0, covered=True, n_valid=7), "OK")
    check("无有效采样→NO_EVIDENCE", bone_verdict(None, covered=False, n_valid=0), "NO_EVIDENCE")
    check("无有效采样优先于 BARE", bone_verdict(99.0, covered=False, n_valid=0), "NO_EVIDENCE")
    check("露皮先判 BARE", bone_verdict(9.0, covered=False, n_valid=7), "BARE")

    # 壳划分：两个不相连的三角形 = 两个壳
    isl = island_of_faces(6, [(0, 1, 2), (3, 4, 5)])
    check("两壳", len(set(isl)), 2)
    check("同壳", isl[0] == isl[1] == isl[2], True)
    check("不同壳", isl[0] != isl[3], True)
    # 共边三角形 = 一个壳
    check("共边同壳", len(set(island_of_faces(4, [(0, 1, 2), (1, 2, 3)]))), 1)

    # 归属：取权重质量最大的壳
    check("归属取最大", pick_owner({("B", 0): 1.0, ("B", 3): 9.0}), ("B", 3))
    check("空归属", pick_owner({}), None)

    # 骨管着色（2026-12-08）：默认红不变；chain 按名分组；status 吃逐骨判词
    check("快照-默认红", shot_color("mixamorig:LeftArm"), (0.92, 0.09, 0.09, 1.0))
    check("链-脊柱", bone_chain("mixamorig:Spine1"), "spine")
    check("链-左前臂", bone_chain("mixamorig:LeftForeArm"), "larm")
    check("链-右大腿 Rigify", bone_chain("DEF-thigh.R"), "rleg")
    check("链-左手指", bone_chain("mixamorig:LeftIndex2"), "larm")
    check("链-带序号 .L.001", bone_chain("DEF-thigh.L.001"), "lleg")
    check("链-右臂 _R", bone_chain("upperarm_R"), "rarm")
    check("链-眼球归 other", bone_chain("LeftEye"), "other")
    check("链色-左臂", shot_color("DEF-upper_arm.L", "chain"), CHAIN_RGBA["larm"])
    check("链色-袖口手", shot_color("DEF-hand.R", "chain"), CHAIN_RGBA["rarm"])
    check("状态-BARE 红", shot_color("x", "status", "BARE")[0] > 0.8, True)
    check("状态-缺判词回落 OK", shot_color("x", "status", None)[1] > 0.5, True)
    check("图例-chain 六组", len(shot_legend("chain")), 6)
    check("图例-status 五档", sorted(shot_legend("status")),
          ["BARE", "NO_EVIDENCE", "OK", "SKIN", "UNVERIFIED"])

    # 源码守卫：不许把 cover/权重归属当判据（本轮真踩过）
    src = registry.find_script(Path(__file__).resolve().parent.parent, "bone_inside.py").read_text(encoding="utf-8")
    # 2026-12-19：判定改走 bone_verdict（含闭合壳证明/无证据分支）；哨兵重置不再把无效变 OK
    check("判定走 bone_verdict", "verdict = bone_verdict(bare, skin, covered=" in src, True)
    check("无证据不再重置为 0", "bare = 0.0 if bare < -8e8" not in src, True)
    # 2026-12-19 第二轮：骨端世界坐标统一下沉到 bone_geom.world_seg（aw @ bone.head_local 定义在那）
    check("骨端走 bone_geom.world_seg", "world_seg(arm, b)" in src, True)
    geom_src = (Path(__file__).resolve().parent.parent / "core" / "bone_geom.py").read_text(encoding="utf-8")
    check("world_seg 乘 matrix_world", "aw @ bone.head_local" in geom_src, True)
    check("cover 仅作证明不进距离判定", "cover_ratio < 0.999 or" not in src, True)
    check("退化面不建 BVH", "except ValueError" in src, True)
    # 从调用方实际绑定的渲染函数取 AST；兼容转发或移文件都不改变朝向约束。
    render = ast.parse(inspect.getsource(_shoot))
    check("front 走共享方向解析并透传覆盖设置",
          any(isinstance(n, ast.Call)
              and ((isinstance(n.func, ast.Name) and n.func.id == "resolve_front")
                   or (isinstance(n.func, ast.Attribute) and n.func.attr == "resolve_front"))
              and len(n.args) >= 2
              and all(isinstance(arg, ast.Name) and arg.id == name
                      for arg, name in zip(n.args, ("arm", "front_override")))
              for n in ast.walk(render)), True)
    check("全骨叠加开关", "shot-all" in src, True)
    # 第三轮：退出码对齐全仓 core.verdict（1=asset_fail，不再用 3）+ 末行 RESULT
    check("strict 失败 rc=1 非 3", "return 3" not in src, True)
    check("末行 RESULT 出口", "emit_rc(main())" in src, True)

    if FAILS:
        print(f"FAIL {len(FAILS)}")
        for f in FAILS:
            print("  " + f)
        return 1
    print(f"OK bone_inside 判据 {N[0]} 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
