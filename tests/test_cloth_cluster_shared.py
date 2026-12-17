# -*- coding: utf-8 -*-
"""core.cloth_cluster 共享实现（纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _Mat:
    def __init__(self, rows): self.rows = [list(r) for r in rows]
    def __matmul__(self, other): return ("M", self.rows, other)


class _PB:
    def __init__(self):
        self.rotation_mode = None; self.matrix = None; self.keys = []
    def keyframe_insert(self, path, frame=None): self.keys.append((path, frame))


def test_cluster_helpers():
    import numpy as np
    from core.cloth_cluster import bone_from_cluster, bake_fit_frames
    assert bone_from_cluster(np.array([], dtype=int), np.zeros((3, 3))) is None
    assert bone_from_cluster(np.array([0, 1]), np.zeros((3, 3))) is None
    REST = np.array([[0.0, 0, 0], [1.0, 0, 0], [2.0, 0, 0]])
    h, t = bone_from_cluster(np.array([0, 1, 2]), REST)
    assert np.allclose((h + t) / 2.0, [1.0, 0.0, 0.0])
    assert np.isclose(np.linalg.norm(t - h), 2.0 * np.sqrt(2.0))
    assert abs((t - h)[1]) < 1e-9 and abs((t - h)[2]) < 1e-9

    pb = _PB()
    updates, frames = [], []
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.context = SimpleNamespace(view_layer=SimpleNamespace(update=lambda: updates.append(1)))
    fm = types.ModuleType("mathutils"); fm.Matrix = _Mat
    old_b, old_m = sys.modules.get("bpy"), sys.modules.get("mathutils")
    sys.modules["bpy"], sys.modules["mathutils"] = fake_bpy, fm
    try:
        arm = SimpleNamespace(pose=SimpleNamespace(bones={"B": pb}))
        sc = SimpleNamespace(frame_set=lambda f: frames.append(f))
        FITT = {1: [((np.eye(3), np.zeros(3)))], 2: [((np.eye(3), np.ones(3)))]}
        bake_fit_frames(arm, sc, ["B"], FITT, {"B": "REST"}, 2)
    finally:
        if old_b is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old_b
        if old_m is None: sys.modules.pop("mathutils", None)
        else: sys.modules["mathutils"] = old_m
    assert pb.rotation_mode == "QUATERNION"
    assert frames == [1, 2] and len(updates) == 2
    assert pb.keys == [("location", 1), ("rotation_quaternion", 1),
                       ("location", 2), ("rotation_quaternion", 2)]
    assert pb.matrix[0] == "M" and pb.matrix[2] == "REST"
    assert pb.matrix[1] == [[1.0, 0.0, 0.0, 1.0], [0.0, 1.0, 0.0, 1.0],
                            [0.0, 0.0, 1.0, 1.0], [0.0, 0.0, 0.0, 1.0]]


def test_rigid_weights():
    import numpy as np
    from core.cloth_cluster import seg_dist, inverse_dist_weights, solve_rigid_fit
    assert np.isclose(seg_dist(np.array([0.0, 1.0, 0.0]), np.zeros(3), np.array([2.0, 0.0, 0.0])), 1.0)
    names = ["A", "B"]
    segs = [(np.array([0.0, 0.0, 0.0]), np.array([1.0, 0.0, 0.0])),
            (np.array([0.0, 1.0, 0.0]), np.array([1.0, 1.0, 0.0]))]
    w = inverse_dist_weights(np.array([0.5, 0.1, 0.0]), names, segs, 2)
    assert [n for n, _ in w] == ["A", "B"]
    assert abs(sum(v for _, v in w) - 1.0) < 1e-9 and w[0][1] > w[1][1]
    REST = np.array([[0.0, 0, 0], [1.0, 0, 0], [0.0, 1, 0], [1.0, 1, 0], [0.5, 0.5, 0]])
    Pf = REST @ np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]) + np.array([0.1, 0.2, 0.3])
    Wd = np.array([[1.0, 0.0]] * 5)
    T = solve_rigid_fit(Wd, Pf, REST, ["A"])
    R, t = T[0]
    assert np.allclose(Pf, REST @ R.T + t, atol=1e-8)
    T2 = solve_rigid_fit(np.zeros((5, 1)), Pf, REST, ["A"])
    assert np.allclose(T2[0][0], np.eye(3)) and np.allclose(T2[0][1], np.zeros(3))


CASES = [("簇拟合骨/逐帧关键帧烘焙", test_cluster_helpers), ("权重插值/刚体拟合", test_rigid_weights)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("cloth_cluster 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
