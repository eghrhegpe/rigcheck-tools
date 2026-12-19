# -*- coding: utf-8 -*-
"""Experiment D：三角形应变张量 TDD。"""
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.strain_metrics import (triangle_strain, mesh_triangle_strains, strain_stats, strain_defects,
                                batch_triangle_strain, cluster_strain_events, expand_vertex_region, filter_triangle_indices)  # noqa: E402


def _rot(axis, deg):
    a = np.asarray(axis, float); a = a / np.linalg.norm(a)
    t = math.radians(deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * (K @ K)


def test_strain_rigid_transform_invariance():
    rest = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.2, 0.8, 0.0]])
    R = _rot((1.0, 2.0, 3.0), 73.0)
    moved = rest @ R.T + np.array([3.0, -2.0, 5.0])
    a = triangle_strain(rest, rest)
    b = triangle_strain(rest, moved)
    assert abs(b["stretch_max"] - 1.0) < 1e-9 and abs(b["compression_min"] - 1.0) < 1e-9
    assert abs(b["shear"]) < 1e-9 and abs(b["area_ratio"] - 1.0) < 1e-9
    # 非均匀缩放 + 旋转：主拉伸应与旋转无关
    scaled = rest * np.array([2.0, 1.5, 1.0])
    moved2 = scaled @ R.T + np.array([1.0, 2.0, 3.0])
    s1 = triangle_strain(rest, scaled)
    s2 = triangle_strain(rest, moved2)
    assert abs(s1["stretch_max"] - s2["stretch_max"]) < 1e-9
    assert abs(s1["compression_min"] - s2["compression_min"]) < 1e-9
    assert abs(s2["area_ratio"] - 3.0) < 1e-9


def test_strain_shear_and_compression():
    rest = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    shear = rest.copy(); shear[2, 0] = 0.5
    s = triangle_strain(rest, shear)
    assert s["stretch_max"] > 1.1 and s["compression_min"] < 1.0 and s["shear"] > 0.2
    comp = rest.copy(); comp[1, 0] = 0.5; comp[2, 1] = 0.5
    c = triangle_strain(rest, comp)
    assert c["compression_min"] < 0.75 and c["area_ratio"] < 0.5


def test_strain_material_split_invariance():
    rv = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 0, 0]], float)
    dv = rv.copy(); dv[2, 0] = 0.4; dv[3, 1] = 1.5; dv[4, 0] = 2.2
    tris = [(0, 1, 2), (1, 3, 2), (1, 4, 3)]
    rows = mesh_triangle_strains(rv, dv, tris)
    assert len(rows) == 3
    all_stats = strain_stats(rows)
    # 按材质拆成两组三角形后再并集聚合，指标一致（与顺序无关）
    split = (mesh_triangle_strains(rv, dv, [tris[2], tris[0]], [2, 0])
             + mesh_triangle_strains(rv, dv, [tris[1]], [1]))
    split_stats = strain_stats(split)
    for k in ("stretch_p99", "stretch_max", "compression_min", "shear_max",
              "area_ratio_min", "area_ratio_max", "over_threshold"):
        assert abs(all_stats[k] - split_stats[k]) < 1e-12, k
    assert all_stats["worst"]["triangle_id"] == split_stats["worst"]["triangle_id"]


def test_strain_degenerate_neutral_and_defects_evidence():
    rest = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    deg_rest = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert triangle_strain(deg_rest, deg_rest)["valid"] is False
    # 动态塌缩到共线：应被识别为极端压缩（不是无效样本）
    collapsed = triangle_strain(rest, deg_rest)
    assert collapsed["valid"] and collapsed["compression_min"] < 1e-6 and collapsed["area_ratio"] < 1e-6
    dv = rest.copy(); dv[1, 0] = 1.5
    defects = strain_defects(rest, dv, [(0, 1, 2)],
                             mesh="skirt", part="clothing", frame=17,
                             stretch_threshold=1.3,
                             dominant_bones={0: ["DEF-thigh.L"]},
                             weight_gradient={0: 0.42})
    # 三角形整体代表 (0,1,2) 需要顶点数组长度 >=3
    assert defects and defects[0]["part"] == "clothing"
    assert defects[0]["frame"] == 17 and defects[0]["triangle_id"] == 0
    assert defects[0]["dominant_bones"] == ["DEF-thigh.L"]
    assert defects[0]["weight_gradient"] == 0.42


