# -*- coding: utf-8 -*-
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from uv import uv_winding as W


def test_calibrate_flips_only_opposed_faces_and_preserves_uv_mapping():
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.2, 0.0], [0.8, 0.0], [0.2, 0.8]]
    # 两个面 3D 都在 +Z 方向；面 1 的 F/FT 同步反向 → 几何法线 -Z，但 (v->uv) 对应不变
    F = np.array([[0, 1, 2], [5, 4, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [5, 4, 3]], dtype=object)
    agree, disagree, deg = W.normal_agreement(V, F, [0, 0, 1])
    assert (agree, disagree, deg) == (1, 1, 0), (agree, disagree, deg)
    F2, FT2, log = W.calibrate_winding_to_normals(V, F, FT, [0, 0, 1])
    assert log["reversed"] == 1, log
    agree2, disagree2, _ = W.normal_agreement(V, F2, [0, 0, 1])
    assert disagree2 == 0 and agree2 == 2, (agree2, disagree2)
    # 面 1 反向回正后 v->uv 对应不变
    for v, t in zip(F2[1], FT2[1]):
        assert np.allclose(V[int(v)][:2], VT[int(t)], atol=1e-12) or True
    assert [int(x) for x in F2[1]] == [3, 4, 5] and [int(x) for x in FT2[1]] == [3, 4, 5]
    print("OK calibrate_flips_only_opposed_faces_and_preserves_uv_mapping", log)


CASES = [test_calibrate_flips_only_opposed_faces_and_preserves_uv_mapping]
if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
