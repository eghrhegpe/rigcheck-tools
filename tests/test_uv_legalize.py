# -*- coding: utf-8 -*-
"""uv_legalize 原语单测：非法 chart 精确拆分、拆缝重建、整岛镜像回正、跨岛重叠全图审计、零 UV 微三角补位。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from uv import uv_injectivity as inj, uv_legalize as LG


def _mesh(faces_uv):
    V = []; VT = []; F = []; FT = []
    for f in faces_uv:
        fi = []; ti = []
        for (x, y, u, v) in f:
            V.append([x, y, 0.0]); fi.append(len(V) - 1)
            VT.append([u, v]); ti.append(len(VT) - 1)
        F.append(fi); FT.append(ti)
    return np.array(V, float), np.array(VT, float), np.array(F, dtype=object), np.array(FT, dtype=object)


def _chart_legal(V, VT, F, FT, faces):
    return LG.exact_legal(inj.audit_faces(V, VT, F, FT, faces, area_tol=1e-12, include_pairs=False))


def test_partition_fold_separates_legal():
    # 共享 3D 边 (0,1)，两张三角放在 UV 同一侧 → 同 chart 正面积重叠
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0, 0], [1, 0], [0.5, 0.8]], float)
    FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    g = inj.chart_groups_from_corners(F, FT, [0, 1])
    assert len(g) == 2  # 不同 vt 缝点 → 两个 chart（先把共享角点合并成一个 chart 再测）
    VT2 = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0.8]], float)
    FT2 = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    g = inj.chart_groups_from_corners(F, FT2, [0, 1])
    assert len(g) == 1 and not _chart_legal(V, VT2, F, FT2, g[0])
    subs = LG.partition_chart_legal(V, VT2, F, FT2, g[0])
    assert len(subs) >= 2 and sorted(sum(subs, [])) == [0, 1], subs
    for s in subs:
        assert _chart_legal(V, VT2, F, FT2, s), s
    print('OK partition_fold_separates_legal', len(subs))


def test_split_charts_to_seams_rebuilds_independent_charts():
    V, VT, F, FT = _mesh([
        [(0, 0, 0, 0), (1, 0, 1, 0), (0, 1, 0, 1)],
        [(0, 0, 2, 0), (0.5, 0, 2.1, 0), (0, -1, 2, 1)],  # 独立小三角，UV 不重叠
    ])
    g = inj.chart_groups_from_corners(F, FT, [0, 1])
    assert len(g) == 2
    Vn, VTn, Fn, FTn, fcid = LG.split_charts_to_seams(V, VT, F, FT, g)
    assert len(Fn) == 2 and len(Vn) == 6 and len(VTn) == 6
    g2 = inj.chart_groups_from_corners(Fn, FTn, [0, 1])
    assert len(g2) == 2
    for faces in g2:
        assert _chart_legal(Vn, VTn, Fn, FTn, faces)
    # 原 3D 坐标保留
    assert np.allclose(np.sort(Vn[:, 0]), np.sort(np.array([0, 1, 0, 0, .5, 0.])))
    print('OK split_charts_to_seams', len(Vn), len(g2))


def test_canonicalize_mirrors_negative_chart():
    # 整 chart 在 UV 中镜像（总面积负），canonical_whole_island_mirrored=True
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    VT = np.array([[0, 0], [0, 1], [1, 1], [1, 0]], float)  # 镜像四边形
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    g = inj.chart_groups_from_corners(F, FT, [0, 1])
    r0 = inj.audit_faces(V, VT, F, FT, g[0], include_pairs=False)
    assert r0['canonical_whole_island_mirrored'] is True, r0
    VT2, mirrored = LG.canonicalize_whole_negative_charts(V, VT, F, FT, g)
    assert mirrored == [0]
    r1 = inj.audit_faces(V, VT2, F, FT, g[0], include_pairs=False)
    assert _chart_legal(V, VT2, F, FT, g[0]) and r1['total_signed_area'] > 0, r1
    # 面积保持
    assert abs(abs(r0['total_signed_area']) - r1['total_signed_area']) < 1e-12
    print('OK canonicalize_mirrors_negative_chart')


def test_whole_audit_detects_cross_chart_overlap():
    # 两个独立 face（无共享顶点/vt → 两个 chart）UV 完全重叠
    V, VT, F, FT = _mesh([
        [(0, 0, 0, 0), (1, 0, 1, 0), (0, 1, 0, 1)],
        [(2, 0, 0.1, 0.1), (3, 0, 1.1, 0.1), (2, 1, 0.1, 1.1)],
    ])
    R = LG.whole_atlas_audit(V, VT, F, FT)
    assert R['charts'] == 2 and R['within']['overlap_pairs'] == 0
    assert R['cross_chart_pairs'] >= 1 and R['audit_legal'] is False, R
    VT2 = VT.copy(); VT2[3:] += 3.0
    R2 = LG.whole_atlas_audit(V, VT2, F, FT)
    assert R2['whole_pairs'] == 0 and R2['audit_legal'] is True, R2
    print('OK whole_audit_detects_cross_chart_overlap')


def test_fill_zero_uv_faces_places_micro_triangle():
    # face0 正常三角；face1 零 UV（模拟 xatlas 丢弃）
    V, VT, F, FT = _mesh([
        [(0, 0, 0.2, 0.2), (1, 0, 0.8, 0.2), (0, 1, 0.2, 0.8)],
        [(2, 0, 0.5, 0.5), (2, 1, 0.5, 0.5), (3, 0, 0.5, 0.5)],
    ])
    dropped = LG.find_zero_uv_faces(VT, F, FT)
    assert dropped == [1], dropped
    VT2, FT2, meta = LG.fill_zero_uv_faces(VT, F, FT, dropped, reserve_w=0.02)
    assert meta['filled'] == 1 and len(VT2) == len(VT) + 3
    R = LG.whole_atlas_audit(V, VT2, F, np.array(FT2, dtype=object))
    # 原 chart 整体缩到 0.98 后自己仍合法；微三角在右侧条带独立 chart 也合法；全图无重叠
    assert R['within']['canonical_flipped_faces'] == 0 and R['within']['degenerate_triangles'] == 0, R
    assert R['whole_pairs'] == 0 and R['audit_legal'] is True, R
    # 微三角 UV 面积 >0 且 raw signed >0
    pts = VT2[FT2[1]]
    a2 = (pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1]) - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0])
    assert a2 > 0 and pts[:, 0].min() > 0.98, (a2, pts)
    print('OK fill_zero_uv_faces_places_micro_triangle')


CASES = [test_partition_fold_separates_legal, test_split_charts_to_seams_rebuilds_independent_charts,
         test_canonicalize_mirrors_negative_chart, test_whole_audit_detects_cross_chart_overlap,
         test_fill_zero_uv_faces_places_micro_triangle]
if __name__ == '__main__':
    for c in CASES:
        c()
    print('ALL PASS', len(CASES))
