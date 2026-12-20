# -*- coding: utf-8 -*-
"""test_geo_readout.py — 两条几何读数「数出来但数不可信」的合成钉死（R38-F44/F48/F49）

三条病根（都不需要开 Blender，纯 numpy + 手写 GLB）：

  **F44** `selfint_peek.sweep_pairs` 每三角形候选对上限 4000，撞限后**静默丢弃**
  后续候选。密集穿插区（一个大三角的 AABB 罩住几千个小三角）正是第一个被丢的，
  于是 `selfint_pairs / same_part / cross_part / rate_per_1k_tris / depth_max_mm`
  一律低估，而报告看不出「数不全」。现在 `sweep_pairs` 返回 `(pairs, truncated)`，
  报告带 `truncated_tris / candidate_pairs_cap / readout_truncated`。

  **F48** `glb_uv_overlap_peek.overlap_area` 的 SAT：`s1` 用循环变量 `A/B` 投影，
  遍历 t2 的边时 A/B 已变成 t2 → `s1` 与 `s2` 逐字相同，后 3 条分离轴恒重叠、
  零区分力。SAT 实际只用 t1 的 3 条轴 → 共顶点/共边的邻接对 5.8% 判成重叠
  （`clip_area == 0` 的假阳）。本文件用固定反例 + 随机种子族钉住「bool ⇒ 面积 > 0」。

  **F49** `utilization = total_area / 1.0` 不按 bbox 归一：UV 只铺 0–0.5 的合法件
  报 0.25（真铺满度 1.0），多材质各自铺满 [0,1]² 的件报 >1。现在拆成
  `area_in_unit_square`（分母 1.0，绝对值）与 `utilization`（分母 uv_bbox 面积，
  真铺满度），逐材质另给 `fill_ratio`。

跑法：`python _rigcheck\\test_geo_readout.py`（`run.py selftest` 自动收录）
"""
import json
import os
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.glb import glb_uv_overlap_peek as uv    # noqa: E402
from mesh import mesh_selfint_peek as si  # noqa: E402
import numpy as np  # noqa: E402


# ────────────────────────────────────────────────────────────── 合成夹具
def _make_glb(prim_data):
    """prim_data: [(material_idx, [((u,v)*3, (x,y,z)*3), ...])] → 最小 GLB bytes。

    每 primitive 自带 3 条 accessor（TEXCOORD_0 / POSITION / indices），顶点不复用
    （三角形各占自己的 3 个点），世界坐标由调用方给（镜像壳判据要看位置键）。
    """
    buf = bytearray()
    accs, views, prims = [], [], []

    def _acc(vals, fmt, ctype, atype, ncomp):
        off = len(buf)
        buf.extend(struct.pack("<" + fmt * len(vals), *vals))
        while len(buf) % 4:
            buf.append(0)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(buf) - off})
        accs.append({"bufferView": len(views) - 1, "componentType": ctype,
                     "count": len(vals) // ncomp, "type": atype})
        return len(accs) - 1

    for mat, tris in prim_data:
        uv_v, pos_v = [], []
        for uvs, ps in tris:
            uv_v.extend(c for p in uvs for c in p)
            pos_v.extend(c for p in ps for c in p)
        a_uv = _acc(uv_v, "f", 5126, "VEC2", 2)
        a_pos = _acc(pos_v, "f", 5126, "VEC3", 3)
        a_idx = _acc(list(range(len(tris) * 3)), "I", 5125, "SCALAR", 1)
        prims.append({"attributes": {"POSITION": a_pos, "TEXCOORD_0": a_uv},
                      "indices": a_idx, "material": mat})
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}], "meshes": [{"primitives": prims}],
        "materials": [{"name": f"m{i}"} for i in range(len(prim_data))],
        "accessors": accs, "bufferViews": views,
        "buffers": [{"byteLength": len(buf)}],
    }
    js = json.dumps(gltf).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    bin2 = bytes(buf) + b"\x00" * ((4 - len(buf) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin2)
    return (struct.pack("<III", 0x46546C67, 2, total)
            + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(bin2), 0x004E4942) + bin2)


def _tri(a, b, c, z=0.0):
    """UV 三角形 + 世界位置（z 分不同就不算镜像壳）。"""
    return ((a, b, c), ((a[0], a[1], z), (b[0], b[1], z), (c[0], c[1], z)))


