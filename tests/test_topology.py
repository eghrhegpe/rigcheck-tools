"""test_topology.py — 壳口径负向对照：共边=同壳、只共顶点=两壳；纯 stdlib，无需 Blender。

锁两件事：
  face   共边=同壳；只共顶点=两壳
  vertex 共点=同壳（这正是把纽扣/领带焊进主体的口径）
"""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.geometry import topology
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


class P:
    def __init__(self, idx, verts):
        self.index = idx
        self.vertices = list(verts)
        self.edge_keys = [tuple(sorted((self.vertices[i], self.vertices[(i + 1) % len(self.vertices)])))
                          for i in range(len(self.vertices))]


class V:
    def __init__(self, i):
        self.index = i


class FakeMesh:
    def __init__(self, polys):
        self.polygons = [P(i, p) for i, p in enumerate(polys)]
        self.vertices = [V(i) for i in range(max(max(p) for p in polys) + 1)]


class TestShellDef(unittest.TestCase):
    def test_shared_edge_is_one_shell(self):
        # 两个方形共用边 (1,2)
        me = FakeMesh([(0, 1, 2, 3), (1, 4, 5, 2)])
        self.assertEqual([len(g) for g in topology.face_groups(me)], [2])
        self.assertEqual([len(g) for g in topology.vertex_groups(me)], [6])

    def test_shared_vertex_only_is_two_shells(self):
        # 两个方形只共顶点 0，没有共边
        me = FakeMesh([(0, 1, 2, 3), (0, 4, 5, 6)])
        face = [len(g) for g in topology.face_groups(me)]
        vert = [len(g) for g in topology.vertex_groups(me)]
        self.assertEqual(face, [1, 1], "共点不共边必须是两个面壳")
        self.assertEqual(vert, [7], "顶点口径会把共点两片焊成一壳")

    def test_groups_dispatch(self):
        me = FakeMesh([(0, 1, 2, 3), (0, 4, 5, 6)])
        self.assertEqual(len(topology.groups(me, "face")), 2)
        self.assertEqual(len(topology.groups(me, "vertex")), 1)
        with self.assertRaises(ValueError):
            topology.groups(me, "island")

    def test_sorted_by_size(self):
        # 第二、三块共用边 (5,6)，应并为 2 面壳；第一块独立
        me = FakeMesh([(0, 1, 2, 3), (4, 5, 6, 7), (5, 8, 9, 6)])
        sizes = [len(g) for g in topology.face_groups(me)]
        self.assertEqual(sizes, [2, 1])


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=2).result      # 显式给失败码，别让 selftest 零判别
    raise SystemExit(emit_rc(0 if r.wasSuccessful() else 1))
