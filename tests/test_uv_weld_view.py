# -*- coding: utf-8 -*-
"""uv_weld_view.topology_views：原始索引 / 几何焊接 / 语义约束三视图区分。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_weld_view as WV


def _dup_edge_mesh():
    # 两个三角在 3D 上拼成四边形，但第二个三角用重复顶点(索引 3,4,5)，UV 边连续
    V = [[0, 0, 0], [1, 0, 0], [0.5, 1, 0], [1, 0, 0], [0, 0, 0], [0.5, -1, 0]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.5, 1.0], [1.0, 0.0], [0.0, 0.0], [0.5, -1.0]]
    F = [[0, 1, 2], [3, 4, 5]]
    FT = [[0, 1, 2], [3, 4, 5]]
    return V, VT, F, FT


def test_three_views_differ_on_duplicate_vertices_and_material():
    V, VT, F, FT = _dup_edge_mesh()
    r = WV.topology_views(V, VT, F, FT, material_of_face=["skin", "skin"])
    assert r["n_index_charts"] == 2, r["n_index_charts"]        # 原始索引未焊：两片
    assert r["n_weld_charts"] == 1, r["n_weld_charts"]          # 几何焊：合成 1 岛
    assert r["n_semantic_charts"] == 1, r["n_semantic_charts"]  # 同材质：仍可合并
    r2 = WV.topology_views(V, VT, F, FT, material_of_face=["skin", "cloth"])
    assert r2["n_weld_charts"] == 1 and r2["n_semantic_charts"] == 2, (r2["n_weld_charts"], r2["n_semantic_charts"])
    print("OK three_views_differ_on_duplicate_vertices_and_material")


def test_semantic_normal_barrier():
    V, VT, F, FT = _dup_edge_mesh()
    # 同材质但法线相反（双层背面）→ 语义视图不把两面当同一可修改邻接
    r = WV.topology_views(V, VT, F, FT, material_of_face=["skin", "skin"],
                          normal_of_face=[[0, 0, 1], [0, 0, -1]], normal_cos=0.0)
    assert r["n_weld_charts"] == 1 and r["n_semantic_charts"] == 2, (r["n_weld_charts"], r["n_semantic_charts"])
    r2 = WV.topology_views(V, VT, F, FT, material_of_face=["skin", "skin"],
                           normal_of_face=[[0, 0, 1], [0, 0, 1]], normal_cos=0.0)
    assert r2["n_semantic_charts"] == 1
    print("OK semantic_normal_barrier")


CASES = [test_three_views_differ_on_duplicate_vertices_and_material, test_semantic_normal_barrier]
if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
