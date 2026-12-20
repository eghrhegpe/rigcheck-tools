# -*- coding: utf-8 -*-
"""uv_micro_absorb：共享 3D 边的小 chart 吸收进大邻岛；表情卡受保护不吸收。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_micro_absorb as MA
from tools.uv import uv_policy as POL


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
    assert log["funnel"]["micro_charts_total"] == 1 and log["funnel"]["absorbed"] == 1, log["funnel"]
    r = POL.evaluate_uv(V, VT2, F, FT2, policy="existing_uv_repair", res=2048)
    assert r["facts"]["charts"] == 1 and r["facts"]["flip_faces"] == 0, r["facts"]
    # 受保护的表情卡/透明片不吸收
    mats = ["clothes", "clothes", "expression_card"]
    VT3, FT3, groups3, log3 = MA.absorb_micro_charts(V, VT, F, FT, max_faces=1, material_of_face=mats)
    assert log3["absorbed"] == 0 and log3["skipped_protected"] >= 1 and log3["after_charts"] == 2, log3
    print("OK absorb_micro_chart_into_neighbor_and_protect_expression", log["accepted"])



def test_multi_micro_absorb_rebuilds_neighbor_and_reports_funnel():
    # 4 格条带：q0+q1 为 chart A（2 面），q2 为 micro B，q3 为 micro C；B/C 起初各自为 1 面 chart。
    # B 先并入 A 后，C 的邻岛从 1 面变成 3 面 → 必须能继续吸收（验证不再用过期索引）。
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 0, 0], [4, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0], [3, 1, 0], [4, 1, 0]], float)
    F = np.array([[0, 1, 6, 5], [1, 2, 7, 6], [2, 3, 8, 7], [3, 4, 9, 8]], dtype=object)
    # chart A 的 q0/q1 连续（u 0..0.6）；q2 独立 u 0.65..0.95；q3 独立 u 0.97..1.0 附近（缩窄为 0.3 宽）
    VT = np.array([
        [0.0, 0.0], [0.2, 0.0], [0.2, 0.2], [0.0, 0.2],
        [0.4, 0.0], [0.4, 0.2],
        [0.45, 0.0], [0.65, 0.0], [0.65, 0.2], [0.45, 0.2],
        [0.70, 0.3], [0.90, 0.3], [0.90, 0.5], [0.70, 0.5],
    ], float)
    FT = np.array([[0, 1, 2, 3], [1, 4, 5, 2],
                   [6, 7, 8, 9], [10, 11, 12, 13]], dtype=object)
    VT2, FT2, groups, log = MA.absorb_micro_charts(V, VT, F, FT, max_faces=1)
    # q2/q3 两个 micro 应都能被吸收（即使修复前邻接缓存会失效）；至少吸收 2 个且不新增 chart
    assert log["before_charts"] == 3 and log["after_charts"] == 1, log
    assert log["absorbed"] == 2 and len(groups) == 1, log
    f = log["funnel"]
    assert f["population"] == "initial_micro_charts" and f["micro_charts_total"] == 2, f
    # 初始拓扑上：q2/q3 均有几何邻接；只有 q3 有更大邻岛（q0+q1），q2 的邻岛 q3 同为 1 面
    assert f["with_geometric_adjacency"] == 2 and f["with_larger_neighbor"] == 1 and f["semantic_allowed"] == 1, f
    assert f["semantic_blocked"] == 1, f
    # 过程：q3 先并入 A 后邻岛变大，q2 才获得更大邻岛 → 过程 accepted=2，说明初始漏斗与动态评估分开记账
    assert f["evaluated_pairs"] == 2 and f["absorbed"] == 2 and f["absorbed"] + f["gate_failed"] == f["evaluated_pairs"], f
    assert "stitch_causes" in log and "gate_causes" in log, log
    r = POL.evaluate_uv(V, VT2, F, FT2, policy="existing_uv_repair", res=2048)
    assert r["facts"]["charts"] == 1 and r["facts"]["flip_faces"] == 0 and r["facts"]["whole_negative_charts"] == 0, r["facts"]
    print("OK multi_micro_absorb_rebuilds_neighbor_and_reports_funnel", f)

CASES = [test_absorb_micro_chart_into_neighbor_and_protect_expression, test_multi_micro_absorb_rebuilds_neighbor_and_reports_funnel]
if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))


def test_absorb_micro_charts_rejects_unknown_keyword():
    V, VT, F, FT = _strip_mesh()
    try:
        MA.absorb_micro_charts(V, VT, F, FT, max_faces=1, bogus_option=1)
        assert False, 'unknown keyword must fail'
    except TypeError as e:
        assert 'bogus_option' in str(e), str(e)
