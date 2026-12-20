# -*- coding: utf-8 -*-
"""test_bind_flow.py — 编排流的拒跑判据与清单指纹（docs/1003 §十四）

纯函数，不开 Blender：`_looks_split` 只吃「有 .data.vertices 的对象」，
`_sha256` 只吃文件；这两条是「宁可拒跑，不产错件」的全部依据。
"""
try:  # bpy 是 Blender 侧运行时：干净 runner / 本机没装时 discover 记 SKIP（真跑见 ci.yml bpy-bind）
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bind import bind_flow as f    # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


class _V:
    def __init__(self, n):
        self.n = n

    def __len__(self):
        return self.n


class _O:
    """假对象：只要 .data.vertices 的 len。"""

    def __init__(self, n):
        self.data = type("D", (), {"vertices": _V(n)})()


MIN_BONES = ["DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck", "DEF-head",
             "DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L",
             "DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R",
             "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L",
             "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"]


def test_weight_stage_auto_minimal_known_parts():
    """rig_stub 最小骨架 + zone_split 件名全部可识别 → rebuild（云端软截断 cutoff）。"""
    parts = ["body_hi_material", "body_lo_material", "head_material",
             "cloth_skirt_material", "arm_L_material"]
    assert f.choose_weight_stage(MIN_BONES, parts, "auto") == "rebuild"


def test_weight_stage_auto_falls_back_to_reheat():
    assert f.choose_weight_stage(MIN_BONES, ["mystery_01"], "auto") == "reheat"
    assert f.choose_weight_stage(MIN_BONES + ["DEF-spine.001"], ["body_01"], "auto") == "reheat"
    assert f.choose_weight_stage(MIN_BONES, [], "auto") == "reheat"


def test_weight_stage_tripo_parts_use_rebuild():
    """Tripo 原生分件（tripo_part_* 无件名档）非最小骨架也走 rebuild（云端几何兜底）。"""
    rig_bones = MIN_BONES + ["DEF-spine.001", "DEF-pelvis.L", "DEF-toe.R"]
    parts = ["tripo_part_0", "tripo_part_1", "tripo_part_103"]
    assert f.choose_weight_stage(rig_bones, parts, "auto") == "rebuild"


def test_weight_stage_explicit_override():
    assert f.choose_weight_stage(MIN_BONES, ["mystery_01"], "rebuild") == "rebuild"
    assert f.choose_weight_stage(MIN_BONES, ["body_hi_material"], "heat") == "reheat"


def test_whole_model_is_not_split():
    """整模：1 件、25,901 顶点 → 不是拆过的。"""
    assert f._looks_split([_O(25901)], 25901) is False


