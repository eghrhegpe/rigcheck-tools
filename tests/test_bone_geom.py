# -*- coding: utf-8 -*-
"""bone_geom 共享内核单测（纯函数，不需要 Blender / bpy）。

2026-12-19 第二轮收敛：bone 族 15 个脚本的「骨端世界坐标 / 世界顶点 / 独立壳 / 水密 /
骨段采样 / 点到骨段距离」统一到 bone/bone_geom.py，这里钉住内核自身的契约，
避免收敛时把口径改回去。
"""
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from bone import bone_geom as bg


# ---------- 假对象：只实现内核用到的表面 ----------

class _FakeMat:
    """4x4 仿射（仅点变换），支持 `aw @ Vector`。"""
    def __init__(self, m):
        self.m = np.asarray(m, float)

    def __matmul__(self, v):
        v = np.asarray(v, float)
        return self.m[:3, :3] @ v + self.m[:3, 3]


class _FakeVerts:
    def __init__(self, co):
        self._co = np.asarray(co, float)

    def __len__(self):
        return len(self._co)

    def foreach_get(self, key, arr):
        assert key == "co"
        arr[:] = self._co.ravel()


class _FakeTris:
    def __init__(self, tris):
        self._t = [SimpleNamespace(vertices=tuple(t)) for t in tris]

    def __len__(self):
        return len(self._t)

    def foreach_get(self, key, arr):
        assert key == "vertices"
        arr[:] = np.asarray([v for t in self._t for v in t.vertices], np.int64)


class _FakeMe:
    def __init__(self, co, faces, tris):
        self.vertices = _FakeVerts(co)
        self.polygons = [SimpleNamespace(vertices=tuple(f)) for f in faces]
        self.loop_triangles = _FakeTris(tris)

    def calc_loop_triangles(self):
        pass


def _fake_ob(co, faces, tris, mw=None):
    me = _FakeMe(co, faces, tris)
    return SimpleNamespace(data=me, matrix_world=np.asarray(mw if mw is not None else np.eye(4), float))


