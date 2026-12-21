# -*- coding: utf-8 -*-
"""test_bind_audit.py — 判词口径的钉子（docs/1003 §十二）

纯函数，不开 Blender。钉三件事：
  1. 串扰只数「不许动却动了」的格子（抬大腿 → 裙子动 263 mm 不是串扰）；
  2. 拉伸分皮肤/布料两条线；
  3. `--strict` 把提醒升级成不通过。
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bind import bind_audit as b    # noqa: E402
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
def test_no_local_class_tables():
    """件分类只有一份实现（批24）：bind_audit 的三张表必须是 core.partclass 的同一对象。

    这条钉的是"再有人在本文件里写一份前缀表"——367/1670 件名判错就是这么来的：
    表在 `pose_sweep` 修过，在 `bind_audit` 没修（ADR §十九 / §二十.24）。
    """
    import core.partclass as pc
    assert b.SKIN is pc.SKIN and b.HAIR is pc.HAIR and b.CONTROL is pc.CONTROL
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bind/bind_audit.py"), encoding="utf-8").read()
    assert 'SKIN = ("' not in src, "bind_audit 里又出现本地 SKIN 字面量"
    assert 'HAIR = ("' not in src, "bind_audit 里又出现本地 HAIR 字面量"


def test_worst_bucket_matches_classify():
    """真件读数快照（批24）：每个桶里的件必须与 classify 自洽，verdict 必须与读数一致。

    fixture 是两件真资产的读数（matsuri_angles / koharu_glb_classes）。旧口径下 koharu 会把
    裸名 `body` 的 15.93× 记进 cloth 桶——这条回归会直接抓住那种错桶。
    """
    import json
    import core.partclass as pc
    fx = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures/bind_audit_worst.json"),
                        encoding="utf-8"))
    assert len(fx["assets"]) >= 2
    for name, rec in fx["assets"].items():
        worst, verdict, th = rec["stretch_worst"], rec["verdict"], rec["thresholds"]
        seen = {}
        for bucket in ("skin", "hair", "cloth"):
            part = worst[bucket]["part"]
            if not part:            # 该桶没有件时的哨兵（ratio 0.0）
                continue
            assert pc.classify(part) == bucket, "%s: %r 落在 %s 桶，classify=%s" % (
                name, part, bucket, pc.classify(part))
            assert part not in seen, "%s: %r 同时占了 %s 与 %s" % (name, part, seen.get(part), bucket)
            seen[part] = bucket
        expect = {"STRETCH_" + b.upper() for b in ("skin", "hair", "cloth")
                  if worst[b]["ratio"] > th["stretch_" + b]}
        assert set(verdict) == expect, "%s: verdict %s 与读数推出的 %s 不一致" % (
            name, verdict, expect)

def test_audit_mesh_scope_splits_unbound():
    class M:
        def __init__(self, name, bound):
            self.type = "MESH"
            self.name = name
            self.modifiers = ([type("Mod", (), {"type": "ARMATURE", "object": object()})()]
                              if bound else [])
    bound, unbound = b.audit_mesh_scope(
        [M("body", True), M("skirt", False), M("WGT-ctrl", False), M("VIS-ref", False),
         M("SECTION_CUT", False), M("SECTION_HOT", False)])
    assert bound == ["body"]
    assert unbound == ["skirt"]


def test_verdict_unbound_fails():
    bad, _ = b.verdict(_st(), [], _worst(), None, {"near": []}, A, unbound=["skirt"])
    assert "UNBOUND" in bad



def test_resolve_pose_bone_falls_back_without_def_prefix():
    """同一姿态表覆盖 Rigify RIG / DEF-only / Metarig / 普通 Rig，不再要求 DEF- 前缀。"""
    class _Arm:
        def __init__(self, names):
            self.pose = type("P", (), {"bones": {n: object() for n in names}})()
    control = ("f_pinky.03.R", "hand_fk.R", "upper_arm_fk.R",
               "spine_fk.002", "neck", "thigh_fk.L")
    rig = _Arm(control + ("hand.R",))
    assert [b.resolve_pose_bone(rig, n) for n in control] == list(control)
    def_only = _Arm(("DEF-f_pinky.03.R", "DEF-hand.R", "DEF-upper_arm.R",
                     "DEF-spine.003", "DEF-spine.006", "DEF-thigh.L"))
    assert [b.resolve_pose_bone(def_only, n) for n in control] == [
        "DEF-f_pinky.03.R", "DEF-hand.R", "DEF-upper_arm.R",
        "DEF-spine.003", "DEF-spine.006", "DEF-thigh.L"]
    meta = _Arm(("f_pinky.03.R", "hand.R", "upper_arm.R",
                 "spine.003", "spine.006", "thigh.L"))
    assert [b.resolve_pose_bone(meta, n) for n in control] == [
        "f_pinky.03.R", "hand.R", "upper_arm.R", "spine.003", "spine.006", "thigh.L"]
    assert b.resolve_pose_bone(_Arm(()), "neck") is None


def test_verdict_other_armature_is_not_silently_ignored():
    bad, _ = b.verdict(_st(), [], _worst(), None, {"near": []}, A,
                       other={"A2": ["hat"]})
    assert "OTHER_ARMATURE" in bad

def test_semantic_cli_uses_parsed_kv_not_sys_argv():
    opt = b.semantic_cli_options({"semantic": "1", "rules": "r.json", "out": "o.json"})
    assert opt == {"requested": True, "rules": "r.json", "out": "o.json"}
    assert not b.semantic_cli_options({})["requested"]
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "bind", "bind_audit.py"), encoding="utf-8").read()
    assert 'if "--semantic" in sys.argv' not in src


def test_no_module_level_pose_state_globals():
    """审计姿态上下文全部局部持有：禁止把 modes/arm/skipped/noop 藏回模块全局。"""
    for name in ("_ORIG_ROT_MODES", "_AUDIT_ARM", "SKIPPED", "NOOP"):
        assert not hasattr(b, name), name
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "bind/bind_audit.py"), encoding="utf-8") as fh:
        src = fh.read()
    for name in ("_ORIG_ROT_MODES", "_AUDIT_ARM", "global SKIPPED", "global NOOP"):
        assert name not in src, name
    import inspect
    for fn in (b.audit_xtalk, b.audit_stretch, b.audit_hair):
        sig = inspect.signature(fn)
        assert "modes" in sig.parameters, fn.__name__
    assert "modes" in inspect.signature(b._clear).parameters
    assert "modes" in inspect.signature(b._pose).parameters


from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep_or_raise(globals(), "bind_audit", utf8=False)
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