def _fill(u0, v0, u1, v1, z=0.0):
    """铺满给定 UV 矩形的两个三角形，总面积 = (u1-u0)*(v1-v0)。"""
    return [_tri((u0, v0), (u1, v0), (u1, v1), z), _tri((u0, v0), (u1, v1), (u0, v1), z)]


def _probe_glb(prim_data):
    """写临时 GLB → 跑 uv.probe → 返回读数；临时文件自动清。"""
    data = _make_glb(prim_data)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "t.glb"
        p.write_bytes(data)
        return uv.probe(str(p))


# ────────────────────────────────────────────────────────────── F44：截断可见
class TestSweepPairsTruncation(unittest.TestCase):
    """R38-F44：候选对上限撞限后必须**进读数**，不能静默低估。"""

    def test_returns_pair_and_truncation_count(self):
        """签名契约：返回 (pairs, truncated)，不再是裸数组。"""
        lo = np.zeros((4, 3)); hi = np.ones((4, 3))
        out = si.sweep_pairs(lo, hi)
        self.assertIsInstance(out, tuple, "sweep_pairs 必须回 (pairs, truncated)")
        pairs, trunc = out
        self.assertEqual(len(pairs), 6, "4 个同 AABB 三角 → C(4,2)=6 对")
        self.assertEqual(trunc, 0, "没撞上限不得报截断")

    def test_truncation_is_counted_not_silent(self):
        """8 个同 AABB 三角、上限 3 → 必须报截断，且 pairs 少于全量 C(8,2)=28。"""
        lo = np.zeros((8, 3)); hi = np.ones((8, 3))
        pairs, trunc = si.sweep_pairs(lo, hi, max_pairs_per_tri=3)
        self.assertGreaterEqual(trunc, 1, "撞上限的三角形必须被数出来")
        self.assertLess(len(pairs), 28, "截断后的 pairs 必然少于全量")
        self.assertGreaterEqual(len(pairs), 3, "截断前至少收满上限")

    def test_exact_cap_with_window_end_is_not_truncation(self):
        """恰好收满上限但窗口已尽 → 不报截断（不制造假警报）。"""
        lo = np.zeros((4, 3)); hi = np.ones((4, 3))
        _, trunc = si.sweep_pairs(lo, hi, max_pairs_per_tri=3)
        self.assertEqual(trunc, 0, "i=0 收满 3 对时窗口刚好结束，没有候选被丢")

    def test_big_triangle_covering_many_small_ones(self):
        """真实形态：1 个大三角罩住 20 个互不重叠的小三角 → 只有大三角的候选被截。"""
        lo = np.zeros((21, 3)); hi = np.zeros((21, 3))
        lo[0], hi[0] = -1.0, 1.0                     # 大三角：AABB 罩全场
        for k in range(1, 21):                       # 小三角沿 x 排开，彼此 AABB 不相交
            lo[k] = (0.05 * k, 0.0, 0.0)
            hi[k] = (0.05 * k + 0.04, 0.04, 0.0)
        pairs, trunc = si.sweep_pairs(lo, hi, max_pairs_per_tri=5)
        self.assertEqual(trunc, 1, "只有那个大三角会被截；小三角彼此不重叠、1 对都不到上限")
        self.assertEqual(len(pairs), 5, "大三角收满上限就停")

    def test_run_report_carries_truncation_flag(self):
        """run() 层：报告必须带 readout_truncated / truncated_tris / candidate_pairs_cap。"""
        obj = ["# 一个大三角 + 6 个互不重叠的小三角，全部在 z=0.01 平面",
               "v -1 -1 0.01", "v 1 -1 0.01", "v 0 1 0.01"]
        for k in range(6):
            x = -0.1 + 0.05 * k
            obj += [f"v {x:.3f} -0.1 0.01", f"v {x + 0.04:.3f} -0.1 0.01",
                    f"v {x:.3f} 0.1 0.01"]
        obj.append("f 1 2 3")
        for k in range(6):
            a = 4 + 3 * k
            obj.append(f"f {a} {a + 1} {a + 2}")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.obj"
            p.write_text("\n".join(obj) + "\n", encoding="utf-8")
            r = si.run(str(p), max_pairs=2)
        self.assertNotIn("error", r)
        self.assertEqual(r["candidate_pairs_cap"], 2, "上限必须进报告")
        self.assertTrue(r["readout_truncated"], "撞限了就必须显式标")
        self.assertGreaterEqual(r["truncated_tris"], 1)
        # 反证：放大上限后同一网格不再标截断（标记跟着真实截断走，不是恒真）
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.obj"
            p.write_text("\n".join(obj) + "\n", encoding="utf-8")
            r2 = si.run(str(p), max_pairs=4000)
        self.assertFalse(r2["readout_truncated"], "上限够大时不得报截断")

    def test_print_report_warns_on_truncation(self):
        """控制台也要喊：读数低估不能只藏在 JSON 字段里。"""
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            si.print_report({
                "file": "x.obj", "edge_margin": 1e-4, "tris": 21, "parts": 2,
                "candidate_pairs": 5, "selfint_pairs": 0, "same_part": 0,
                "cross_part": 0, "rate_per_1k_tris": 0.0, "sec": 0.1,
                "candidate_pairs_cap": 5, "truncated_tris": 1, "readout_truncated": True,
                "worst_parts": [],
            })
        out = buf.getvalue()
        self.assertIn("截断", out)
        self.assertIn("低估", out)


