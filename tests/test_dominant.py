# -*- coding: utf-8 -*-
"""test_dominant.py — 「件的主导骨」口径（纯 python，不开 Blender）

抽共享前有**三种**定义，同件能读出不同的主导骨：
  ① 顶点计数（`part_sweep`）—— 多少顶点把它当主导
  ② 权重和（`clip_part_probe`）—— 把覆盖面宽/权重大的骨算大
  ③ 逐顶点最大（`weight_util.dominant`）—— 上面两条的地基
本测试把两者钉成显式参数：默认 count，`by="sum"` 才是旧 clip 口径。
"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.weight.weight_util import dominant, dominant_name, dominant_names, dominant_share  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def V(idx, groups):
    return NS(index=idx, groups=[NS(group=g, weight=w) for g, w in groups])


NAMES = ["DEF-spine", "DEF-chest", "DEF-upper_arm.L"]

# 8 顶点：5 顶点主导 chest（1.0），3 顶点主导 spine；upper_arm 只在 2 个顶点有 0.45
VERTS = [V(0, [(1, 1.0)]), V(1, [(1, 1.0)]), V(2, [(1, 1.0)]), V(3, [(1, 1.0)]),
         V(4, [(1, 1.0), (2, 0.45)]), V(5, [(0, 1.0)]), V(6, [(0, 1.0)]),
         V(7, [(0, 1.0), (2, 0.45)]), V(8, [(0, 1.0)]), V(9, [(0, 1.0)])]


def main(argv=None):
    bad = 0

    def eq(got, want, tag):
        nonlocal bad
        if got != want:
            bad += 1
            print("FAIL %-22s want=%r got=%r" % (tag, want, got))

    # 计数：chest 5 vs spine 5 → 并列取小下标（names 顺序里的 spine 先），口径写死
    eq(dominant_name(NAMES, VERTS), "DEF-spine", "count 并列取小下标")
    # 权重和：spine 5.0 + chest 5.0 + upper_arm 0.9 → 仍并列，取小下标
    eq(dominant_name(NAMES, VERTS, by="sum"), "DEF-spine", "sum 并列取小下标")

    VERTS2 = [V(0, [(1, 1.0)]), V(1, [(1, 1.0)]), V(2, [(0, 0.3), (1, 0.9)]),
              V(3, [(2, 1.0)]), V(4, [(2, 0.8), (0, 0.2)])]
    # 计数：chest 2 / upper_arm 1 / spine 1 → chest
    eq(dominant_name(NAMES, VERTS2), "DEF-chest", "count 2:1:1")
    # 权重和：chest 2.9 / spine 0.5 / upper_arm 1.8 → chest
    eq(dominant_name(NAMES, VERTS2, by="sum"), "DEF-chest", "sum 2.9")

    # 两者真会分叉：spine 主导的顶点多（13 个），但 chest 在别人身上也吃权重
    VERTS3 = ([V(0, [(0, 0.95), (1, 0.4)]) for _ in range(5)] +
              [V(0, [(1, 1.0), (0, 0.2)]) for _ in range(4)] +
              [V(0, [(0, 0.90), (1, 0.9)]) for _ in range(8)])
    eq(dominant_name(NAMES, VERTS3), "DEF-spine", "count 13 顶点 vs 4")
    eq(dominant_name(NAMES, VERTS3, by="sum"), "DEF-chest", "sum 13.2 vs 12.75")

    # allow 过滤：把 upper_arm 排掉后不许它继续抢主导
    eq(dominant_name(NAMES, VERTS3, allow=["DEF-spine", "DEF-chest"]), "DEF-spine", "allow")

    # 空件
    eq(dominant_name(NAMES, []), "-", "空件")

    # 逐顶点命名 + 计数
    names = dominant_names(NAMES, VERTS2)
    eq(list(names), ["DEF-chest", "DEF-chest", "DEF-chest", "DEF-upper_arm.L", "DEF-upper_arm.L"],
       "dominant_names")
    dom, cnt = dominant_share(NAMES, VERTS2)
    eq(list(cnt), [0, 3, 2], "dominant_share cnt")
    eq(len(dominant(NAMES, VERTS2)), len(VERTS2), "dominant 长度")

    print("dominant 判据 %d 项%s" % (10, "全过" if not bad else "，坏 %d" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
