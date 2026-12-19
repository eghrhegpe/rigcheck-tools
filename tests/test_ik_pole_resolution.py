# -*- coding: utf-8 -*-
"""角色前向多证据聚类：不把脚骨方向当唯一真源，退化回退并报告冲突。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from anim.anim_ik_math import resolve_forward, collect_forward_candidates, knee_forward_offset  # noqa: E402
from core.geom import sole_z  # noqa: E402


def test_foot_and_toe_agree_choose_character_forward():
    r = resolve_forward([
        {"source": "foot.L", "vector": (0.0, -1.0, 0.0)},
        {"source": "foot.R", "vector": (0.05, -0.9, 0.0)},
        {"source": "toe.L", "vector": (0.0, -1.0, 0.1)},
    ])
    assert r["vector"][1] < -0.99 and abs(r["vector"][0]) < 0.1
    assert r["confidence"] == 1.0 and r["conflicts"] == []


def test_conflict_reports_minority_and_weight_wins():
    r = resolve_forward([
        {"source": "foot.L", "vector": (0.0, -1.0, 0.0), "weight": 2.0},
        {"source": "knee_plane", "vector": (1.0, 0.0, 0.0), "weight": 1.0},
    ])
    assert r["vector"] == (0.0, -1.0, 0.0)
    assert r["conflicts"] == ["knee_plane"]
    assert abs(r["confidence"] - 2.0 / 3.0) < 1e-9


def test_degenerate_candidates_fall_back():
    r = resolve_forward([{"source": "foot.L", "vector": (0.0, 0.0, -1.0)},
                         {"source": "none", "vector": None}], fallback=(1.0, 0.0, 0.0))
    assert r["vector"] == (1.0, 0.0, 0.0) and r["source"] == "fallback"
    assert r["confidence"] == 0.0


def test_collect_candidates_skips_degenerate_knee():
    c = collect_forward_candidates(
        [("foot.L", (0.0, -1.0, 0.0))],
        [("toe.L", (0.0, -1.0, 0.05))],
        [("knee_plane.near_straight", (0.01, 0.0, 0.09)), ("knee_plane.bent", (0.0, -0.08, 0.0))],
        min_knee=0.020,
    )
    assert [x["source"] for x in c] == ["foot.L", "toe.L", "knee_plane.bent"]
    assert c[-1]["weight"] == 0.5


def test_knee_forward_offset_handles_unequal_limb_lengths():
    # lena 比例：大腿 70mm、小腿 243mm；正常前屈膝相对髋-踝连线的前向偏移应 > 0
    hip = (0.0, 0.0, 0.312)
    ankle = (0.0, 0.140, 0.0)
    knee = (0.0, -0.020, 0.290)   # 膝在连线前侧（前向 = -Y）
    fwd = (0.0, -1.0, 0.0)
    assert knee_forward_offset(hip, knee, ankle, fwd) > 0.0
    assert knee_forward_offset(hip, (0.0, 0.040, 0.290), ankle, fwd) < 0.0


def test_sole_z_uses_given_lateral_axis():
    # 面向 -Y 的资产：左脚在 +X 侧；旧实现按 y 分侧会选错/空集
    class V:
        def __init__(self, x, y, z): self.x, self.y, self.z = x, y, z
    vs = [V(0.10, 0.0, 0.05), V(-0.10, 0.0, 0.02)]
    assert sole_z(vs, [0, 1], 1.0, lateral=(1.0, 0.0, 0.0)) == 0.05
    assert sole_z(vs, [0, 1], -1.0, lateral=(1.0, 0.0, 0.0)) == 0.02


CASES = [("脚/趾一致锁定前向", test_foot_and_toe_agree_choose_character_forward),
         ("冲突报告与权重胜出", test_conflict_reports_minority_and_weight_wins),
         ("退化回退", test_degenerate_candidates_fall_back),
         ("候选收集跳过退化膝平面", test_collect_candidates_skips_degenerate_knee),
         ("不等长腿的膝前向偏移", test_knee_forward_offset_handles_unequal_limb_lengths),
         ("sole_z 按给定侧向轴分脚", test_sole_z_uses_given_lateral_axis)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("前向多证据 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