# ────────────────────────────────────────────────────────────── F48：SAT 与面积同向
class TestSatClipAgreement(unittest.TestCase):
    """R38-F48：`overlap_area` 为 True ⇒ `clip_area` 必 > 0（布尔与面积同向）。"""

    # 修前的真实反例（随机搜索 20 万对命中的第一批）：共顶点 (0.4, 0.2)。
    # 病根是 s1 在遍历 t2 的边时也投影 t2，导致「t2 的边」这 3 条轴零区分力。
    T1 = (-0.3, 0.1, 0.4, 0.2, 0.1, 0.7)
    T2_BAD = (0.4, 0.2, 0.9, 0.3, -0.6672674350561589, -0.19671148733139177)

    def test_known_false_positive_is_gone(self):
        self.assertFalse(uv.overlap_area(self.T1, self.T2_BAD),
                         "共顶点邻接对不得判重叠（修前 SAT=True / clip_area=0）")
        self.assertEqual(uv.clip_area(self.T1, self.T2_BAD), 0.0)

    def test_vertex_shared_family_never_false_positive(self):
        """一族共顶点对：从 t1 某个顶点出发的三角形，SAT 与裁剪面积必须同向。"""
        base = [(-0.3, 0.1), (0.4, 0.2), (0.1, 0.7)]
        t1 = tuple(v for p in base for v in p)
        rnd = random.Random(7)
        bad = []
        for k in range(3000):
            a = base[k % 3]
            b = (rnd.uniform(-1, 1), rnd.uniform(-1, 1))
            c = (rnd.uniform(-1, 1), rnd.uniform(-1, 1))
            t2 = (a[0], a[1], b[0], b[1], c[0], c[1])
            if uv.overlap_area(t1, t2) and uv.clip_area(t1, t2) <= 0.0:
                bad.append(t2)
        self.assertEqual(bad, [], f"{len(bad)} 个共顶点对仍被判重叠（SAT 假阳）")

    def test_random_pairs_bool_implies_area(self):
        """随机族（含真重叠/相接/分开）：bool True 一律要有正面积。"""
        rnd = random.Random(11)
        bad = 0
        for _ in range(3000):
            t1 = tuple(v for _p in range(3) for v in (rnd.uniform(-1, 1), rnd.uniform(-1, 1)))
            t2 = tuple(v for _p in range(3) for v in (rnd.uniform(-1, 1), rnd.uniform(-1, 1)))
            if uv.overlap_area(t1, t2) and uv.clip_area(t1, t2) <= 0.0:
                bad += 1
        self.assertEqual(bad, 0, "布尔真必须有面积；假阳会让 pairs_tested 白算一遍 clip_area")

    def test_shared_edge_pairs_still_detected_when_really_overlapping(self):
        """反过来不能修成假阴：共边但真叠在一起（同边同向）必须仍判 True。"""
        t1 = (0.0, 0.0, 1.0, 0.0, 0.0, 1.0)
        t2 = (0.0, 0.0, 1.0, 0.0, 1.0, 1.0)      # 共用 (0,0)-(1,0) 边，同侧 → 真重叠 0.25
        self.assertTrue(uv.overlap_area(t1, t2))
        self.assertAlmostEqual(uv.clip_area(t1, t2), 0.25, places=9)

    def test_micro_triangle_shallow_overlap_not_culled_by_eps(self):
        """1e-5 量级小三角浅重叠：SAT 法向未归一化时投影带 L 量纲，4e-6 重叠深度被 eps=1e-7 吞掉。"""
        s = 1e-5
        t1 = (0.0, 0.0, s, 0.0, 0.0, s)
        d = 4e-6
        t2 = (d, 0.0, s + d, 0.0, d, s)
        self.assertTrue(uv.overlap_area(t1, t2))
        self.assertGreater(uv.clip_area(t1, t2), 0.0)


