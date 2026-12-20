# -*- coding: utf-8 -*-
"""hand_stub_mound.mound 纯函数单测：轴向压缩/径向扩展/范围外顶点不动。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_stub_mound as hm  # noqa: E402


def t_mound_compresses_tip_expands_radial_and_keeps_rest():
    V = np.array([
        [0.010, 0.0, 0.0],  # 基座环
        [-0.005, 0.008660254, 0.0],
        [-0.005, -0.008660254, 0.0],
        [0.0, 0.0, 0.040],  # 指尖
        [9.0, 9.0, 9.0],    # 不在 part 内
    ], float)
    dist = np.array([0.040, 0.040, 0.040, 0.0, 0.0])
    V_before = V.copy()
    V2, S, base, u = hm.mound(V, np.zeros((0, 2), int), tip=3, dist=dist,
                              part_verts={0, 1, 2, 3}, axis=0.32, rad=1.35)
    assert list(S) == [0, 1, 2, 3]
    assert np.allclose(base, [0, 0, 0], atol=1e-9)
    assert np.allclose(u, [0, 0, 1], atol=1e-9)
    assert abs(V2[3, 2] - 0.0128) < 1e-9, "指尖沿轴压缩到 32%"
    radial_before = np.linalg.norm(V[0, :2])
    radial_after = np.linalg.norm(V2[0, :2])
    assert abs(radial_after - radial_before * 1.35) < 1e-9, "径向扩展到 135%"
    assert np.allclose(V2[4], V[4]), "part 外顶点不得改动"
    assert np.array_equal(V, V_before), "不得原地改写输入顶点"


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))