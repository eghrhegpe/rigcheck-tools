# AI生成
"""D-01…D-04：折边判据只认共享边二面角，顶点环不能代替。

事故：G3 C 档 9 面里有 6 面三条边都 ≤17.6°，却因角邻接面 44–66° 被判「有折边」。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))

import part_dihedral as DH  # noqa: E402


def two_tris_share_edge(angle_deg):
    """两三角共享边 (v0,v1)，第二片绕该边折 angle_deg 度。"""
    import math
    a = math.radians(angle_deg)
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, math.cos(a), math.sin(a))]
    faces = [(1, 2, 3), (1, 2, 4)]
    return verts, faces


def test_shared_edge_defines_dihedral():
    v, f = two_tris_share_edge(90)
    n = DH.face_normals(v, f)
    em = DH.edge_map(v, f)
    s = DH.edge_stats(f, n, em, 1)
    assert s["n_edge_neighbors"] == 1
    assert abs(s["max_edge_angle"] - 90) < 1e-6, s
    assert s["basis"] == "shared_edge"


def test_corner_only_neighbor_has_no_dihedral():
    """只共用顶点：边邻接为空，二面角不存在——不能记成 0 度折边，也不能记成折边。"""
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 1), (1, 0.2, 1)]
    faces = [(1, 2, 3), (2, 4, 5)]
    n = DH.face_normals(verts, faces)
    em = DH.edge_map(verts, faces)
    s = DH.edge_stats(faces, n, em, 1)
    assert s["n_edge_neighbors"] == 0, s
    assert s["max_edge_angle"] == 0
    assert DH.vertex_ring(verts, faces, 1) == {2}


def test_flat_patch_with_corner_fold_is_not_rejected():
    """回归：平坦四片 + 一个只碰角点的 60° 邻面 → 边二面角 ≈0，顶点环 60°。"""
    import math
    a = math.radians(60)
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 1, 1), (1.0, 1.0 + math.cos(a), math.sin(a))]
    faces = [(1, 2, 3, 4)]           # 平坦四边形（纽厄尔法向 z+）
    faces += [(5, 1, 6)]             # 只与 face1 共享顶点 1 的折面
    n = DH.face_normals(verts, faces)
    em = DH.edge_map(verts, faces)
    s = DH.edge_stats(faces, n, em, 1)
    assert s["n_edge_neighbors"] == 0, s
    ring = DH.vertex_ring(verts, faces, 1)
    assert ring == {2}
    vmax = DH.vertex_ring_angle(faces, n, 1, ring)
    assert vmax > 20, ("顶点环应当很大，证明旧指标会把该面判死", vmax)


def test_deprecated_note_exists():
    assert "不是二面角" in DH.DEPRECATED_VERTEX_RING
