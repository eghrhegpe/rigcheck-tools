# -*- coding: utf-8 -*-
"""test_chain_defects.py — Chain 缺陷注入测试集（纯 Python，不跑 Blender）。

把锐评里已复现/已记录的事故固化成可执行反例，按全仓六条工程契约分组：
  Evidence   零样本不得判 PASS（零权重 / 有效顶点 0 / 无有效边）
  Space      坐标空间显式声明（网格世界→骨架局部；对象位移不串）
  Scope      覆盖范围显式（任意 .NNN 段、父链拓扑排序、未知侧不放过）
  Mutation   修改前判据可依赖可达性（中间零权重骨不删、环不炸）
  Execution  显式失败退出（无骨架抛 RuntimeError，由 main 转 rc 2）
  Regression 已记录事故（.003 截断、1e-6 假绿、分叉串联）各自有反例
"""
import sys
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if "bpy" not in sys.modules:
    sys.modules["bpy"] = types.ModuleType("bpy")
if "mathutils" not in sys.modules:
    _mu = types.ModuleType("mathutils")

    class _Vec(tuple):
        def __new__(cls, x=(0.0, 0.0, 0.0)):
            return tuple.__new__(cls, x)

    _mu.Vector = _Vec
    sys.modules["mathutils"] = _mu

from chain import resolve, full_chain, coverage, chain_verdict  # noqa: E402
from chain import chain_common as CC  # noqa: E402
from chain import chain_gate as G  # noqa: E402
from chain import chain_prune as P  # noqa: E402
from chain import chain_scan as S  # noqa: E402
from chain import chain_cov as V  # noqa: E402
from chain import chain_bones as B  # noqa: E402
from chain import chain_parent_audit as A  # noqa: E402


class _M4:
    """最小 4×4 矩阵替身：支持 np.array()、.inverted()、@。"""

    def __init__(self, m):
        self.m = np.array(m, dtype=np.float64)

    def inverted(self):
        return _M4(np.linalg.inv(self.m))

    def __matmul__(self, other):
        om = other.m if isinstance(other, _M4) else np.array(other, dtype=np.float64)
        return _M4(self.m @ om)

    def __array__(self, dtype=None):
        return self.m


def _T(x=0.0, y=0.0, z=0.0):
    M = np.eye(4)
    M[:3, 3] = (x, y, z)
    return _M4(M)


class _Verts:
    def __init__(self, co):
        self.co = np.asarray(co, dtype=np.float64).reshape(-1, 3)

    def __len__(self):
        return len(self.co)

    def foreach_get(self, key, out):
        assert key == "co"
        out[:] = self.co.reshape(-1)


class _Mesh:
    def __init__(self, co):
        self.vertices = _Verts(co)


class _Ob:
    def __init__(self, name, co=(0.0, 0.0, 0.0), loc=(0.0, 0.0, 0.0)):
        self.name = name
        self.type = "MESH"
        self.data = _Mesh(co)
        self.matrix_world = _T(*loc)
        self.modifiers = []


class _Bone:
    def __init__(self, name, parent=None, head=(0, 0, 0), tail=(0, 0, 1)):
        self.name = name
        self.parent = parent
        self.head_local = np.array(head, dtype=np.float64)
        self.tail_local = np.array(tail, dtype=np.float64)


class _Bones:
    def __init__(self, bones):
        self._d = {b.name: b for b in bones}

    def __iter__(self):
        return iter(self._d.values())

    def keys(self):
        return self._d.keys()

    def __getitem__(self, k):
        return self._d[k]

    def get(self, k):
        return self._d.get(k)


class _ArmData:
    def __init__(self, bones):
        self.bones = _Bones(bones)


class _Arm:
    def __init__(self, bones, loc=(0.0, 0.0, 0.0)):
        self.name = "Rig"
        self.type = "ARMATURE"
        self.data = _ArmData(bones)
        self.matrix_world = _T(*loc)


