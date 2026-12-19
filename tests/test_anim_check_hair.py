# -*- coding: utf-8 -*-
"""anim_check HAIR_IN_HAND：权重命中与几何最近骨两侧都参与判定。"""
from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if "bpy" not in sys.modules:
    sys.modules["bpy"] = types.ModuleType("bpy")

from anim.anim_check import HAIR_NEAR_HAND_RATIO, hair_in_hand, hair_mesh_eligible  # noqa: E402


def test_hair_weighted_hits():
    assert hair_in_hand({"hand_weighted": 1, "sampled": 100, "hand_nearest_sampled": 0}) is True


def test_hair_nearest_geometry_hits_without_weights():
    # 审计指出的漏检形态：权重全 0，但几何最近骨多数落在手链
    assert hair_in_hand({"hand_weighted": 0, "sampled": 100, "hand_nearest_sampled": 60}) is True
    assert hair_in_hand({"hand_weighted": 0, "sampled": 100, "hand_nearest_sampled": 50}) is True


def test_hair_far_or_empty_misses():
    assert hair_in_hand({"hand_weighted": 0, "sampled": 100, "hand_nearest_sampled": 49}) is False
    assert hair_in_hand({"hand_weighted": 0, "sampled": 0, "hand_nearest_sampled": 0}) is False
    assert 0 < HAIR_NEAR_HAND_RATIO <= 1


def test_hair_eligibility_follows_bound_rig():
    from types import SimpleNamespace as NS
    rig_a, rig_b = object(), object()
    mod_a = NS(type="ARMATURE", object=rig_a)
    mod_b = NS(type="ARMATURE", object=rig_b)
    plain = NS(type="SUBSURF", object=None)
    assert hair_mesh_eligible(NS(modifiers=[]), rig_a) is True          # 未绑定旧资产仍检查
    assert hair_mesh_eligible(NS(modifiers=[plain]), rig_a) is True
    assert hair_mesh_eligible(NS(modifiers=[mod_a]), rig_a) is True
    assert hair_mesh_eligible(NS(modifiers=[mod_a]), rig_b) is False    # 另一套骨架的头发不能串判


CASES = [("权重命中", test_hair_weighted_hits),
         ("无权但几何最近骨命中", test_hair_nearest_geometry_hits_without_weights),
         ("远手/空采样不误报", test_hair_far_or_empty_misses),
         ("多骨架下头发归属被测骨架", test_hair_eligibility_follows_bound_rig)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("anim_check 头发判定 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