_CUBE_CO = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
            (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
_CUBE_F = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
_CUBE_T = [(0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
           (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


# ---------- 采样 ----------

def t_sample_points_ends_and_mid():
    pts = bg.sample_points([0, 0, 0], [0, 0, 10], (0.0, 0.25, 0.5, 1.0))
    assert pts.shape == (4, 3)
    assert np.allclose(pts[:, 2], [0.0, 2.5, 5.0, 10.0])


def t_sample_points_default_is_interior():
    pts = bg.sample_points([0, 0, 0], [10, 0, 0])
    assert len(pts) == len(bg.SAMPLE_T) == 7
    assert pts[:, 0].min() > 0.0 and pts[:, 0].max() < 10.0, "默认采样去端，不含端点"


def t_sample_ends_span_full_segment():
    pts = bg.sample_points([0, 0, 0], [8, 0, 0], bg.SAMPLE_T_ENDS)
    assert len(pts) == 5
    assert np.allclose(pts[[0, -1], 0], [0.0, 8.0])


# ---------- 坐标口径 ----------

def t_world_seg_applies_armature_matrix_world():
    aw = np.eye(4)
    aw[:3, :3] = np.diag([2.0, 3.0, 4.0])
    aw[:3, 3] = [1.0, 2.0, 3.0]
    arm = SimpleNamespace(matrix_world=_FakeMat(aw),
                          data=SimpleNamespace(bones=[]))
    bone = SimpleNamespace(name="DEF-x", head_local=[0, 0, 0], tail_local=[1, 1, 1])
    h, t = bg.world_seg(arm, bone)
    assert np.allclose(h, [1, 2, 3])
    assert np.allclose(t, [3, 5, 7])


def t_world_segs_named_and_all():
    aw = _FakeMat(np.eye(4))
    b1 = SimpleNamespace(name="DEF-a", head_local=[1, 0, 0], tail_local=[2, 0, 0])
    b2 = SimpleNamespace(name="DEF-b", head_local=[0, 1, 0], tail_local=[0, 2, 0])
    arm = SimpleNamespace(matrix_world=aw, data=SimpleNamespace(bones=[b1, b2]))
    segs = bg.world_segs(arm)
    assert sorted(segs) == ["DEF-a", "DEF-b"]
    one = bg.world_segs(arm, [b2])
    assert list(one) == ["DEF-b"]


def t_world_verts_applies_matrix_world():
    mw = np.eye(4)
    mw[:3, :3] = np.diag([10.0, 10.0, 10.0])
    mw[:3, 3] = [0.5, 0.0, 0.0]
    ob = _fake_ob([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], [(0, 1, 2)], mw)
    co = bg.world_verts(ob)
    assert co.shape == (3, 3)
    assert np.allclose(co[1], [10.5, 0.0, 0.0])


def t_point_seg_dist_delegates_and_broadcasts():
    a, b = np.array([0.0, 0, 0]), np.array([10.0, 0, 0])
    pts = np.array([[5.0, 3.0, 0.0], [-4.0, 0.0, 0.0], [12.0, 0.0, 4.0]])
    d = bg.point_seg_dist(pts, a, b)
    assert np.allclose(d, [3.0, 4.0, np.hypot(2.0, 4.0)])
    assert abs(bg.point_seg_dist(np.array([5.0, 3.0, 0.0]), a, b) - 3.0) < 1e-12
    # 退化骨（a == b）按点距算，不除零
    assert abs(bg.point_seg_dist(np.array([3.0, 4.0, 0.0]), a, a) - 5.0) < 1e-12


# ---------- 壳拓扑 / 水密 ----------

def t_shell_closed_cube_vs_open():
    assert bg.shell_closed(_CUBE_F) is True
    assert bg.shell_closed(_CUBE_F[:-1]) is False, "缺一面必须判开口"
    assert bg.shell_closed([(0, 1, 2, 3)]) is False
    assert bg.shell_closed([]) is False


def t_island_of_faces_two_disjoint_cubes():
    co = _CUBE_CO + [(10 + x, y, z) for x, y, z in _CUBE_CO]
    faces = _CUBE_F + [tuple(i + 8 for i in f) for f in _CUBE_F]
    isl = bg.island_of_faces(len(co), faces)
    assert len(isl) == 16
    assert len(set(isl[:8])) == 1 and len(set(isl[8:])) == 1
    assert isl[0] != isl[8], "两个不相连的立方体必须分到不同壳"


def t_mesh_topology_sees_open_shell():
    """真实（假对象）网格：打开顶面 → closed=False；壳划分与三角面归属一致。"""
    ob = _fake_ob(_CUBE_CO, _CUBE_F[:-1], _CUBE_T[:-2])
    topo = bg.mesh_topology(ob)
    assert len(topo["faces_by_shell"]) == 1
    assert topo["closed"] == {0: False}
    assert topo["tris"].shape == (10, 3)
    assert np.all(topo["tri_shell"] == 0)
    assert np.allclose(topo["verts"][6], [1, 1, 1])


def t_mesh_topology_closed_cube_world_scaled():
    mw = np.diag([2.0, 2.0, 2.0, 1.0])
    ob = _fake_ob(_CUBE_CO, _CUBE_F, _CUBE_T, mw)
    topo = bg.mesh_topology(ob)
    assert topo["closed"] == {0: True}
    assert np.allclose(topo["verts"][6], [2, 2, 2])


# ---------- 正交基 ----------

def t_axis_frame_orthonormal_and_length():
    ax, e1, e2, ln = bg.axis_frame([0, 0, 0], [0, 0, 4])
    assert abs(ln - 4.0) < 1e-12
    for v in (ax, e1, e2):
        assert abs(np.linalg.norm(v) - 1.0) < 1e-9
    for u, v in ((ax, e1), (ax, e2), (e1, e2)):
        assert abs(float(np.dot(u, v))) < 1e-9
    assert abs(float(np.dot(np.cross(e1, e2), ax)) - 1.0) < 1e-9 or \
        abs(float(np.dot(np.cross(e1, e2), ax)) + 1.0) < 1e-9


def t_axis_frame_deterministic_for_z_and_arbitrary():
    f1 = bg.axis_frame([1, 1, 1], [1, 1, 5])    # 近 +Z：参考向量换成 +Y
    f2 = bg.axis_frame([1, 1, 1], [1, 1, 5])
    assert np.allclose(f1[1], f2[1]) and np.allclose(f1[2], f2[2])
    ax, e1, e2, _ = bg.axis_frame([2, 0, 0], [5, 0, 0])
    assert np.allclose(ax, [1, 0, 0])
    assert abs(float(np.dot(e1, ax))) < 1e-12 and abs(float(np.dot(e2, ax))) < 1e-12


def t_axis_frame_degenerate_returns_none():
    ax, e1, e2, ln = bg.axis_frame([1, 2, 3], [1, 2, 3])
    assert ax is None and e1 is None and e2 is None and ln == 0.0

def t_skin_meshes_filters_wgt_hidden_and_empty():
    import riglib
    mk = lambda n, hid=False, nf=1: SimpleNamespace(
        name=n, hide_viewport=hid, data=SimpleNamespace(polygons=[0] * nf))
    objs = [mk("Body"), mk("Body2"), mk("WGT-Rig", hid=False), mk("HiddenCage", hid=True),
            mk("WGT-Hidden", hid=True), mk("EmptyMesh", nf=0)]
    oc, oh = riglib.mesh_children, riglib.is_hidden
    try:
        riglib.mesh_children = lambda arm: list(objs)
        riglib.is_hidden = lambda ob: bool(ob.hide_viewport)
        assert [o.name for o in bg.skin_meshes(object())] == ["Body", "Body2", "EmptyMesh"]
        assert [o.name for o in bg.skin_meshes(object(), require_faces=True)] == ["Body", "Body2"]
        meshes, st = bg.skin_meshes(object(), with_stats=True)
        assert [o.name for o in meshes] == ["Body", "Body2", "EmptyMesh"]
        assert st == {"wgt_skipped": 2, "hidden_skipped": 1}, st
    finally:
        riglib.mesh_children, riglib.is_hidden = oc, oh


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