def test_batch_matches_loop():
    rest = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 0, 0]], float)
    dv = rest.copy(); dv[2, 0] = 0.4; dv[3, 1] = 1.5; dv[4, 0] = 2.2
    tris = [(0, 1, 2), (1, 3, 2), (1, 4, 3)]
    rows = mesh_triangle_strains(rest, dv, tris)
    b = batch_triangle_strain(rest, dv, tris)
    for k, r in enumerate(rows):
        assert abs(b["stretch_max"][k] - r["stretch_max"]) < 1e-9
        assert abs(b["compression_min"][k] - r["compression_min"]) < 1e-9
        assert abs(b["shear"][k] - r["shear"]) < 1e-9
        assert abs(b["area_ratio"][k] - r["area_ratio"]) < 1e-9
        assert bool(b["valid"][k]) is r["valid"]


def test_cluster_spatial_temporal_and_repair_region():
    # 4 个三角形连成条带：tri0/1 相邻，tri2 与 tri1 共边，tri3 孤立
    rest = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 0, 0], [2, 1, 0],
                     [0, 2, 0], [1, 2, 0], [2, 2, 0]], float)
    tris = [(0, 1, 2), (1, 3, 2), (1, 4, 3), (4, 5, 3), (6, 7, 8)]
    events = [
        {"frame": 1, "triangle_id": 0, "stretch_max": 2.2, "compression_min": 1.0, "shear": 1.2, "area_ratio": 2.0},
        {"frame": 3, "triangle_id": 1, "stretch_max": 1.8, "compression_min": 0.9, "shear": 0.9, "area_ratio": 1.6},
        {"frame": 2, "triangle_id": 4, "stretch_max": 1.5, "compression_min": 0.6, "shear": 0.9, "area_ratio": 0.9},
        {"frame": 5, "triangle_id": 4, "stretch_max": 1.3, "compression_min": 0.5, "shear": 0.8, "area_ratio": 0.8},
    ]
    cs = cluster_strain_events(events, rest, tris, rings=1)
    assert len(cs) == 2
    main = max(cs, key=lambda c: len(c["triangle_ids"]))
    assert main["triangle_ids"] == [0, 1]
    assert main["affected_frames"] == [1, 3]
    assert main["worst_frame"] == 1 and main["worst_triangle_id"] == 0
    assert main["max_stretch"] == 2.2 and main["max_shear"] == 1.2
    assert main["affected_area"] > 0
    # 修复区域必须严格大于缺陷核心（不是只改坏顶点）
    assert len(main["repair_region"]) > len(main["vertex_ids"])
    isolated = min(cs, key=lambda c: len(c["triangle_ids"]))
    assert isolated["triangle_ids"] == [4]
    assert isolated["worst_frame"] == 2 and isolated["max_compression"] == 0.5


def test_filter_triangle_indices_rejects_slivers_and_tiny():
    rest = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],       # 正常三角形
                     [0, 0, 0], [1, 0, 0], [0.5, 0.0001, 0], # 细长条
                     [0, 0, 0], [0.001, 0, 0], [0, 0.001, 0]], float)  # 过小
    tris = [(0, 1, 2), (3, 4, 5), (6, 7, 8)]
    mask = filter_triangle_indices(rest, tris)
    assert list(mask) == [True, False, False]


CASES = [("刚体变换旋转不变性", test_strain_rigid_transform_invariance),
         ("剪切与压缩分离", test_strain_shear_and_compression),
         ("材质拆件不变性", test_strain_material_split_invariance),
         ("退化三角形与缺陷证据结构", test_strain_degenerate_neutral_and_defects_evidence),
         ("批量应变与逐三角同口径", test_batch_matches_loop),
         ("聚类时空合并与修复区域外扩", test_cluster_spatial_temporal_and_repair_region),
         ("过滤微短边/细长条三角形", test_filter_triangle_indices_rejects_slivers_and_tiny)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("三角形应变 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
