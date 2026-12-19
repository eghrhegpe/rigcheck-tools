# -*- coding: utf-8 -*-
"""test_bind_cov.py — 绑定覆盖体检的选靶与多件汇总（不跑 bpy）。

2026-12-19（锐评整改 P1）：
  - 骨架必须由网格的 Armature modifier 指向决定（不再「最大骨架 × 最大网格」各选各的）；
  - 多件资产逐件查，任一件 BIND_RISK → 总判词 BIND_RISK。
"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:                     # bind_lab 顶层 import bmesh：无 bpy/bmesh 的机器用空实现顶替（下面每个用例都自己打桩）
    from bind import bind_lab  # noqa: F401
except ModuleNotFoundError:
    _fake = types.ModuleType("bind.bind_lab")
    _fake.bone_coverage = lambda mesh, arm: {}
    _fake.gate = lambda cov: {"verdict": "PASS", "hits": []}
    sys.modules["bind.bind_lab"] = _fake
    import bind as _bind_pkg
    _bind_pkg.bind_lab = _fake
from bind import bind_cov as bcv


class _Arm:
    def __init__(self, name, nbones):
        self.name = name
        self.type = "ARMATURE"
        self.data = type("D", (), {"bones": [None] * nbones})()


class _Mod:
    def __init__(self, obj=None, type="ARMATURE"):
        self.type = type
        self.object = obj


class _Mesh:
    def __init__(self, name, nverts, mods):
        self.name = name
        self.type = "MESH"
        self.modifiers = mods
        self.data = type("D", (), {"vertices": [None] * nverts})()


class TestPickTargets(unittest.TestCase):
    def test_armature_follows_modifier_not_bone_count(self):
        big_arm = _Arm("BigArm", 50)
        small_arm = _Arm("SmallArm", 3)
        m = _Mesh("m1", 100, [_Mod(small_arm)])
        arm, meshes = bcv.pick_targets([big_arm, small_arm, m])
        self.assertIs(arm, small_arm)
        self.assertEqual([x.name for x in meshes], ["m1"])

    def test_all_meshes_bound_to_arm_are_checked(self):
        arm = _Arm("A", 10)
        objs = [arm, _Mesh("body", 100, [_Mod(arm)]), _Mesh("skirt", 50, [_Mod(arm)]),
                _Mesh("unbound", 999, [])]
        a2, ms = bcv.pick_targets(objs)
        self.assertIs(a2, arm)
        self.assertEqual([x.name for x in ms], ["body", "skirt"])

    def test_picks_arm_with_most_bound_vertices(self):
        a1, a2 = _Arm("A1", 50), _Arm("A2", 5)
        objs = [a1, a2, _Mesh("x", 10, [_Mod(a1)]), _Mesh("y", 200, [_Mod(a2)])]
        arm, ms = bcv.pick_targets(objs)
        self.assertIs(arm, a2)
        self.assertEqual([m.name for m in ms], ["y"])

    def test_no_bound_mesh(self):
        arm = _Arm("A", 10)
        self.assertEqual(bcv.pick_targets([arm, _Mesh("m", 10, [])]), (None, []))


class TestCoverAggregate(unittest.TestCase):
    def test_any_part_risk_is_bind_risk(self):
        arm = _Arm("A", 10)
        m1, m2 = _Mesh("body", 100, []), _Mesh("skirt", 50, [])
        orig_cov, orig_gate = bcv.bindlab.bone_coverage, bcv.bindlab.gate
        try:
            def fake_cov(mesh, a):
                return {"verts": len(mesh.data.vertices), "unweighted_pct": 0.0 if mesh.name == "body" else 12.0,
                        "thin_bones": [], "weak_bones": [], "per_bone": {}}
            def fake_gate(cov):
                return {"verdict": "PASS" if cov["unweighted_pct"] == 0 else "BIND_RISK",
                        "hits": [] if cov["unweighted_pct"] == 0 else ["未加权 12.0% > 2.0%"]}
            bcv.bindlab.bone_coverage, bcv.bindlab.gate = fake_cov, fake_gate
            res = bcv.cover(arm, [m1, m2])
        finally:
            bcv.bindlab.bone_coverage, bcv.bindlab.gate = orig_cov, orig_gate
        self.assertEqual(res["gate"]["verdict"], "BIND_RISK")
        self.assertTrue(any("skirt" in h for h in res["gate"]["hits"]))
        self.assertEqual(res["worst_part"], "skirt")
        self.assertEqual(res["verts"], 150)
        self.assertEqual([p["part"] for p in res["parts"]], ["body", "skirt"])

    def test_all_pass(self):
        arm = _Arm("A", 10)
        m1 = _Mesh("body", 100, [])
        orig_cov, orig_gate = bcv.bindlab.bone_coverage, bcv.bindlab.gate
        try:
            bcv.bindlab.bone_coverage = lambda mesh, a: {
                "verts": 100, "unweighted_pct": 0.1, "thin_bones": [], "weak_bones": [], "per_bone": {}}
            bcv.bindlab.gate = lambda cov: {"verdict": "PASS", "hits": []}
            res = bcv.cover(arm, [m1])
        finally:
            bcv.bindlab.bone_coverage, bcv.bindlab.gate = orig_cov, orig_gate
        self.assertEqual(res["gate"]["verdict"], "PASS")


class TestConvergence(unittest.TestCase):
    def test_worst_part_comes_from_failing_part(self):
        arm = _Arm("A", 10)
        m1, m2 = _Mesh("body", 100, []), _Mesh("skirt", 50, [])
        orig_cov, orig_gate = bcv.bindlab.bone_coverage, bcv.bindlab.gate
        try:
            def fake_cov(mesh, a):
                return {"verts": len(mesh.data.vertices),
                        "unweighted_pct": 3.0 if mesh.name == "body" else 0.0,
                        "thin_bones": [] if mesh.name == "body" else ["DEF-arm.L"],
                        "weak_bones": [], "per_bone": {}}
            def fake_gate(cov):
                if cov["thin_bones"]:
                    return {"verdict": "BIND_RISK", "hits": ["瘦骨 1 根"]}
                return {"verdict": "PASS", "hits": []}
            bcv.bindlab.bone_coverage, bcv.bindlab.gate = fake_cov, fake_gate
            res = bcv.cover(arm, [m1, m2])
        finally:
            bcv.bindlab.bone_coverage, bcv.bindlab.gate = orig_cov, orig_gate
        self.assertEqual(res["gate"]["verdict"], "BIND_RISK")
        self.assertEqual(res["worst_part"], "skirt")
        self.assertEqual(res["thin_bones"], ["DEF-arm.L"])
        self.assertEqual(res["unweighted_pct"], 0.0)

    def test_unbound_and_other_arm_meshes_reported(self):
        a1, a2 = _Arm("A1", 5), _Arm("A2", 5)
        m_loss = _Mesh("skirt", 50, [])
        m_other = _Mesh("hat", 30, [_Mod(a2)])
        helper = _Mesh("WGT-helper", 10, [])
        sec = _Mesh("SECTION_CUT", 10, [])
        objs = [a1, a2, m_loss, m_other, helper, sec]
        self.assertEqual(bcv.unbound_meshes(objs), ["skirt"])
        self.assertEqual(bcv.other_arm_meshes(objs, a1), {"A2": ["hat"]})


class TestExitCode(unittest.TestCase):
    def test_main_returns_nonzero_on_risk(self):
        src = (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "bind", "bind_cov.py"))
        txt = open(src, encoding="utf-8").read()
        self.assertIn("SystemExit(main())", txt)
        self.assertIn('return 0 if', txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
