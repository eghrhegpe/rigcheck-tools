#!/usr/bin/env python3
"""selfint 批量路径对拍（2026-12-08）。

三个不变量：
  ① 扫描：`sweep_pairs_fast` 与 `sweep_pairs` 在同一份 AABB 上给出**相同候选对集合**与截断计数；
  ② 命中：批量 `_hit_chunk` 与逐对 `strict_hit` 在同一组候选对上给出**相同命中集合**（深度下限两侧都生效）；
  ③ 分块：`hits_batch(chunk=1)` 与 `chunk=1e9` 结果一致——分块只为内存，不许改判定；
  ④ 流式扫描：`iter_sweep_fast(chunk_tris=k)` 逐块拼起来 == `sweep_pairs_fast` 整表（含截断计数）。
另锁一条语义：深度 < 1e-9mm 的"穿透"是退化薄片浮点噪声，两条路径都不许记。
"""
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from mesh import mesh_selfint_peek as S  # noqa: E402


def _mesh_A():
    """z=0 平面上的大三角（1-based 顶点号）。"""
    co = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]])
    tris = np.array([[1, 2, 3]])
    return co, tris


def _cross_pair():
    """A 的一条边穿过 B 的内部：y=1 的竖三角 vs z=0 平面。"""
    co = np.array([
        [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0],      # A: 1-3
        [-1.0, 1.0, -1.0], [3.0, 1.0, -1.0], [-1.0, 1.0, 1.0],  # B: 4-6（y=1 平面）
    ])
    tris = np.array([[1, 2, 3], [4, 5, 6]])
    return co, tris


def _noise_pair():
    """深度 ~1e-12mm 的"穿透"：A 的边在 y=±1e-15 之间穿过 B 所在平面。"""
    co = np.array([
        [0.0, -1e-15, 0.0], [2.0, 1e-15, 0.0], [0.0, 2.0, 0.0],
        [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 0.0, 2.0],
    ])
    tris = np.array([[1, 2, 3], [4, 5, 6]])
    return co, tris


