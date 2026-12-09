# -*- coding: utf-8 -*-
"""test_zone_split.py — 单壳拆件的 zone 归族（纯 Python，不开 Blender）

判据都来自 ADR-009 §二十.32/33：
  · rigify 里 `DEF-spine.006` 就是头，不是躯干（matsuri 的 head 曾掉进 cloth 桶）；
  · 骨族先于高度带：上肢/下肢不按 z 分；
  · body 才按高度带切 chest/waist/skirt，且 skirt 用 cloth_ 前缀进布料桶。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import zone_split as zs


def case_spine_top_is_head():
    return zs.zone_of_vertex("DEF-spine.006", 0.80) == "head"


def case_arm_sides():
    return (zs.zone_of_vertex("DEF-upper_arm.L", 0.70) == "arm_L"
            and zs.zone_of_vertex("DEF-hand.R", 0.50) == "arm_R")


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


CASES = [("spine.006 归头", case_spine_top_is_head),
         ("上肢左右", case_arm_sides),
         ("下肢左右", case_leg_sides),
         ("骨盆归 hip", case_hip),
         ("body 高度带", case_body_bands),
         ("未知骨归 other", case_unknown_bone)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("zone_split 归族 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
