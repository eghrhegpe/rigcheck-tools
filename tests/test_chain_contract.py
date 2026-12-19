# -*- coding: utf-8 -*-
"""test_chain_contract.py — Chain 锐评整改的纯 Python 回归（不跑 Blender）。

覆盖（每条对应锐评里一个实际复现的缺陷）：
  - resolve 不再截断在 .003（.004 段被发现，缺权即 CHAIN_BROKEN）；
  - 极小权重 / 有效覆盖顶点为 0 → CHAIN_ABSENT（旧版 CHAIN_OK）；
  - 占比阈值用原始 share_raw 判定（旧版先 round 到三位再比）；
  - chain_prune.select_dead：依赖可达性，中间零权重祖先不删、受保护骨及其祖先不删；
  - chain_gate：GLB JSON chunk 直读、真实边界提取、邻域格子跨件配对（量化边界不漏配）、
    切缝 max/p99 双判据、静息基线与增量；
  - chain_bones：_seg_d 与输出覆盖输入保护；chain_parent_audit 的响应矩阵判据纯函数。
"""
import json
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if "bpy" not in sys.modules:                 # chain_gate / chain_prune 顶层 import bpy
    sys.modules["bpy"] = types.ModuleType("bpy")
if "mathutils" not in sys.modules:           # chain_bones 顶层 from mathutils import Vector
    _mu = types.ModuleType("mathutils")

    class _Vec(tuple):
        def __new__(cls, x=(0.0, 0.0, 0.0)):
            return tuple.__new__(cls, x)

    _mu.Vector = _Vec
    sys.modules["mathutils"] = _mu

from chain import resolve, coverage, chain_verdict, full_chain  # noqa: E402
from chain import chain_common as CC  # noqa: E402
from chain import chain_gate as G  # noqa: E402
from chain import chain_prune as P  # noqa: E402
from chain import chain_bones as B  # noqa: E402


