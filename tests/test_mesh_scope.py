# -*- coding: utf-8 -*-
"""core.mesh_scope — 角色级 MeshScope（纯逻辑，不跑 bpy）。

覆盖 P0 多网格适配的七类风险 + 选择模式/确定性：
  - 多网格同骨架全部纳入，辅助体不算；
  - 未绑定网格不被吞进角色作用域；
  - 按材质拆分的同身体区域不能被误拆成语义部件（材质仅作辅助信息）；
  - 小网格不能被大网格掩盖（per-mesh/part 计数都保留）；
  - 打乱对象/输入顺序，结果与 source_hash 必须一致；
  - 多骨架按绑定顶点总数选主骨架；
  - 空作用域不抛异常，返回空摘要。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import mesh_scope as MS


class _Arm:
    def __init__(self, name, nbones=3):
        self.name = name
        self.type = "ARMATURE"
        self.data = type("D", (), {"bones": [None] * nbones})()


class _Mod:
    def __init__(self, obj, typ="ARMATURE"):
        self.type = typ
        self.object = obj


class _Co:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z

    def __iter__(self):
        return iter((self.x, self.y, self.z))


class _Group:
    def __init__(self, group, weight):
        self.group, self.weight = group, weight


class _Vert:
    def __init__(self, co, groups):
        self.co = _Co(*co)
        self.groups = [_Group(g, w) for g, w in groups]


class _Mesh:
    def __init__(self, name, verts, arm=None, mats=(), vgroups=(), mods=True):
        self.name = name
        self.type = "MESH"
        self.matrix_world = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        self.data = type("D", (), {
            "vertices": [_Vert(co, gr) for co, gr in verts],
            "materials": [type("M", (), {"name": n})() for n in mats],
        })()
        self.vertex_groups = [type("VG", (), {"index": i, "name": n})()
                              for i, n in enumerate(vgroups)]
        self.modifiers = [_Mod(arm)] if (mods and arm is not None) else []


def _mesh(name, n, bone, arm, y=0.0, z=0.5, extra_bones=(), mats=(), mods=True):
    verts = []
    for i in range(n):
        grp = [(0, 1.0)] if i % 2 == 0 else [(1, 1.0)]
        verts.append(((0.0, y, z + i * 0.001), grp))
    vg = (bone, extra_bones[0]) if extra_bones else (bone, bone)
    return _Mesh(name, verts, arm=arm, mats=mats, vgroups=vg, mods=mods)


class TestDiscoverAndScope(unittest.TestCase):
    def test_multiple_meshes_same_rig_all_bound(self):
        arm = _Arm("RIG")
        a = _mesh("body", 100, "DEF-spine.L", arm)
        b = _mesh("hair", 20, "DEF-hair.001", arm)
        c = _mesh("skirt", 30, "DEF-skirt.001", arm)
        wgt = _mesh("WGT-ctrl", 999, "DEF-spine.L", arm)
        sc = MS.build_mesh_scope([a, arm, b, wgt, c], arm, mode=MS.MODE_ALL_BOUND)
        self.assertEqual([m.name for m in sc.meshes], ["body", "hair", "skirt"])
        self.assertEqual([m.name for m in MS.discover_meshes([a, arm, b, wgt, c], arm)],
                         ["body", "hair", "skirt"])
        self.assertEqual(sc.vertex_counts, {"body": 100, "hair": 20, "skirt": 30})
        self.assertEqual(sc.summary()["meshes"], 3)

    def test_ignore_unbound_meshes(self):
        arm = _Arm("RIG")
        bound = _mesh("body", 10, "DEF-spine.L", arm)
        loose = _mesh("prop", 50, "DEF-spine.L", arm, mods=False)
        other_arm = _Arm("OTHER")
        foreign = _mesh("hat", 15, "DEF-spine.L", other_arm)
        sc = MS.build_mesh_scope([arm, bound, loose, foreign], arm, mode=MS.MODE_ALL_BOUND)
        self.assertEqual([m.name for m in sc.meshes], ["body"])
        self.assertIn("prop", sc.unbound)
        self.assertEqual(sc.other_arm, {"OTHER": ["hat"]})

    def test_material_split_same_body_not_split_semantically(self):
        arm = _Arm("RIG")
        # lena 的真实形态：同一身体区域因材质拆成 arm_L_material / arm_R_material
        a = _mesh("arm_L_material", 40, "DEF-upper_arm.L", arm, y=0.2, mats=("skin_L",))
        b = _mesh("arm_R_material", 40, "DEF-upper_arm.R", arm, y=-0.2, mats=("skin_R",))
        sc = MS.build_mesh_scope([a, b, arm], arm, mode=MS.MODE_SEMANTIC_GROUP)
        self.assertEqual([m.name for m in sc.meshes], ["arm_L_material", "arm_R_material"])
        self.assertEqual(len(sc.mesh_groups), 1,
                         "材质不同不应把同一语义区拆成多组: %r" % (sc.mesh_groups,))
        self.assertEqual(len(sc.material_regions["arm_L_material"]), 1)

    def test_small_mesh_not_dropped_or_hidden(self):
        arm = _Arm("RIG")
        big = _mesh("body", 500, "DEF-spine.L", arm)
        tiny = _mesh("hairpin", 3, "DEF-head", arm)
        sc = MS.build_mesh_scope([big, tiny, arm], arm, mode=MS.MODE_ALL_BOUND)
        self.assertIn("hairpin", sc.vertex_counts)
        self.assertEqual(sc.vertex_counts["hairpin"], 3)
        parts = sc.summary()["parts"]
        total = sum(p["vertex_count"] for p in parts.values())
        self.assertEqual(total, 503)
        self.assertTrue(any("hairpin" in p["meshes"] for p in parts.values()))
        # largest 模式仍兼容旧单网格口径，只选最大
        old = MS.build_mesh_scope([big, tiny, arm], arm, mode=MS.MODE_LARGEST)
        self.assertEqual([m.name for m in old.meshes], ["body"])

    def test_mesh_order_independent(self):
        arm = _Arm("RIG")
        a = _mesh("a_body", 20, "DEF-spine.L", arm)
        b = _mesh("b_hair", 10, "DEF-hair", arm)
        c = _mesh("c_cloth", 15, "DEF-skirt.001", arm)
        s1 = MS.build_mesh_scope([a, b, c, arm], arm, mode=MS.MODE_SEMANTIC_GROUP)
        s2 = MS.build_mesh_scope([c, arm, a, b], arm, mode=MS.MODE_SEMANTIC_GROUP)
        self.assertEqual([m.name for m in s1.meshes], [m.name for m in s2.meshes])
        self.assertEqual(s1.mesh_groups, s2.mesh_groups)
        self.assertEqual(s1.source_hash, s2.source_hash)
        self.assertEqual(s1.summary(), s2.summary())

    def test_multiple_armatures_picks_most_bound_vertices(self):
        a1, a2 = _Arm("BODY_RIG", 5), _Arm("HAT_RIG", 9)
        body = _mesh("body", 300, "DEF-spine.L", a1)
        hat = _mesh("hat", 20, "DEF-head", a2)
        pin = _mesh("pin", 10, "DEF-head", a2)
        sc = MS.build_mesh_scope([a1, a2, hat, pin, body], None, mode=MS.MODE_ALL_BOUND)
        self.assertIs(sc.armature, a1)
        self.assertEqual([m.name for m in sc.meshes], ["body"])
        self.assertEqual(sc.other_arm, {"HAT_RIG": ["hat", "pin"]})

    def test_empty_mesh_scope(self):
        arm = _Arm("RIG")
        sc = MS.build_mesh_scope([arm], arm, mode=MS.MODE_ALL_BOUND)
        self.assertEqual(sc.meshes, [])
        self.assertEqual(sc.mesh_groups, {})
        self.assertEqual(sc.source_hash, "")
        s = sc.summary()
        self.assertEqual(s["meshes"], 0)
        self.assertEqual(s["parts"], {})
        empty = MS.build_mesh_scope([], None, mode=MS.MODE_ALL_BOUND)
        self.assertIsNone(empty.armature)
        self.assertEqual(empty.summary()["groups"], 0)


class TestPartsAndModes(unittest.TestCase):
    def test_semantic_parts(self):
        arm = _Arm("RIG")
        body = _mesh("body_hi_material", 40, "DEF-spine.L", arm, mats=("body_hi",))
        hair = _mesh("hair_back", 30, "DEF-hair.001", arm)
        cloth = _mesh("cloth_skirt_material", 25, "DEF-skirt.001", arm)
        acc = _mesh("glasses", 8, "DEF-head", arm)
        sc = MS.build_mesh_scope([body, hair, cloth, acc, arm], arm, mode=MS.MODE_ALL_BOUND)
        parts = sc.summary()["parts"]
        self.assertEqual(set(parts), {"body", "hair", "clothing", "accessories"})
        self.assertEqual(parts["body"]["meshes"], ["body_hi_material"])
        self.assertEqual(parts["hair"]["vertex_count"], 30)
        self.assertEqual(parts["clothing"]["meshes"], ["cloth_skirt_material"])
        self.assertEqual(parts["accessories"]["meshes"], ["glasses"])

    def test_to_dict_is_json_friendly_and_stable(self):
        arm = _Arm("RIG")
        body = _mesh("body", 12, "DEF-spine.L", arm)
        sc = MS.build_mesh_scope([arm, body], arm, mode=MS.MODE_ALL_BOUND)
        d = sc.to_dict()
        import json
        json.dumps(d, ensure_ascii=False)
        self.assertEqual(d["scope"], MS.MODE_ALL_BOUND)
        self.assertEqual(d["armature"], "RIG")
        self.assertIn("source_hash", d)
        self.assertIn("bounds", d)


def main():
    import unittest as _ut
    suite = _ut.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = _ut.TextTestRunner(verbosity=2).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
