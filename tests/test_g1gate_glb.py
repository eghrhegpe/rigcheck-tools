#!/usr/bin/env python3
"""g1gate 真实 GLB 路径回归（2026-12-08）。

为什么单列一份：rev=2 的 `KeyError: 'WARN'` 在单测里没被撞到，因为单测吃的是构造数据/OBJ，
`gate_glb` 的面数分档那段从没被真实 `.glb` 走过——「测试全绿、真实件崩掉」正是这样长出来的。
这里用两种件锁住它：
  ① 合成件：icosphere subdiv 6 = 81,920 三角，正好落在 pc 档预算 80,000 之上、绑定上限 1,000,000 之下
     → face_pressure 必返 WARN（rev=2 崩的就是这条），不依赖任何外部资产，恒可跑；
  ② 真实件：`.work/koharu_split_bind_2026-12-07/koharu_split_bind_v15.glb`（96,429 tri，当初撞出崩溃的那件），
     存在才跑（skipUnless），防的是「合成件分档边界与真件不同步」。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.gate import g1gate  # noqa: E402

REAL_GLB = (HERE.parent / ".work/koharu_split_bind_2026-12-07/koharu_split_bind_v15.glb").resolve()
LEVELS = ("PASS", "PASS_WITH_LIMITS", "BLOCKED")


def _warn_band_glb(path):
    """造一件落在 pc 档 WARN 带的闭合 GLB；无 trimesh 返回 None。"""
    try:
        import trimesh
    except ImportError:
        return None
    m = trimesh.creation.icosphere(subdivisions=6)   # 20 * 4^6 = 81,920 三角
    m.export(str(path))
    return len(m.faces)


class TestGlbWarnBand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.td.name, "warn_band.glb")
        cls.faces = _warn_band_glb(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_fixture_is_in_warn_band(self):
        if self.faces is None:
            self.skipTest("无 trimesh，跳过合成件")
        self.assertEqual(self.faces, 81920)
        from rigcheck_util import BIND_BLOCK_TRI, BUDGET_TIERS
        self.assertGreater(self.faces, BUDGET_TIERS["pc"]["tri"])
        self.assertLess(self.faces, BIND_BLOCK_TRI)

    def test_gate_glb_warn_does_not_raise(self):
        """rev=2 前这里 KeyError 'WARN'（_ORDER 无此键）；修后必须走完并落三态。"""
        if self.faces is None:
            self.skipTest("无 trimesh，跳过合成件")
        r = g1gate.gate(self.path)
        self.assertIn(r["verdict"], LEVELS)
        rows = {c["code"]: c for c in r["checks"]}
        self.assertEqual(rows["TRI_BUDGET"]["level"], "PASS_WITH_LIMITS", rows.get("TRI_BUDGET"))
        self.assertTrue(all(c["level"] in LEVELS for c in r["checks"]),
                        [(c["code"], c["level"]) for c in r["checks"] if c["level"] not in LEVELS])
        json.dumps(r, ensure_ascii=False)          # 契约可落盘
        g1gate.render(r)                            # 判词可渲染（mark 表只认三态）

    @unittest.skipUnless(REAL_GLB.exists(), f"缺真实件 {REAL_GLB}")
    def test_real_glb_96k_does_not_raise(self):
        r = g1gate.gate(str(REAL_GLB))
        self.assertIn(r["verdict"], LEVELS)
        self.assertGreater(r["readouts"]["tri"], 80_000)
        g1gate.render(r)


class TestStrataSmallN(unittest.TestCase):
    """n<30 的层不外推分位：混元层 8 份，P99 就是 max，report P95 等于在编分布。"""

    def test_hunyuan_layer_marked_small_n(self):
        st = g1gate.strata()
        hun = (st.get("lineages") or {}).get("hunyuan_direct") or {}
        self.assertTrue(hun.get("files"))
        self.assertEqual(hun.get("small_n"), hun["files"] < 30)
        self.assertGreaterEqual(hun["files"], 12, "v3 规则：混元层应含 12 份（旧规则漏掉 2–5 壳的真混元件）")
        self.assertTrue(hun["small_n"], f"混元层 {hun.get('files')} 份，应标 small_n")
        self.assertIn("max", hun["metrics"]["nm_per_1k"])

    def test_tripo_layer_not_small_n(self):
        st = g1gate.strata()
        tri = (st.get("lineages") or {}).get("tripo_split") or {}
        self.assertFalse(tri.get("small_n"), f"tripo 层 {tri.get('files')} 份")

    def test_render_degrades_p95_when_small_n(self):
        ro = {"tri": 60000, "shells": 1, "boundary_edges": 0,
              "nonmanifold_edges": 10}   # 60k 闭合单壳 = 混元实测签名（v3 规则）
        lin, blk = g1gate.strata_block(ro)
        self.assertEqual(lin, "hunyuan_direct")
        self.assertTrue(blk["small_n"])
        txt = g1gate.render({"file": "x.glb", "ext": ".glb", "src_sha": "0" * 16,
                             "g1gate_rev": g1gate.G1GATE_REV, "verdict": "PASS_WITH_LIMITS",
                             "checks": [], "readouts": {"strata": blk}, "topk": []})
        self.assertIn("max", txt)
        self.assertIn("仅报 P50/max", txt)            # 说明句必须点名降级
        self.assertNotIn("/ P95 ", txt)                # 每段读数不许再报 P95 数值


class TestLineageV3(unittest.TestCase):
    """v3 规则：混元直出件实测是「闭合 + 贴 60k 档 + 1–5 壳」，tripo 智能网格壳数 ≥20。

    v2 的双向误分类：1 壳 1.49M 面高模被当混元（污染 n=8 的层）；2–5 壳 59.9k 真混元件被扔进 unknown。
    """

    def test_hunyuan_multi_shell_still_hunyuan(self):
        self.assertEqual(g1gate.lineage_of(5, 59518, 0), "hunyuan_direct")
        self.assertEqual(g1gate.lineage_of(2, 59906, 0), "hunyuan_direct")

    def test_hires_single_shell_not_hunyuan(self):
        self.assertEqual(g1gate.lineage_of(1, 1494542, 0), "unknown")
        self.assertEqual(g1gate.lineage_of(3, 1431104, 6), "unknown")

    def test_far_from_60k_is_unknown(self):
        self.assertEqual(g1gate.lineage_of(1, 23063, 2645), "unknown")
        self.assertEqual(g1gate.lineage_of(0, 53048, 5272), "unknown")

    def test_tripo_still_split(self):
        self.assertEqual(g1gate.lineage_of(35, 28405, 300), "tripo_split")

    def test_baseline_hunyuan_has_no_hires_outlier(self):
        hun = (g1gate.strata().get("lineages") or {}).get("hunyuan_direct") or {}
        self.assertLessEqual(hun["metrics"]["nm_per_1k"]["max"], 5.0,
                             f"混元层 nm/千面 max={hun['metrics']['nm_per_1k']['max']}，疑似又混进高模")


if __name__ == "__main__":
    unittest.main(verbosity=2)
