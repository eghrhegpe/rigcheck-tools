# -*- coding: utf-8 -*-
"""test_bind_scope.py — 绑定工具链统一的「骨架 × 网格」作用域口径（不跑 bpy）。

收敛前 cov/audit/gate/views/contract/flow 各自选骨架与网格，多骨架资产会出现
不同工具看不同骨架、WGT-/SECTION_* 辅助体混入统计的问题。这里钉住共享口径：
  - 绑定 = MESH 的 ARMATURE modifier 明确指向非空骨架对象；
  - 主骨架 = 被绑定网格顶点总数最多者（并列按调用方 tie_break）；
  - 辅助件（WGT-/VIS-/SECTION_*）不参与资产件统计。
"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bind import bind_scope as bsc


class _Arm:
    def __init__(self, name, nbones=5):
        self.name = name
        self.type = "ARMATURE"
        self.data = types.SimpleNamespace(bones=[None] * nbones)


class _Mod:
    def __init__(self, obj=None, typ="ARMATURE"):
        self.type = typ
        self.object = obj


class _Mesh:
    def __init__(self, name, n, mods):
        self.name = name
        self.type = "MESH"
        self.modifiers = list(mods)
        self.data = types.SimpleNamespace(vertices=[None] * n)


def _bound(name, n, arm):
    return _Mesh(name, n, [_Mod(arm)])


class TestHelperMesh(unittest.TestCase):
    def test_prefixes(self):
        for nm in ("WGT-ctrl", "VIS-ref", "SECTION_CUT", "SECTION_HOT", "SECTION_VIEW"):
            self.assertTrue(bsc.is_helper_mesh(nm), nm)
        self.assertFalse(bsc.is_helper_mesh("body_hi_material"))
        self.assertTrue(bsc.is_helper_mesh(_Mesh("WGT-x", 1, [])))


class TestMeshScope(unittest.TestCase):
    def test_modifier_without_object_is_unbound(self):
        arm = _Arm("A")
        bound = _bound("body", 10, arm)
        dead = _Mesh("skirt", 10, [_Mod(None)])
        none_mod = _Mesh("hat", 5, [])
        helper = _bound("WGT-helper", 99, arm)
        section = _Mesh("SECTION_CUT", 4, [])
        ms, unbound = bsc.mesh_scope([arm, bound, dead, none_mod, helper, section])
        self.assertEqual([m.name for m in ms], ["body"])
        self.assertEqual(unbound, ["hat", "skirt"])

    def test_helper_bound_to_arm_is_not_counted(self):
        arm = _Arm("A")
        body = _bound("body", 10, arm)
        wgt = _bound("WGT-helper", 1000, arm)
        self.assertEqual([m.name for m in bsc.meshes_for_arm([wgt, body], arm)], ["body"])
        self.assertEqual([m.name for m, _ in bsc.bound_pairs([wgt, body])], ["body"])


class TestPickTargets(unittest.TestCase):
    def test_picks_arm_with_most_bound_vertices_not_most_meshes(self):
        """views 旧实现按网格件数选骨架，会被 3 个小配件骗走；统一按绑定顶点总数。"""
        a1, a2 = _Arm("BigVerts"), _Arm("ManyParts")
        objs = [a1, a2, _bound("coat", 300, a1),
                _bound("hat", 50, a2), _bound("bow", 50, a2), _bound("pin", 50, a2)]
        arm, ms = bsc.pick_targets(objs)
        self.assertIs(arm, a1)
        self.assertEqual([m.name for m in ms], ["coat"])

    def test_tie_break_uses_caller_key(self):
        a1, a2 = _Arm("A1", nbones=2), _Arm("A2", nbones=10)
        objs = [a1, a2, _bound("x", 100, a1), _bound("y", 100, a2)]
        arm, _ = bsc.pick_targets(objs, tie_break=lambda a: len(a.data.bones))
        self.assertIs(arm, a2)

    def test_no_bound_returns_none(self):
        arm = _Arm("A")
        self.assertEqual(bsc.pick_targets([arm, _Mesh("m", 10, [])]), (None, []))
        self.assertIsNone(bsc.pick_primary_armature([arm, _Mesh("m", 10, [])]))

    def test_other_arm_meshes_groups_and_skips_helpers(self):
        a1, a2 = _Arm("A1"), _Arm("A2")
        objs = [a1, a2, _bound("body", 100, a1), _bound("hat", 20, a2),
                _bound("WGT-x", 5, a2), _Mesh("loose", 10, [])]
        self.assertEqual(bsc.other_arm_meshes(objs, a1), {"A2": ["hat"]})
        self.assertEqual(bsc.unbound_meshes(objs), ["loose"])


class TestScopeSummary(unittest.TestCase):
    def test_explicit_arm_summary_is_single_source(self):
        a1, a2 = _Arm("A1"), _Arm("A2")
        objs = [a1, a2, _bound("coat", 300, a1), _bound("hat", 20, a2),
                _bound("WGT-x", 999, a1), _Mesh("loose", 10, [])]
        got = bsc.scope_summary(objs, arm=a1)
        self.assertIs(got["arm"], a1)
        self.assertEqual([m.name for m in got["meshes"]], ["coat"])
        self.assertEqual(got["unbound"], ["loose"])
        self.assertEqual(got["other"], {"A2": ["hat"]})

    def test_auto_summary_picks_primary_and_sorts_meshes(self):
        a1, a2 = _Arm("A1"), _Arm("A2")
        objs = [a1, a2, _bound("z_body", 200, a1), _bound("a_body", 200, a1),
                _bound("hat", 99, a2)]
        got = bsc.scope_summary(objs)
        self.assertIs(got["arm"], a1)
        self.assertEqual([m.name for m in got["meshes"]], ["a_body", "z_body"])
        self.assertEqual(got["other"], {"A2": ["hat"]})


class TestScopeVerdict(unittest.TestCase):
    def test_clean_scope_is_ok(self):
        self.assertEqual(bsc.scope_verdict([], {}), "OK")

    def test_unbound_or_other_arm_fails(self):
        self.assertEqual(bsc.scope_verdict(["loose"], {}), "FAIL")
        self.assertEqual(bsc.scope_verdict([], {"A2": ["hat"]}), "FAIL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