# ────────────────────────────────────────────────────────────── F49：铺满度按 bbox
class TestUtilizationBasis(unittest.TestCase):
    """R38-F49：utilization 必须按 uv_bbox 归一，绝对值另立字段。"""

    def test_half_unit_square_filled_reports_full(self):
        """UV 只铺 [0, 0.5]² 且铺满 → 铺满度 1.0（修前报 0.25）。"""
        r = _probe_glb([(0, _fill(0.0, 0.0, 0.5, 0.5))])
        self.assertAlmostEqual(r["uv_bbox_area"], 0.25, places=4)
        self.assertAlmostEqual(r["area_in_unit_square"], 0.25, places=4)
        self.assertAlmostEqual(r["utilization"], 1.0, places=4)
        self.assertEqual(r["utilization_basis"], "uv_bbox")
        self.assertTrue(r["single_material"])

    def test_three_materials_each_full_does_not_exceed_one(self):
        """三材质各自铺满 [0,1]²：单个数无法表达铺满度 → utilization 为 None（修前报 3.0）。"""
        r = _probe_glb([(m, _fill(0.0, 0.0, 1.0, 1.0, z=m)) for m in range(3)])
        self.assertAlmostEqual(r["area_in_unit_square"], 3.0, places=4, msg="绝对量：三张整块")
        self.assertIsNone(r["utilization"], "多材质时面积和跨 UV 空间叠加，比值无意义")
        self.assertEqual(r["utilization_basis"], "per_material")
        self.assertFalse(r["single_material"])
        self.assertEqual(r["material_count"], 3)
        for row in r["per_material"]:      # 材质内仍是真铺满度
            self.assertAlmostEqual(row["fill_ratio"], 1.0, places=3)

    def test_per_material_fill_ratio_is_material_local(self):
        """逐材质 fill_ratio：材质内的 bbox 归一（跨材质面积不可比）。"""
        r = _probe_glb([(0, _fill(0.0, 0.0, 1.0, 1.0)),
                        (1, _fill(0.0, 0.0, 0.5, 0.5, z=1.0))])
        rows = {x["material"]: x for x in r["per_material"]}
        self.assertAlmostEqual(rows["m0"]["fill_ratio"], 1.0, places=3)
        self.assertAlmostEqual(rows["m1"]["fill_ratio"], 1.0, places=3)

    def test_degenerate_uv_has_no_utilization(self):
        """全退化（UV 面积 ≈ 0）→ 分母为 0，utilization 必须是 None，不能编一个数。"""
        deg_tri = (((0.0, 0.0), (0.0, 0.0), (0.0, 0.0)),
                   ((0.0, 0.0, 0.0), (0.1, 0.1, 0.0), (0.2, 0.2, 0.0)))
        r = _probe_glb([(0, [deg_tri])])
        self.assertIsNone(r["utilization"], "无有效三角形时不得给铺满度")
        self.assertEqual(r["utilization_basis"], "uv_bbox")
        self.assertEqual(r["tris_nondegenerate"], 0)


class TestLargeTriangleCandidateCoverage(unittest.TestCase):
    """大三角重叠：旧中心网格 ±2 格会因两个 AABB 中心相距 27 格漏掉整对。"""

    def test_large_offset_overlapping_triangles_are_found(self):
        tris = [(((0.0, 0.0), (0.6, 0.0), (0.0, 0.6)),
                 ((0.0, 0.0, 0.0), (0.6, 0.0, 0.0), (0.0, 0.6, 0.0))),
                (((0.45, 0.0), (1.0, 0.0), (0.45, 0.55)),
                 ((0.0, 0.0, 1.0), (0.55, 0.0, 1.0), (0.0, 0.55, 1.0)))]
        blob = _make_glb([(0, tris)])
        p = os.path.join(tempfile.mkdtemp(), "large_tri_overlap.glb")
        with open(p, "wb") as fh:
            fh.write(blob)
        r = uv.probe(p)
        self.assertEqual(r["overlap_pairs"], 1, r)
        self.assertEqual(r["pairs_tested"], 1, r)
        from tools.uv import uv_overlap as uo
        r2 = uo.probe(p)
        self.assertEqual(r2["overlap_pairs"], 1, r2)
        self.assertEqual(r2["pairs_tested"], 1, r2)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    unittest.main(verbosity=2)
