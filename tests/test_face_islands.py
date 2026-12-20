# -*- coding: utf-8 -*-
"""core.topo.face_islands 等价测试：与 rig_parts2 旧内联面 BFS 逐位一致。

旧实现（2026-12-21 收敛前）：
  - 共享边连接面（含非流形边上的多面）；
  - 岛按首次遇到的面下标升序输出，岛内顶点升序；
  - 仅共顶点、不共边不算相邻。
新实现走 core.topo.face_components 的并查集，本文件用旧 BFS 作为对照 oracle。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.topo import face_islands  # noqa: E402


def legacy_face_islands(nf, edge_faces, face_verts):
    """旧 rig_parts2 内联 BFS 的纯 Python oracle（只依赖面/边表）。"""
    adj = [[] for _ in range(nf)]
    for fs in edge_faces:
        for a in fs:
            for b in fs:
                if a != b:
                    adj[a].append(b)
    seen = set()
    out = []
    for f in range(nf):
        if f in seen:
            continue
        stack = [f]
        seen.add(f)
        vs = set()
        while stack:
            c = stack.pop()
            vs.update(face_verts[c])
            for nb in adj[c]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        out.append(sorted(vs))
    return out


def _edge_faces(faces):
    edges = {}
    for fi, f in enumerate(faces):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            key = (a, b) if a < b else (b, a)
            edges.setdefault(key, []).append(fi)
    return [fs for fs in edges.values() if len(fs) >= 2]


def _check_case(testcase, faces):
    nf = len(faces)
    ef = _edge_faces(faces)
    got = face_islands(nf, ef, faces)
    want = legacy_face_islands(nf, ef, faces)
    testcase.assertEqual(got, want)


class FaceIslandsEquivalenceTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(face_islands(0, [], []), [])

    def test_disjoint_tris_quads(self):
        _check_case(self, [
            (0, 1, 2),
            (3, 4, 5),
            (6, 7, 8, 9),
        ])

    def test_order_by_first_face_when_small_island_first(self):
        # 大岛由后面的面组成；旧 BFS 先输出面 0 的小岛，不能按大小重排。
        faces = [
            (30, 31, 32),
            (0, 1, 2), (2, 3, 4), (4, 5, 0),
        ]
        ef = _edge_faces(faces)
        got = face_islands(len(faces), ef, faces)
        want = legacy_face_islands(len(faces), ef, faces)
        self.assertEqual(got, want)
        self.assertEqual(got[0], [30, 31, 32])

    def test_shared_edge_chain_and_isolated(self):
        _check_case(self, [
            (0, 1, 2),
            (2, 1, 3),
            (4, 5, 6),
            (3, 2, 7),
        ])

    def test_shared_vertex_only_is_not_adjacent(self):
        faces = [
            (0, 1, 2),
            (2, 3, 4),   # 只共顶点 2，不共边
        ]
        ef = _edge_faces(faces)
        self.assertEqual(face_islands(2, ef, faces), [[0, 1, 2], [2, 3, 4]])
        _check_case(self, faces)

    def test_nonmanifold_edge_merges_all_faces(self):
        faces = [
            (0, 1, 2),
            (0, 1, 3),
            (0, 1, 4),   # 三面共边 0-1
        ]
        got = face_islands(3, [(0, 1, 2), (0, 1)], faces)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], [0, 1, 2, 3, 4])
        _check_case(self, faces)

    def test_mixed_polygons_and_repeated_faces(self):
        _check_case(self, [
            (0, 1, 2, 3),
            (3, 2, 4),
            (5, 6, 7),
            (5, 6, 7),   # 完全重合面仍同岛
            (8, 9, 10),
        ])

    def test_rig_parts2_uses_shared_helper(self):
        src = (ROOT / "tools" / "rig" / "rig_parts2.py").read_text(encoding="utf-8")
        self.assertIn("from core.topo import face_islands", src)
        self.assertIn("face_islands(", src)
        self.assertNotIn("while st:", src)


if __name__ == "__main__":
    unittest.main()