class TestEvidenceContract(unittest.TestCase):
    def test_zero_effective_edges_gives_no_row(self):
        # 只有 <2mm 极小边：gate 的 _rows 必须返回 None（旧版空集合直接算 0 并 PASS）
        P3 = np.array([[0.0, 0.0, 0.0], [0.0005, 0.0, 0.0], [0.0, 0.0005, 0.0]])
        E = np.array([[0, 1], [1, 2], [2, 0]])
        base = np.linalg.norm(P3[E[:, 0]] - P3[E[:, 1]], axis=1)
        self.assertIsNone(G._rows({"m": P3}, {"m": E}, {"m": base}, {"m": P3}, "m"))

    def test_tiny_weight_is_absent(self):
        geo = {"DEF-shin.L": (100.0, 0.0)}
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0}), np.array([[1e-6]]))
        self.assertEqual(chain_verdict(cov)[0], "CHAIN_ABSENT")

    def test_share_raw_threshold_not_rounded(self):
        # 5/100.7 = 0.04965：展示 round 成 0.05，但判定必须用原值 → CHAIN_BROKEN
        geo = {"DEF-shin.L": (100.0, 0.0), "DEF-shin.L.001": (0.0, -100.0)}
        W = np.zeros((110, 2))
        W[:10, 0] = 0.5
        W[10:, 1] = 0.957
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.001": 1}), W)
        self.assertEqual(cov[0]["share"], 0.05)
        self.assertLess(cov[0]["share_raw"], 0.05)
        self.assertEqual(chain_verdict(cov)[0], "CHAIN_BROKEN")