class TestResolveContract(unittest.TestCase):
    def test_suffix_beyond_003_is_discovered(self):
        geo = {"DEF-shin.L": (100.0, 0.0), "DEF-shin.L.004": (0.0, -100.0)}
        segs = resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.004": 1})
        self.assertEqual([s["name"] for s in segs], ["DEF-shin.L", "DEF-shin.L.004"])
        W = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
        v, why = chain_verdict(coverage(segs, W))
        self.assertEqual(v, "CHAIN_BROKEN", why)
        self.assertIn("DEF-shin.L.004", why)

    def test_tiny_weight_is_not_ok(self):
        geo = {"DEF-shin.L": (100.0, 0.0)}
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0}), np.array([[0.000001]]))
        self.assertEqual(cov[0]["verts"], 0)
        self.assertEqual(chain_verdict(cov)[0], "CHAIN_ABSENT")

    def test_zero_effective_vertices_is_not_ok(self):
        geo = {"DEF-shin.L": (100.0, 0.0), "DEF-shin.L.001": (0.0, -100.0)}
        W = np.full((5, 2), 0.02)            # 每顶点都 <=0.05 → 有效覆盖顶点 0
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.001": 1}), W)
        self.assertEqual(sum(r["verts"] for r in cov), 0)
        self.assertEqual(chain_verdict(cov)[0], "CHAIN_ABSENT")

    def test_share_threshold_uses_raw_precision(self):
        # 10 顶点 ×0.5 = 5；100 顶点 ×0.957 = 95.7 → raw share=5/100.7≈0.04965 < 0.05
        # 旧版 round(...,3)=0.05，不过 <0.05 → 漏判；新版按 raw 判 CHAIN_BROKEN
        geo = {"DEF-shin.L": (100.0, 0.0), "DEF-shin.L.001": (0.0, -100.0)}
        W = np.zeros((110, 2))
        W[:10, 0] = 0.5
        W[10:, 1] = 0.957
        cov = coverage(resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.001": 1}), W)
        self.assertEqual(cov[0]["share"], 0.05)          # 展示值四舍五入到 0.05
        self.assertLess(cov[0]["share_raw"], 0.05)       # 判定值仍是原始精度
        self.assertEqual(chain_verdict(cov)[0], "CHAIN_BROKEN")

    def test_full_chain_includes_fourth_suffix(self):
        geo = {"DEF-thigh.L": (600.0, 450.0), "DEF-shin.L": (450.0, 250.0),
               "DEF-shin.L.001": (250.0, 120.0), "DEF-shin.L.002": (120.0, 60.0),
               "DEF-shin.L.003": (60.0, 30.0), "DEF-shin.L.004": (30.0, 0.0)}
        ch = full_chain("L", geo, {n: i for i, n in enumerate(geo)})
        self.assertIn("DEF-shin.L.004", [s["name"] for s in ch])
        zs = [s["top"] for s in ch]
        self.assertEqual(zs, sorted(zs, reverse=True))


class TestGraphHelpers(unittest.TestCase):
    def test_descendants(self):
        par = {"A": "", "B": "A", "C": "A", "D": "B"}
        self.assertEqual(set(CC.descendants("A", par)), {"B", "C", "D"})
        self.assertEqual(CC.descendants("C", par), [])

    def test_response_matrix_detects_wrong_fork(self):
        # 参照拓扑：G03 是 G04/G05 的共同父（兄弟）
        want = {"G03": "", "G04": "G03", "G05": "G03"}
        names = ["G03", "G04", "G05"]
        good = {"G03": {"G04", "G05"}, "G04": set(), "G05": set()}
        self.assertEqual(CC.response_mismatches(good, want, names), ([], []))
        self.assertEqual(CC.sibling_leaks(good, ("G04", "G05")), [])
        # 错误串联 G03→G04→G05：扰动 G04 会带动 G05 → 多余响应 + 兄弟串扰
        serial = {"G03": {"G04", "G05"}, "G04": {"G05"}, "G05": set()}
        miss, extra = CC.response_mismatches(serial, want, names)
        self.assertEqual(miss, [])
        self.assertEqual(extra, [("G04", "G05")])
        self.assertEqual(CC.sibling_leaks(serial, ("G04", "G05")), [("G04", "G05")])

    def test_discover_seg_names_generic(self):
        names = ["DEF-shin.L", "DEF-shin.L.002", "DEF-shin.L.001", "DEF-shin.R", "DEF-foot.L"]
        self.assertEqual(CC.discover_seg_names("shin", "L", names),
                         ["DEF-shin.L", "DEF-shin.L.001", "DEF-shin.L.002"])


class TestPruneReachability(unittest.TestCase):
    def test_zero_weight_intermediate_ancestor_kept(self):
        names = ["h01_1", "h01_2", "h01_3"]
        par = {"h01_1": "", "h01_2": "h01_1", "h01_3": "h01_2"}
        # 只有末端有直接权重：两个零权重祖先必须保活
        self.assertEqual(P.select_dead(names, par, {"h01_3"}, set()), [])

    def test_leaf_without_weight_dead(self):
        names = ["h01_1", "h01_2"]
        par = {"h01_1": "", "h01_2": "h01_1"}
        self.assertEqual(P.select_dead(names, par, {"h01_1"}, set()), ["h01_2"])

    def test_non_pattern_never_dead(self):
        self.assertEqual(P.select_dead(["DEF-foo"], {"DEF-foo": ""}, set(), set()), [])

    def test_protected_keeps_ancestors(self):
        names = ["h02_1", "h02_2"]
        par = {"h02_1": "", "h02_2": "h02_1"}
        self.assertEqual(P.select_dead(names, par, set(), {"h02_2"}), [])

    def test_sibling_branch_independent(self):
        names = ["root", "h03_1", "h03_2", "h04_1"]
        par = {"root": "", "h03_1": "root", "h03_2": "h03_1", "h04_1": "root"}
        self.assertEqual(P.select_dead(names, par, {"h03_1"}, set()), ["h03_2", "h04_1"])


class _V:
    pass


class _P:
    def __init__(self, vs):
        self.vertices = tuple(vs)


class _Me:
    def __init__(self, nv, polys):
        self.vertices = [_V() for _ in range(nv)]
        self.polygons = [_P(p) for p in polys]


class _Ob:
    def __init__(self, name, nv, polys):
        self.name = name
        self.data = _Me(nv, polys)


class TestGateContract(unittest.TestCase):
    def _glb(self, js):
        raw = json.dumps(js).encode("utf-8")
        pad = (4 - len(raw) % 4) % 4
        raw += b" " * pad
        body = struct.pack("<I4s", len(raw), b"JSON") + raw
        return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body

    def test_glb_json_chunk_and_weight_report(self):
        js = {
            "accessors": [{"componentType": 5126, "normalized": False},
                          {"componentType": 5121, "normalized": True}],
            "skins": [{"joints": [0, 1]}],
            "meshes": [{"primitives": [{
                "attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 0,
                               "JOINTS_1": 1, "WEIGHTS_1": 1}}]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.glb"
            p.write_bytes(self._glb(js))
            got = G.glb_json(str(p))
            self.assertEqual(got["skins"][0]["joints"], [0, 1])
            rep = G.glb_weight_report(got)
            self.assertTrue(rep["has_joints_1"])
            self.assertEqual(rep["joint_sets"], ["JOINTS_0", "JOINTS_1"])
            self.assertEqual(rep["weight_sets"]["WEIGHTS_0"], [(5126, False)])
            self.assertEqual(rep["weight_sets"]["WEIGHTS_1"], [(5121, True)])

    def test_glb_json_rejects_non_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.glb"
            p.write_bytes(b"not a glb file at all")
            with self.assertRaises(ValueError):
                G.glb_json(str(p))

    def test_boundary_extraction(self):
        # 两片共边三角形 (0,1,2)+(1,2,3)：共享边 (1,2) 不是边界，其余 4 条是
        ob = _Ob("m", 4, [(0, 1, 2), (1, 2, 3)])
        mask, be = G._boundary(ob)
        self.assertEqual(sorted(be), [(0, 1), (0, 2), (1, 3), (2, 3)])
        self.assertTrue(mask.all())

    def test_boundary_closed_mesh_none(self):
        cube_v = 8
        quads = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        mask, be = G._boundary(_Ob("cube", cube_v, quads))
        self.assertEqual(be, [])
        self.assertFalse(mask.any())

    def test_seam_pairs_cross_cell_boundary(self):
        # 两点仅差 2e-11 m，但分居 1e-4 格子两侧（旧版 np.round(P*10000) 落不同桶会漏配）
        tol = 1e-4
        P = np.array([[1.499999e-4, 0.0, 0.0], [1.500001e-4, 0.0, 0.0]])
        owner = np.array([0, 1])
        i0, i1, dm = G.seam_pairs(P, owner, np.array([True, True]), tol)
        self.assertEqual(len(i0), 1)
        self.assertLess(dm[0], 1e-4)

    def test_seam_pairs_different_tolerance(self):
        P = np.array([[0.0, 0.0, 0.0], [0.001, 0.0, 0.0]])   # 1mm 间距
        owner = np.array([0, 1])
        i0, _, _ = G.seam_pairs(P, owner, np.array([True, True]), 5e-5)   # 0.05mm 容差
        self.assertEqual(len(i0), 0)

    def test_seam_setup_and_pose_metrics(self):
        # 两张相邻四边形共边 x=1（顶点重复但属于不同件）
        A = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
        Bv = np.array([[1, 0, 0], [2, 0, 0], [2, 1, 0], [1, 1, 0]], dtype=float)
        oa = _Ob("A", 4, [(0, 1, 2, 3)])
        ob = _Ob("B", 4, [(0, 1, 2, 3)])
        rest = {"A": A, "B": Bv}
        setup = G._seam_setup(rest, ["A", "B"], 0.05, [oa, ob])
        self.assertIsNotNone(setup)
        self.assertEqual(len(setup["i0"]), 2)              # 共享边两端点各一对
        self.assertLess(float(setup["rest_d"].max()), 1e-6)
        # 静息（未变形）→ 零裂口
        r0 = G._seam_now(np.concatenate([A, Bv]), setup)
        self.assertEqual(r0["seam_max_mm"], 0.0)
        self.assertEqual(r0["seam_gt1"], 0)
        # 件 B 沿 z 平移 3mm（4 个顶点都动，但只有共享边的两顶点配对）→ 裂口 3mm
        Bp = Bv + np.array([0.0, 0.0, 0.003])
        r1 = G._seam_now(np.concatenate([A, Bp]), setup)
        self.assertAlmostEqual(r1["seam_max_mm"], 3.0, places=2)
        self.assertAlmostEqual(r1["seam_delta_max_mm"], 3.0, places=2)
        self.assertEqual(r1["seam_gt1"], 2)
        self.assertGreater(r1["seam_open_len_mm"], 0.0)
        self.assertGreater(r1["seam_open_area_mm2"], 0.0)
        # 静息已有 0.5mm 间隙的接缝：rest 基线被记录，增量单列
        Bq = Bv + np.array([0.0, 0.0, 0.0005])
        setup2 = G._seam_setup({"A": A, "B": Bq}, ["A", "B"], 1.0, [oa, ob])
        self.assertIsNotNone(setup2)
        self.assertAlmostEqual(float(setup2["rest_d"].max()), 0.5, places=2)
        r2 = G._seam_now(np.concatenate([A, Bq]), setup2)
        self.assertAlmostEqual(r2["seam_rest_max_mm"], 0.5, places=2)
        self.assertLess(r2["seam_delta_max_mm"], 1e-6)

    def test_seam_no_pairs_returns_none(self):
        A = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
        Bv = A + np.array([10.0, 0.0, 0.0])
        oa = _Ob("A", 4, [(0, 1, 2, 3)])
        ob = _Ob("B", 4, [(0, 1, 2, 3)])
        self.assertIsNone(G._seam_setup({"A": A, "B": Bv}, ["A", "B"], 0.05, [oa, ob]))

    def test_seam_is_bad_uses_max_too(self):
        # p99 未过 2.0 但 max 4.5 > 2×2.0：局部极端裂口不得被 p99 掩盖
        self.assertTrue(G.seam_is_bad({"seam_p99_mm": 1.0, "seam_max_mm": 4.5}, 2.0))
        self.assertFalse(G.seam_is_bad({"seam_p99_mm": 1.0, "seam_max_mm": 3.5}, 2.0))
        self.assertTrue(G.seam_is_bad({"seam_p99_mm": 2.5, "seam_max_mm": 3.0}, 2.0))
        self.assertFalse(G.seam_is_bad({}, 2.0))


class TestBonesHelpers(unittest.TestCase):
    def test_seg_d(self):
        class V:
            def __init__(self, x, y, z):
                self.t = (x, y, z)
            def __sub__(self, o): return V(*(a - b for a, b in zip(self.t, o.t)))
            def __add__(self, o): return V(*(a + b for a, b in zip(self.t, o.t)))
            @property
            def length(self): return sum(x * x for x in self.t) ** 0.5
            @property
            def length_squared(self): return sum(x * x for x in self.t)
            def dot(self, o): return sum(a * b for a, b in zip(self.t, o.t))
            def __mul__(self, k): return V(*(x * k for x in self.t))
        d = B._seg_d(V(0.5, 1.0, 0.0), V(0, 0, 0), V(1, 0, 0))
        self.assertAlmostEqual(d, 1.0)

    def test_main_refuses_overwrite_before_touching_ref(self):
        # 输出与输入同一路径：必须在 import pmx 之前就拒绝
        with self.assertRaises(SystemExit) as cm:
            B.main(["/tmp/in_x.blend", "/tmp/in_x.blend", "/nonexistent.pmx", "--chain", "a:b"])
        self.assertIn("覆盖", str(cm.exception))


if __name__ == "__main__":
    unittest.main()