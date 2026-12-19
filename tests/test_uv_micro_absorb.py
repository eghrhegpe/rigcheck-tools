# -*- coding: utf-8 -*-
"""uv_micro_absorb：共享 3D 边的小 chart 吸收进大邻岛；表情卡受保护不吸收。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from uv import uv_micro_absorb as MA
from uv import uv_policy as POL


def _strip_mesh():
    # 3D：三格平面条带（2D 四边形 x 3），q0+q1 同 chart，q2 独立小 chart
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0], [3, 1, 0]], float)
    F = np.array([[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6]], dtype=object)
    # chart A: q0 => u0..0.3, q1 => u0.3..0.6 (共享边 UV 相同)；
    # chart B: q2 独立顶点 => u0.65..0.95，v0..0.3（与 q1 同尺度但不连续，留缝）
    VT = np.array([
        [0.0, 0.0], [0.3, 0.0], [0.3, 0.3], [0.0, 0.3],            # q0 4 角
        [0.6, 0.0], [0.6, 0.3],                                    # q1 新角
        [0.65, 0.0], [0.95, 0.0], [0.95, 0.3], [0.65, 0.3],        # q2 独立 4 角
    ], float)
    FT = np.array([[0, 1, 2, 3], [1, 4, 5, 2], [6, 7, 8, 9]], dtype=object)
    return V, VT, F, FT


def test_absorb_micro_chart_into_neighbor_and_protect_expression():
    V, VT, F, FT = _strip_mesh()
    VT2, FT2, groups, log = MA.absorb_micro_charts(V, VT, F, FT, max_faces=1)
    assert log["before_charts"] == 2 and log["after_charts"] == 1, log
    assert log["absorbed"] == 1 and log["skipped_protected"] == 0, log
    r = POL.evaluate_uv(V, VT2, F, FT2, policy="existing_uv_repair", res=2048)
    assert r["facts"]["charts"] == 1 and r["facts"]["flip_faces"] == 0, r["facts"]
    # 受保护的表情卡/透明片不吸收
    mats = ["clothes", "clothes", "expression_card"]
    VT3, FT3, groups3, log3 = MA.absorb_micro_charts(V, VT, F, FT, max_faces=1, material_of_face=mats)
    assert log3["absorbed"] == 0 and log3["skipped_protected"] >= 1 and log3["after_charts"] == 2, log3
    print("OK absorb_micro_chart_into_neighbor_and_protect_expression", log["accepted"])


CASES = [test_absorb_micro_chart_into_neighbor_and_protect_expression]
if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
