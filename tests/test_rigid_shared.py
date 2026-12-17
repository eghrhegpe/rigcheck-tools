# -*- coding: utf-8 -*-
"""core.rigid 矩阵/刚性预测/残差共享实现单测。"""
from __future__ import annotations
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_rigid_helpers():
    from core.rigid import rest_matrices, pose_matrices, rest_matrix, pose_matrix, rigid_apply, residual_mm
    mw = np.eye(4); mw[:3, 3] = [10.0, 0.0, 0.0]
    rest_b = np.eye(4); rest_b[2, 3] = 5.0
    pose_b = np.eye(4); pose_b[:3, 3] = [1.0, 2.0, 3.0]
    class _Bones(dict):
        def __iter__(self): return iter(self.values())
    rig = SimpleNamespace(
        matrix_world=mw,
        data=SimpleNamespace(bones=_Bones({"B": SimpleNamespace(name="B", matrix_local=rest_b)})),
        pose=SimpleNamespace(bones={"B": SimpleNamespace(matrix=pose_b)}))
    rm = rest_matrices(rig)
    assert np.allclose(rm["B"][:3, 3], [10.0, 0.0, 5.0])
    assert np.allclose(rest_matrices(rig, ["B"])["B"], rm["B"])
    pm = pose_matrices(rig)
    assert np.allclose(pm["B"][:3, 3], [11.0, 2.0, 3.0])
    assert np.allclose(pose_matrices(rig, ["B"])["B"], pm["B"])
    assert np.allclose(rest_matrix(rig, "B"), rm["B"])
    assert np.allclose(pose_matrix(rig, "B"), pm["B"])
    delta = np.eye(4); delta[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]; delta[:3, 3] = [1, 2, 3]
    pts = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 2.0]])
    out = rigid_apply(delta, pts)
    assert np.allclose(out, [[1.0, 3.0, 3.0], [0.0, 2.0, 5.0]])
    obs = out.copy(); obs[0, 0] += 0.002
    res = residual_mm(obs, out)
    assert abs(res[0] - 2.0) < 1e-9 and abs(res[1]) < 1e-12


if __name__ == "__main__":
    bad = 0
    for fn in [test_rigid_helpers]:
        try: fn(); print("  OK " + fn.__name__)
        except Exception as e: print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e)); bad += 1
    print("rigid 共享 %d 项%s" % (1, "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