def test_split_output_is_detected():
    """丛雨拆完：48 件、最大件 5,546 / 25,901 ≈ 21% → 必须判「已拆」。"""
    parts = [_O(5546)] + [_O((25901 - 5546) // 47)] * 47
    assert f._looks_split(parts, 25901) is True


def test_single_small_mesh_not_flagged():
    """只有一件但很小（比如只剩一个裙片）——不是「已拆」，别乱拒，交给下限检查。"""
    assert f._looks_split([_O(500)], 500) is False


def test_boundary_sixty_percent():
    """60% 是判据线：59% 算拆过、61% 不算（严格小于才拒）。"""
    assert f._looks_split([_O(590), _O(410)], 1000) is True
    assert f._looks_split([_O(610), _O(390)], 1000) is False


def test_parse_defrig_both_sides():
    assert f.parse_defrig("L=cloth_top_03,R=cloth_top_04") == {
        "L": "cloth_top_03", "R": "cloth_top_04"}


def test_parse_defrig_needs_both_sides():
    assert f.parse_defrig("L=cloth_top_03") is None      # 只有一侧 → 拒
    assert f.parse_defrig("cloth_top_03,cloth_top_04") is None
    assert f.parse_defrig("") is None
    assert f.parse_defrig("L=,R=x") is None


def test_sha_is_stable_and_full():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.bin")
        with open(p, "wb") as fh:
            fh.write(b"x" * 5000)
        a, b = f._sha256(p), f._sha256(p)
        assert a == b and len(a) == 64
        with open(p, "ab") as fh:
            fh.write(b"y")
        assert f._sha256(p) != a      # 改一个字节就变，清单才拦得住「拿错文件」


import contextlib
import io


def test_split_contract_script_resolves_after_layering():
    """分层后 split_contract.py 在 split/：旧同目录拼接解析到不存在的 bind/split_contract.py，
    子进程起不来会让拆件出口契约整段静默消失（2026-12-17 实测）。"""
    p = f._split_contract_script()
    assert p.is_file(), p
    assert (p.parent.name, p.name) == ("split", "split_contract.py")


def test_parse_d2_plain():
    """正常行：新增 3 件、无回落。"""
    assert f._parse_d2("  D2 孤岛基线 相对基线新增 3 件") == (3, 0)


def test_parse_d2_with_fallback():
    """带回落：新增 3、回落 1。"""
    assert f._parse_d2("  D2 孤岛基线 新增 3 件，回落 1 件") == (3, 1)


def test_parse_d2_bad_line_warns_not_silent():
    """坏行不许静默 pass：返回 None，stderr 留结构化 [WARN][PARSER]，日志聚合能一眼滤出。"""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        assert f._parse_d2("  D2 孤岛基线 新增 未知 件") is None
    err = buf.getvalue()
    assert "[WARN][PARSER]" in err and "D2" in err, err


def test_parse_d2_good_line_keeps_stderr_clean():
    """正常行不许产生任何告警——否则 gate 日志会被误读成「解析坏了」。"""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        assert f._parse_d2("  D2 孤岛基线 新增 2 件") == (2, 0)
    assert buf.getvalue() == "", buf.getvalue()


def _read(tmp_name, body):
    p = Path(tempfile.mkdtemp()) / tmp_name
    p.write_text(body, encoding="utf-8")
    return p


def test_read_gate_json_empty_file_falls_back():
    """空文件：不抛 JSONDecodeError，落空表 + 原 crit，留一行告警。"""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        doc, crit = f._read_gate_json(str(_read("empty.json", "")), ["原有"])
    assert doc == {} and crit == ["原有"]
    assert "[WARN][PARSER]" in buf.getvalue()


def test_read_gate_json_truncated_falls_back():
    """截断 JSON / 顶层是 list：同样落空表，不衍生 KeyError / IndexError。"""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        doc, crit = f._read_gate_json(str(_read("cut.json", '{"critical": ["a"')), [])
        assert doc == {} and crit == []
        doc2, crit2 = f._read_gate_json(str(_read("list.json", "[1,2,3]")), ["b"])
        assert doc2 == {} and crit2 == ["b"]
    assert buf.getvalue().count("[WARN][PARSER]") == 2


def test_read_gate_json_ok_returns_fields():
    """正常文件：原样返回表，critical 取字段值。"""
    doc, crit = f._read_gate_json(str(_read("ok.json", '{"critical": ["zero_area"], "rc_class": "asset_fail"}')), ["旧"])
    assert doc["rc_class"] == "asset_fail" and crit == ["zero_area"]


def test_parse_warn_does_not_flip_gate_classify():
    """告警行混进日志后，gate_rc 的判类不许变：rc=0 仍 ok，rc=2 仍 usage_error。"""
    from tools.gate import gate_rc
    log = "FLOW split -> x.blend\n[WARN][PARSER] D2 基线行解析失败：…（ValueError）\n"
    assert gate_rc.classify(0, log) == "ok"
    assert gate_rc.classify(2, log) == "usage_error"
def test_section_temp_objects_cleaned_up():
    """bind_gate 判红出切面图后，SECTION_CUT/HOT 等临时体不能留在场景里。
    否则同一进程后续 bind_audit 会把它们当未绑定网格报 UNBOUND（真实链路实测）。"""
    import bpy
    from section import section_compare as sc2
    from mathutils import Vector
    me = bpy.data.meshes.new("CLEAN_BOX_MESH")
    me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0),
                    (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], [],
                   [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
                    (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
    ob = bpy.data.objects.new("CLEAN_BOX", me)
    bpy.context.scene.collection.objects.link(ob)
    try:
        with tempfile.TemporaryDirectory() as td:
            sc2.render_slice("CLEAN_BOX", os.path.join(td, "cut.png"), px=64) if False else None
            sc2.render_slice("CLEAN_BOX", 0.5, os.path.join(td, "cut.png"), px=64)
            sc2.render_view("CLEAN_BOX", os.path.join(td, "view.png"), px=64)
        left = [o.name for o in bpy.data.objects
                if o.name.startswith(("SECTION_CUT", "SECTION_HOT", "SECTION_VIEW"))]
        assert left == [], left
        assert ob.hide_render is False
    finally:
        try:
            bpy.data.objects.remove(ob, do_unlink=True)
        except Exception:
            pass
        if me.users == 0:
            bpy.data.meshes.remove(me)


def test_xray_render_restores_state_on_success_and_failure():
    """xray 两遍合成渲染：无论中途渲染/拼图是否抛错，film_transparent、show_xray、
    网格与骨架 overlay 的 hide_render 都必须还原，不能污染后续格。"""
    import bpy
    from bind import bind_views as bv
    sc = bpy.context.scene
    me = bpy.data.meshes.new("XRAY_MESH")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    mesh = bpy.data.objects.new("XRAY_MESH_OB", me)
    bm = bpy.data.meshes.new("OVERLAY_MESH")
    ov = bpy.data.objects.new("XRAY_OVERLAY_OB", bm)
    sc.collection.objects.link(mesh)
    sc.collection.objects.link(ov)
    film0, xray0 = sc.render.film_transparent, sc.display.shading.show_xray
    mesh_h0, ov_h0 = mesh.hide_render, ov.hide_render
    try:
        sc.render.film_transparent = False
        sc.display.shading.show_xray = True
        mesh.hide_render = True
        ov.hide_render = False
        calls = []
        r = "/tmp/xray_test_tile.png"
        bv._render_xray_pair(sc, [mesh], ([("b", ov)], []), r + "_body.png",
                             r + "_bone.png", r,
                             render=lambda **kw: calls.append(kw),
                             blend=lambda *a: None)
        assert len(calls) == 2
        assert sc.render.film_transparent is False
        assert sc.display.shading.show_xray is True
        assert mesh.hide_render is True
        assert ov.hide_render is False

        def boom(**kw):
            raise RuntimeError("render boom")
        try:
            bv._render_xray_pair(sc, [mesh], ([("b", ov)], []), r + "_body.png",
                                 r + "_bone.png", r, render=boom)
            raise AssertionError("预期异常")
        except RuntimeError:
            pass
        assert sc.render.film_transparent is False
        assert sc.display.shading.show_xray is True
        assert mesh.hide_render is True
        assert ov.hide_render is False
    finally:
        sc.render.film_transparent = film0
        sc.display.shading.show_xray = xray0
        mesh.hide_render = mesh_h0
        ov.hide_render = ov_h0
        bpy.data.objects.remove(mesh, do_unlink=True)
        bpy.data.objects.remove(ov, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)
        if bm.users == 0:
            bpy.data.meshes.remove(bm)


class _PB(dict):
    pass


class _Arm:
    def __init__(self, pb):
        self.pose = type("P", (), {"bones": {"torso": pb} if pb is not None else {}})()


def test_stage_split_skip_split_reuses_src():
    mf = {"stages": []}
    r = f.stage_split({"skip-split": True}, "a.blend", "/tmp", [_O(100)], 100, mf)
    assert r.rc == 0 and r.payload == "a.blend" and mf["stages"] == []


def test_stage_split_refuses_already_split():
    mf = {"stages": []}
    r = f.stage_split({}, "a.blend", "/tmp", [_O(59), _O(41)], 100, mf)
    assert r.rc == 2 and r.qa == "input_error" and r.stage == "looks-split"


def test_stage_head_follow_applied_and_missing_prop():
    pb = _PB(head_follow=0.0)
    mf = {"stages": []}
    r = f.stage_head_follow({"head-follow": "1.0"}, _Arm(pb), mf)
    assert r.rc == 0 and mf["head_follow"] == 1.0 and mf["head_follow_applied"] is True
    assert pb["head_follow"] == 1.0
    mf2 = {}
    r2 = f.stage_head_follow({}, _Arm(_PB()), mf2)
    assert r2.rc == 0 and mf2["head_follow"] == 1.0 and mf2["head_follow_applied"] is False
    assert "head_follow_note" in mf2
    r3 = f.stage_head_follow({"head-follow": "1.0"}, _Arm(None), {})
    assert r3.rc == 0
    r4 = f.stage_head_follow({"head-follow": "0.5"}, _Arm(_PB()), {})
    assert r4.rc == 2 and r4.stage == "head-follow"


def test_stage_views_disabled_returns_zero_without_stage():
    mf = {"stages": []}
    r = f.stage_views({"no-views": True}, "/tmp", mf)
    assert r.rc == 0 and r.payload == 0 and mf["stages"] == []


from infrastructure.ci import testkit  # noqa: E402


def main():
    return testkit.sweep_or_raise(globals(), "bind_flow", utf8=False)
if __name__ == "__main__":
    sys.exit(main())
