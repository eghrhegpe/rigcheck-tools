# -*- coding: utf-8 -*-
"""test_zone_split.py — 单壳拆件的 zone 归族（纯 Python，不开 Blender）

判据都来自 ADR-009 §二十.32/33：
  · rigify 里 `DEF-spine.006` 就是头，不是躯干（matsuri 的 head 曾掉进 cloth 桶）；
  · 骨族先于高度带：上肢/下肢不按 z 分；
  · body 才按高度带切 chest/waist/skirt，且 skirt 用 cloth_ 前缀进布料桶。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.part import zone_split as zs
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def case_spine_top_is_head():
    return zs.zone_of_vertex("DEF-spine.006", 0.80) == "head"


def case_arm_sides():
    return (zs.zone_of_vertex("DEF-upper_arm.L", 0.70) == "arm_L"
            and zs.zone_of_vertex("DEF-hand.R", 0.50) == "arm_R")


def case_forearm_is_arm_not_head():
    # 回潮防线：`ear` 子串曾把 forearm 判成 head（蕾娜 2026-12-17）
    return (zs.bone_family("DEF-forearm.L") == "arm"
            and zs.zone_of_vertex("DEF-forearm.L", 0.80) == "arm_L"
            and zs.zone_of_vertex("DEF-forearm.R", 0.80) == "arm_R"
            and zs.bone_family("DEF-ear.L") == "head")


def case_word_boundary_roots():
    return (zs.bone_family("DEF-f_index.01.L") == "arm"
            and zs.bone_family("DEF-upper_arm.R") == "arm"
            and zs.bone_family("DEF-forehead") == "head"
            and zs.zone_of_vertex("DEF-chest", 0.7) == "body")


def case_leg_sides():
    return (zs.zone_of_vertex("DEF-thigh.L", 0.40) == "leg_L"
            and zs.zone_of_vertex("DEF-shin.R", 0.30) == "leg_R")


def case_hip():
    return zs.zone_of_vertex("DEF-pelvis.L", 0.45) == "hip"


def case_body_bands():
    return (zs.zone_of_vertex("DEF-spine.003", 0.70) == "body"
            and zs.zone_of_vertex("DEF-spine.002", 0.52) == "body"
            and zs.zone_of_vertex("DEF-spine.001", 0.30) == "cloth_skirt")


def case_unknown_bone():
    return zs.zone_of_vertex("DEF-something.weird", 0.5) == "other"


def case_guard_single_shell():
    kept, skipped = zs.single_shell_selection([("body", 29912), ("eye_R", 52)])
    return [k[0] for k in kept] == ["body"] and [k[0] for k in skipped] == ["eye_R"]


def case_guard_split_asset():
    # 19 件、最大 25.6% → 全部挡住（unicorn 就是这一格，分母按真实件表算）
    sizes = [("hair_long_L", 7136), ("head", 4501), ("leg_L", 3523), ("leg_R", 3120),
             ("cloth_top", 3111), ("arm_L", 1421), ("hand_L", 1337), ("body", 1309),
             ("arm_R", 1150), ("cloth_long_L", 207), ("cloth_long_R", 207),
             ("hip", 178), ("foot_L", 134), ("foot_R", 121), ("eye_R", 52), ("lid_R", 52)]
    kept, skipped = zs.single_shell_selection(sizes)
    return kept == [] and len(skipped) == len(sizes)


def case_guard_exact_half_kept():
    # 边界：正好 50% 要切开（宁可切开，不要静默挡住）
    kept, _ = zs.single_shell_selection([("a", 500), ("b", 500)])
    return len(kept) == 2


def case_guard_empty():
    kept, skipped = zs.single_shell_selection([])
    return kept == [] and skipped == []


CASES = [("spine.006 归头", case_spine_top_is_head),
         ("forearm 归臂不归头", case_forearm_is_arm_not_head),
         ("词根边界匹配", case_word_boundary_roots),
         ("上肢左右", case_arm_sides),
         ("下肢左右", case_leg_sides),
         ("骨盆归 hip", case_hip),
         ("body 高度带", case_body_bands),
         ("未知骨归 other", case_unknown_bone),
         ("单壳守卫：单壳放行/小件挡住", case_guard_single_shell),
         ("单壳守卫：已拆件资产全挡", case_guard_split_asset),
         ("单壳守卫：50% 边界切开", case_guard_exact_half_kept),
         ("单壳守卫：空输入", case_guard_empty)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("zone_split 归族 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    raise SystemExit(emit_rc(1 if bad else 0))