class TestSweepParity(unittest.TestCase):
    def test_stream_chunks_equal_full(self):
        """流式块拼起来必须与整表一字不差——分块是内存手段，不是近似。"""
        rng = np.random.default_rng(11)
        n = 400
        c = rng.uniform(-1, 1, size=(n, 3))
        half = rng.uniform(0.01, 0.3, size=(n, 3))
        lo, hi = c - half, c + half
        full, t_full = S.sweep_pairs_fast(lo, hi, max_pairs_per_tri=40)
        for k in (1, 7, 100):
            chunks, trunc = [], 0
            for p, t in S.iter_sweep_fast(lo, hi, max_pairs_per_tri=40, chunk_tris=k):
                chunks.append(p)
                trunc += t
            got = np.concatenate(chunks) if chunks else np.zeros((0, 2), dtype=np.int64)
            self.assertEqual(trunc, t_full, f"chunk_tris={k} 截断计数")
            self.assertEqual({tuple(sorted(x)) for x in full.tolist()},
                             {tuple(sorted(x)) for x in got.tolist()}, f"chunk_tris={k}")

    def test_random_aabb_matches(self):
        rng = np.random.default_rng(7)
        n = 300
        c = rng.uniform(-1, 1, size=(n, 3))
        half = rng.uniform(0.01, 0.3, size=(n, 3))
        lo, hi = c - half, c + half
        p_old, t_old = S.sweep_pairs(lo, hi)
        p_new, t_new = S.sweep_pairs_fast(lo, hi)
        self.assertEqual(t_old, t_new)
        s_old = {tuple(sorted(x)) for x in p_old.tolist()}
        s_new = {tuple(sorted(x)) for x in p_new.tolist()}
        self.assertEqual(s_old, s_new, f"差 {len(s_old ^ s_new)} 对")

    def test_cap_semantics(self):
        """per-tri 上限：两边截出的对**完全相同**、截断计数相同（cap 只许少，不许不一样少）。"""
        lo = np.array([[0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [0.6, 0.0, 0.0], [0.7, 0.0, 0.0]])
        hi = np.array([[1.0, 1.0, 1.0], [1.5, 1.0, 1.0], [1.6, 1.0, 1.0], [1.7, 1.0, 1.0]])
        p_old, t_old = S.sweep_pairs(lo, hi, max_pairs_per_tri=2)
        p_new, t_new = S.sweep_pairs_fast(lo, hi, max_pairs_per_tri=2)
        self.assertLess(len(p_old), 6, "cap 应当真的截掉一部分（否则这条测试在测空）")
        self.assertEqual(t_old, t_new)
        self.assertEqual({tuple(sorted(x)) for x in p_old.tolist()},
                         {tuple(sorted(x)) for x in p_new.tolist()})


class TestHitParity(unittest.TestCase):
    def test_crossing_both_paths(self):
        co, tris = _cross_pair()
        pairs = np.array([[0, 1]])
        scalar = S.strict_hit(co, tris, 0, 1, S.EDGE_MARGIN) or \
            S.strict_hit(co, tris, 1, 0, S.EDGE_MARGIN)
        self.assertIsNotNone(scalar)
        hit, ang, dep = S._hit_chunk(co, tris, pairs, S.EDGE_MARGIN)
        self.assertTrue(hit[0])
        self.assertAlmostEqual(ang[0], scalar[0], places=6)
        self.assertAlmostEqual(dep[0], scalar[1], places=6)

    def test_shared_vertex_filter(self):
        co = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], dtype=float)
        tris = np.array([[1, 2, 3], [2, 4, 3]])       # 共顶点 2、3
        mask = S._shared_mask(tris, np.array([[0, 1]]))
        self.assertTrue(mask[0])

    def test_noise_hit_is_dropped_by_both_paths(self):
        co, tris = _noise_pair()
        pairs = np.array([[0, 1]])
        self.assertIsNone(S.strict_hit(co, tris, 0, 1, S.EDGE_MARGIN))
        self.assertIsNone(S.strict_hit(co, tris, 1, 0, S.EDGE_MARGIN))
        hit, _, _ = S._hit_chunk(co, tris, pairs, S.EDGE_MARGIN)
        self.assertFalse(hit[0])

    def test_chunk_size_does_not_change_result(self):
        rng = np.random.default_rng(11)
        n = 120
        co = rng.uniform(-1, 1, size=(n * 3, 3))
        tris = np.arange(1, n * 3 + 1).reshape(n, 3)
        pairs = rng.integers(0, n, size=(80, 2))
        h1 = S.hits_batch(co, tris, pairs, S.EDGE_MARGIN, chunk=1)
        h2 = S.hits_batch(co, tris, pairs, S.EDGE_MARGIN, chunk=10 ** 9)
        for a, b in zip(h1, h2):
            np.testing.assert_array_equal(a, b)


class TestRunIntegration(unittest.TestCase):
    def _write_obj(self, path, co, tris):
        with open(path, "w", encoding="utf-8") as f:
            for v in co:
                f.write(f"v {v[0]:.17g} {v[1]:.17g} {v[2]:.17g}\n")
            for t in tris:
                f.write(f"f {t[0]} {t[1]} {t[2]}\n")

    def test_fast_and_legacy_agree_on_file(self):
        co, tris = _cross_pair()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "cross.obj")
            self._write_obj(p, co, tris)
            a = S.run(p, fast=True)
            b = S.run(p, fast=False)
            for k in ("candidate_pairs", "selfint_pairs", "same_part", "cross_part",
                      "depth_max_mm", "depth_ge_0p5mm"):
                self.assertEqual(a[k], b[k], k)
            self.assertEqual(a["solver"], "batch")
            self.assertEqual(b["solver"], "loop")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(0 if unittest.main(exit=False, verbosity=2).result.wasSuccessful() else 1)
