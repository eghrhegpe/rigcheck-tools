# -*- coding: utf-8 -*-
"""test_bind_audit.py — 判词口径的钉子（docs/1003 §十二）

纯函数，不开 Blender。钉三件事：
  1. 串扰只数「不许动却动了」的格子（抬大腿 → 裙子动 263 mm 不是串扰）；
  2. 拉伸分皮肤/布料两条线；
  3. `--strict` 把提醒升级成不通过。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bind_audit as b  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _row(bone, deg=30, **cells):
    return {"bone": bone, "deg": deg, "displacement_mm": cells}


def _st(lt=0.0):
    return {"lt_090": lt, "min": 1.0, "off_zone_verts": 0, "off_zone_parts": []}


def _worst(skin=1.0, cloth=1.0, hair=1.0):
    return {"skin": {"ratio": skin, "part": "leg_L_01"},
            "cloth": {"ratio": cloth, "part": "cloth_top_01"},
            "hair": {"ratio": hair, "part": "hair_long_R_01"}}


A = {"xtalk": 5.0, "stretch_skin": 2.0, "stretch_cloth": 3.0, "stretch_hair": 3.0,
     "sum": 1.0, "slip": 20.0}


def test_skirt_following_thigh_is_not_xtalk():
    """抬大腿，长裙跟着动 263 mm——本来就该动，不许判串扰。"""
    rows = [_row("thigh_fk.L", leg_L=63.3, cloth_long=263.0)]
    assert b.xtalk_hits(rows, A) == []
    bad, _ = b.verdict(_st(), b.xtalk_hits(rows, A), _worst(), None, {"near": []}, A)
    assert bad == []


def test_arm_dragging_leg_is_xtalk():
    """抬大臂 40°，腿动 6.3 mm（> 5）→ XTALK，并且报出是哪一格。"""
    rows = [_row("upper_arm_fk.R", 40, head=6.3, leg_L=178.6)]
    hits = b.xtalk_hits(rows, A)
    assert {h["group"] for h in hits} == {"head", "leg_L"}
    bad, _ = b.verdict(_st(), hits, _worst(), None, {"near": []}, A)
    assert "XTALK" in bad


def test_threshold_exactly_on_line_is_clean():
    """正好 5.0 mm 不算越线（判据是 >，不是 >=）。"""
    assert b.xtalk_hits([_row("hand_fk.R", leg_L=5.0)], A) == []


def test_spine_only_watches_legs():
    """扭腰时头发/躯干大动是正常的，只盯腿。"""
    rows = [_row("spine_fk.002", hair_long=112.1, body=63.4, leg_L=0.7)]
    assert b.xtalk_hits(rows, A) == []
    rows2 = [_row("spine_fk.002", leg_L=122.4)]
    assert len(b.xtalk_hits(rows2, A)) == 1


def test_unknown_bone_reports_nothing():
    """表里没有的骨（换骨架/换服装）不瞎判，只在矩阵里留数。"""
    assert b.xtalk_hits([_row("mystery_bone", leg_L=999.0)], A) == []


def test_stretch_split_by_material():
    """皮肤 2.05× 越线，布料 2.05× 不越线——两条线各管各的。"""
    bad, _ = b.verdict(_st(), [], _worst(skin=2.05, cloth=2.05), None, {"near": []}, A)
    assert bad == ["STRETCH_SKIN"]
    bad, _ = b.verdict(_st(), [], _worst(skin=1.2, cloth=3.2), None, {"near": []}, A)
    assert bad == ["STRETCH_CLOTH"]


def test_weight_sum_and_slip():
    bad, _ = b.verdict(_st(lt=2.0), [], _worst(), None, {"near": []}, A)
    assert "WEIGHT_SUM" in bad
    hair = {"slip": {"hair_long_R_01": {"max": 25.0, "mean": 9.0}},
            "neck": {"parts": {}}, "parts": ["hair_long_R_01"], "sway": {}}
    bad, _ = b.verdict(_st(), [], _worst(), hair, {"near": []}, A)
    assert "HAIR_SLIP" in bad


def test_hair_has_own_line():
    """头发单独一档：3.2× 在布料线（3.0）之上，但头发线（3.0）也一样红——
    重点是它不再混进布料读数里掩盖真实来源。"""
    bad, _ = b.verdict(_st(), [], _worst(cloth=1.2, hair=3.2), None, {"near": []}, A)
    assert bad == ["STRETCH_HAIR"]


def test_near_class_warns_unless_strict():
    cls = {"near": [{"part": "hair_long_L_02"}]}
    bad, warn = b.verdict(_st(), [], _worst(), None, cls, A)
    assert bad == [] and warn == ["NEAR_CLASS"]
    bad, warn = b.verdict(_st(), [], _worst(), None, cls, A, strict=True)
    assert "NEAR_CLASS" in bad


def test_forbid_cover_all_limbs():
    """手指/手腕/大臂三条约都该盯住腿和头发；颈只盯腿与长裙。"""
    for bone in ("f_pinky.03.R", "hand_fk.R", "upper_arm_fk.R"):
        assert {"leg_L", "hair_long"} <= b.FORBID[bone]
    assert b.FORBID["neck"] == {"leg_L", "cloth_long"}
import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep_or_raise(globals(), "bind_audit", utf8=False)
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