class TestSpaceContract(unittest.TestCase):
    def test_mesh_coords_world_and_armature_local(self):
        ob = _Ob("m", co=[(1.0, 2.0, 3.0)], loc=(0.5, 0.0, 0.0))
        arm = _Arm([], loc=(0.2, 0.0, 0.0))
        gw = CC.mesh_coords_world(ob)
        np.testing.assert_allclose(gw, [[1.5, 2.0, 3.0]])
        gl = CC.mesh_coords_in_space(ob, arm)
        np.testing.assert_allclose(gl, [[1.3, 2.0, 3.0]])
        self.assertIs(CC.armature_of_mesh(ob), None)

    def test_mesh_coords_in_space_object_rotation_invariant(self):
        # 网格对象与骨架同样旋转 90° 时，骨架局部坐标应与未旋转一致（隐式假设会失真）
        rot = np.array([[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        ob = _Ob("m", co=[(1.0, 0.0, 0.0)], loc=(0.0, 0.0, 0.0))
        ob.matrix_world = _M4(rot)
        arm = _Arm([], loc=(0.0, 0.0, 0.0))
        arm.matrix_world = _M4(rot)
        gl = CC.mesh_coords_in_space(ob, arm)
        np.testing.assert_allclose(gl, [[1.0, 0.0, 0.0]], atol=1e-9)


class TestScopeContract(unittest.TestCase):
    def test_parent_topology_orders_inverted_chain(self):
        # 倒置骨骼：子段 z 更高，按 z 排序会把子段排到父段前面；给父表后必须父在前
        geo = {"DEF-shin.L": (0.0, 100.0), "DEF-shin.L.001": (100.0, 150.0)}
        groups = {"DEF-shin.L": 0, "DEF-shin.L.001": 1}
        self.assertEqual([s["name"] for s in resolve("shin", "L", geo, groups)],
                         ["DEF-shin.L.001", "DEF-shin.L"])
        pm = {"DEF-shin.L": "", "DEF-shin.L.001": "DEF-shin.L"}
        self.assertEqual([s["name"] for s in resolve("shin", "L", geo, groups, parent_of=pm)],
                         ["DEF-shin.L", "DEF-shin.L.001"])

    def test_full_chain_parent_order_horizontal_leg(self):
        # 水平腿：四段 z 全相同，只有父表能排出 thigh→shin→foot→toe
        geo = {"DEF-thigh.L": (0, 0), "DEF-shin.L": (0, 0),
               "DEF-foot.L": (0, 0), "DEF-toe.L": (0, 0)}
        pm = {"DEF-thigh.L": "", "DEF-shin.L": "DEF-thigh.L",
              "DEF-foot.L": "DEF-shin.L", "DEF-toe.L": "DEF-foot.L"}
        segs = full_chain("L", geo, {n: i for i, n in enumerate(geo)}, parent_of=pm)
        self.assertEqual([s["name"] for s in segs],
                         ["DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-toe.L"])

    def test_weight_matrix_multi_unions_split_meshes(self):
        class _G:
            def __init__(self, i, n):
                self.index, self.name = i, n

        class _GE:
            def __init__(self, g, w):
                self.group, self.weight = g, w

        class _WV:
            def __init__(self, i, gs):
                self.index, self.groups = i, gs

        class _WO:
            def __init__(self, name, groups, verts):
                self.name = name
                self.vertex_groups = [_G(i, n) for i, n in enumerate(groups)]
                self.data = type("D", (), {"vertices": verts})()

        a = _WO("a", ["DEF-thigh.L"], [_WV(0, [_GE(0, 1.0)])])
        b = _WO("b", ["DEF-shin.L"], [_WV(0, [_GE(0, 0.5)])])
        order, W = CC.weight_matrix_multi([a, b])
        self.assertEqual(order, ["DEF-thigh.L", "DEF-shin.L"])
        np.testing.assert_allclose(W, [[1.0, 0.0], [0.0, 0.5]])
        # only 过滤列：值与不过滤时对应列逐元素一致，只少分配无关列（大资产省内存）
        order2, W2 = CC.weight_matrix_multi([a, b], only=["DEF-shin.L", "other"])
        self.assertEqual(order2, ["DEF-shin.L"])
        np.testing.assert_allclose(W2, [[0.0], [0.5]])
        # leg_chain_names：仅腿链四类两侧，不含无关骨/躯干
        arm2 = _Arm([_Bone(n) for n in ("DEF-thigh.L", "DEF-thigh.L.001", "DEF-toe.R",
                                         "DEF-spine.003", "hand.L")])
        self.assertEqual(set(CC.leg_chain_names(arm2)),
                         {"DEF-thigh.L", "DEF-thigh.L.001", "DEF-toe.R"})

    def test_leg_segments_include_any_suffix_in_parent_order(self):
        thigh = _Bone("DEF-shin.L", None, (0, 0, 0), (0, 0, 1))
        s1 = _Bone("DEF-shin.L.001", thigh, (0, 0, 1), (0, 0, 2))
        s4 = _Bone("DEF-shin.L.004", s1, (0, 0, 2), (0, 0, 3))
        arm = _Arm([thigh, s1, s4])
        segs = CC.leg_segments(arm, "L", world=False)
        self.assertEqual([n for n, _h, _t in segs],
                         ["DEF-shin.L", "DEF-shin.L.001", "DEF-shin.L.004"])
        # 世界空间：骨架对象整体位移 +10m 后，段头随之平移（不混用局部/世界）
        arm_w = _Arm([thigh, s1, s4], loc=(10.0, 0.0, 0.0))
        segs_w = CC.leg_segments(arm_w, "L", world=True)
        np.testing.assert_allclose(segs_w[0][1], [10.0, 0.0, 0.0])


class TestJointBandGeometry(unittest.TestCase):
    def test_deep_bent_joint_band_includes_surface_not_point_sphere(self):
        # 弯 90° 关节：父段 (0,0,0)->(100,0,0)，子段 (100,0,0)->(100,100,0)，单位 mm
        ha, ta, hb, tb = (0, 0, 0), (100, 0, 0), (100, 0, 0), (100, 100, 0)
        live_pts = [(100, y, 40) for y in (0, 30, 60, 90)] + [(100, y, -40) for y in (0, 30, 60, 90)]
        probes = [(120, 5, 30), (100, 0, 200), (120, 20, 0), (95, 0, 30)]
        P = np.array(live_pts + probes, dtype=float)
        live = np.zeros(len(P), dtype=bool)
        live[:len(live_pts)] = True
        mask, R = CC.joint_band(P, ha, ta, hb, tb, live, 10.0)
        self.assertAlmostEqual(R, 46.0, places=3)          # 40 * 1.15
        i = len(live_pts)
        # 皮肤点距关节点 36mm（旧关节球会漏）：弧长 ~0/5mm、径向 30~36mm ≤46 → 带内
        self.assertTrue(mask[i])
        # 同高但径向 200mm 的另一条腿/别处 → 径向 R 排除
        self.assertFalse(mask[i + 1])
        # 弧长 20mm 超出 band → 排除
        self.assertFalse(mask[i + 2])
        # 父段一侧弧长 -5mm → 带内
        self.assertTrue(mask[i + 3])

    def test_joint_band_empty_live_fallback_radius(self):
        P = np.array([[100.0, 0.0, 30.0], [100.0, 0.0, 200.0]])
        mask, R = CC.joint_band(P, (0, 0, 0), (100, 0, 0), (100, 0, 0), (100, 100, 0),
                                np.zeros(2, dtype=bool), 10.0)
        self.assertEqual(R, 40.0)                          # 空 live 退回 4×band
        self.assertTrue(mask[0])
        self.assertFalse(mask[1])


# 关节带的纯几何实现在 chain_common.joint_band；cov 已改用它。


class TestScanSeverity(unittest.TestCase):
    def test_unbalanced_is_warn_not_hard_fail(self):
        out = {"sides": {"L": {"shin": {"verdict": "CHAIN_UNBALANCED", "why": "x"},
                               "toe": {"verdict": "CHAIN_ABSENT", "why": "y"}},
                         "R": {"foot": {"verdict": "CHAIN_OK", "why": ""}}}}
        bad, warn = S.summarize(out)
        self.assertEqual([x[:3] for x in bad], [("L", "toe", "CHAIN_ABSENT")])
        self.assertEqual([x[:3] for x in warn], [("L", "shin", "CHAIN_UNBALANCED")])


class TestMutationContract(unittest.TestCase):
    def test_live_closure_keeps_zero_weight_ancestors(self):
        names = ["h01_1", "h01_2", "h01_3"]
        par = {"h01_1": "", "h01_2": "h01_1", "h01_3": "h01_2"}
        self.assertEqual(CC.live_closure(names, par, {"h01_3"}), {"h01_1", "h01_2", "h01_3"})
        self.assertEqual(P.select_dead(names, par, {"h01_3"}, set()), [])

    def test_live_closure_cycle_safe(self):
        names = ["a", "b", "h01_1"]
        par = {"a": "b", "b": "a", "h01_1": "a"}
        self.assertEqual(CC.live_closure(names, par, {"h01_1"}), {"a", "b", "h01_1"})
        self.assertEqual(CC.ancestors("h01_1", par), ["a", "b"])

    def test_protected_descendant_protects_ancestor(self):
        names = ["h02_1", "h02_2", "G06"]
        par = {"h02_1": "", "h02_2": "h02_1", "G06": "h02_2"}
        # G06 非模式骨（有引用）→ 活；其祖先 h02_1/h02_2 也必须保留
        self.assertEqual(P.select_dead(names, par, set(), set()), [])
        # 但若 h02 分支下无任何活锚点 → 仍可删
        names2 = ["h02_1", "h02_2"]
        par2 = {"h02_1": "", "h02_2": "h02_1"}
        self.assertEqual(P.select_dead(names2, par2, set(), set()), ["h02_1", "h02_2"])


class TestExecutionContract(unittest.TestCase):
    def test_scan_without_armature_raises(self):
        ob = _Ob("body", co=[(0, 0, 0)])
        with self.assertRaises(RuntimeError) as cm:
            S.scan(ob=ob)
        self.assertIn("CHAINSCAN-NO-ARM", str(cm.exception))

    def test_cov_without_armature_raises(self):
        ob = _Ob("body", co=[(0, 0, 0)])
        with self.assertRaises(RuntimeError) as cm:
            V.analyze(ob=ob)
        self.assertIn("CHAINCOV-NO-ARM", str(cm.exception))

    def _no_skinned_scene(self):
        # 场景里有 MESH 但都没挂 Armature 修改器（实战：lian_arm_v1.blend 未绑定部件场景）
        import bpy
        old = getattr(bpy, "data", None)
        bpy.data = types.SimpleNamespace(objects=[_Ob("tripo_part_0")], filepath="x.blend")
        return bpy, old

    @staticmethod
    def _restore_bpy(bpy, old):
        if old is None:
            del bpy.data
        else:
            bpy.data = old

    def test_scan_no_skinned_mesh_raises_runtime_not_valueerror(self):
        bpy, old = self._no_skinned_scene()
        try:
            with self.assertRaises(RuntimeError) as cm:
                S.scan()
            self.assertIn("CHAINSCAN-NO-MESH", str(cm.exception))
        finally:
            self._restore_bpy(bpy, old)

    def test_cov_no_skinned_mesh_raises_runtime_not_valueerror(self):
        bpy, old = self._no_skinned_scene()
        try:
            with self.assertRaises(RuntimeError) as cm:
                V.analyze()
            self.assertIn("CHAINCOV-NO-MESH", str(cm.exception))
        finally:
            self._restore_bpy(bpy, old)

    def test_parent_audit_impulse_must_be_chain_bone(self):
        # 标签写了不在链骨表里的 impulse_bone：必须显式报错，不能被全骨响应矩阵静默吞掉
        self.assertEqual(A.impulse_cfg_bad("G03_L", ["G04_L"], ["G01", "G03_L", "G04_L"],
                                           {"G01": 1, "G03_L": 1, "G04_L": 1}), [])
        bad = A.impulse_cfg_bad("G99", ["G04_L"], ["G03_L"], {"G03_L": 1, "G04_L": 1})
        self.assertIn("IMPULSE-MISSING G99", bad)
        bad2 = A.impulse_cfg_bad("X1", [], ["G03_L"], {"G03_L": 1, "X1": 1})
        self.assertIn("IMPULSE-NOT-IN-CHAIN X1", bad2)
        bad3 = A.impulse_cfg_bad("", ["G44"], ["G03_L"], {"G03_L": 1})
        self.assertIn("FORK-MISSING G44", bad3)

    def test_bind_part_rejects_duplicate_bind_bones(self):
        # 重复 --bind-bones 会让同名顶点组被 new 两次（第二组被改名 .001）→ 权重和/校验混乱，建组前显式拒绝
        with self.assertRaises(SystemExit) as cm:
            B.bind_part(None, None, ["G01"], {"G01": (0, 0, 0)}, ["G01", "G01"])
        self.assertIn("重复", str(cm.exception))

    def test_bind_part_rejects_unknown_bind_bone(self):
        # --bind-bones 里有不在本次 --chain 里的名字：必须在动 OB/权重前显式失败（不再静默过滤）
        with self.assertRaises(SystemExit) as cm:
            B.bind_part(None, None, ["G01"], {"G01": (0, 0, 0)}, ["G01", "G02"])
        self.assertIn("CHAIN-BIND", str(cm.exception))

    def test_gate_applied_strength_readback(self):
        class _Q:
            def __init__(self, w):
                self.w = w

        class _E:
            pass

        class _PB:
            rotation_mode = "QUATERNION"

            def __init__(self, w):
                self.rotation_quaternion = _Q(w)

        class _Pose:
            bones = {"a": _PB(np.cos(np.radians(5.0))), "b": _PB(np.cos(np.radians(10.0)))}

        class _A:
            pose = _Pose()

        got = G._applied_strength_deg(_A(), ["a", "b", "missing"])
        self.assertAlmostEqual(got, 30.0, places=2)


class TestRegressionContract(unittest.TestCase):
    def test_incident_004_suffix_truncation(self):
        geo = {"DEF-shin.L": (100.0, 0.0), "DEF-shin.L.004": (0.0, -100.0)}
        W = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.004": 1}), W)
        self.assertIn("DEF-shin.L.004", [r["name"] for r in cov])
        v, why = chain_verdict(cov)
        self.assertEqual(v, "CHAIN_BROKEN")
        self.assertIn("DEF-shin.L.004", why)

    def test_incident_fork_serial_detected(self):
        want = {"G03": "", "G04": "G03", "G05": "G03"}
        serial = {"G03": {"G04", "G05"}, "G04": {"G05"}, "G05": set()}
        miss, extra = CC.response_mismatches(serial, want, ["G03", "G04", "G05"])
        self.assertEqual(miss, [])
        self.assertEqual(extra, [("G04", "G05")])
        self.assertEqual(CC.sibling_leaks(serial, ("G04", "G05")), [("G04", "G05")])

    def test_incident_constraint_crosstalk_detected(self):
        # 参照拓扑 G03→{G04,G05}；实际扰动 G05 却带动 G04（约束串扰）→ 必须报 extra
        want = {"G03": "", "G04": "G03", "G05": "G03"}
        crosstalk = {"G03": {"G04", "G05"}, "G04": set(), "G05": {"G04"}}
        _miss, extra = CC.response_mismatches(crosstalk, want, ["G03", "G04", "G05"])
        self.assertEqual(extra, [("G05", "G04")])


if __name__ == "__main__":
    unittest.main()