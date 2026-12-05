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
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bone_inside import (SAMPLE_T, bone_verdict, island_of_faces, pick_owner,  # noqa: E402
                         sample_points)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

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

    # 判定：只看距离
    check("贴皮外露", bone_verdict(5.0), "BARE")
    check("正好 2mm 不算露", bone_verdict(2.0), "OK")
    check("皮下 50mm", bone_verdict(-50.0), "OK")
    check("自定义门限", bone_verdict(-1.0, skin_mm=2.0), "OK")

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

    # 源码守卫：不许把 cover/权重归属当判据（本轮真踩过）
    src = (Path(__file__).resolve().parent / "bone_inside.py").read_text(encoding="utf-8")
    check("判定含 bare", "verdict = \"BARE\" if bare > skin" in src, True)
    check("cover 不进判定", "cover_ratio < 0.999 or" not in src, True)
    check("退化面不建 BVH", "except ValueError" in src, True)

    if FAILS:
        print(f"FAIL {len(FAILS)}")
        for f in FAILS:
            print("  " + f)
        return 1
    print(f"OK bone_inside 判据 {N[0]} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
