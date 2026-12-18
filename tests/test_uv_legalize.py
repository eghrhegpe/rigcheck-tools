# -*- coding: utf-8 -*-
"""uv_legalize 原语单测：非法 chart 精确拆分、拆缝重建、整岛镜像回正、跨岛重叠全图审计、零 UV 微三角补位。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from uv import uv_legalize as LG, uv_injectivity as inj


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


def test_fill_zero_uv_faces_free_preserves_existing_uv():
    # 现有图集只占左下角小块，远离处有空闲；零 UV 面应直接放到空闲处，不能缩放原有 VT。
    V, VT, F, FT = _mesh([
        [(0, 0, 0.05, 0.05), (1, 0, 0.25, 0.05), (0, 1, 0.05, 0.25)],
        [(2, 0, 0.5, 0.5), (2, 1, 0.5, 0.5), (3, 0, 0.5, 0.5)],
    ])
    dropped = LG.find_zero_uv_faces(VT, F, FT)
    assert dropped == [1]
    VT2, FT2, meta = LG.fill_zero_uv_faces_free(VT, F, FT, dropped, grid_res=256, pad_px=2,
                                                tri_half=0.01, tri_h=0.02)
    assert meta['filled'] == 1 and meta['method'] == 'free' and len(VT2) == len(VT) + 3
    assert np.allclose(VT2[:len(VT)], VT), '既有 VT 坐标应保持不变'
    R = LG.whole_atlas_audit(V, VT2, F, np.array(FT2, dtype=object))
    assert R['whole_pairs'] == 0 and R['audit_legal'] is True, R
    pts = VT2[FT2[1]]
    assert 0.0 <= pts.min() and pts.max() <= 1.0, pts
    print('OK fill_zero_uv_faces_free_preserves_existing_uv', meta['positions'])


def test_resolve_cross_overlaps_is_minimal_and_deduped():
    # A 为 [0,1]^2 两三角，B 为向右上平移 0.9 的 [0.9,1.9]^2 两三角；两 chart 各 2 面且多对三角相交。
    # 正确解析：只把较小（同面数取先）A 缩到约 0.8 即可，不能因三角对重复触发多次 0.95 回退。
    A = [(0, 0), (1, 0), (1, 1), (0, 1)]; B = [(0.9, 0.9), (1.9, 0.9), (1.9, 1.9), (0.9, 1.9)]
    V = []; VT = []; F = []; FT = []
    for k, sq in enumerate((A, B)):
        for (x, y) in sq:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    R0 = LG.whole_atlas_audit(V, VT, F, FT)
    assert R0['cross_chart_pairs'] >= 2, R0  # 多对三角相交
    VT2, fixes = LG.resolve_cross_uv_overlaps(V, VT, F, FT)
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert R['whole_pairs'] == 0 and R['audit_legal'], R
    assert len(fixes) <= 2, fixes
    # A 保持至少原面积 60%，B 完全不动；旧重复回退会把两者面积缩掉 20% 以上
    va1 = abs((VT[1, 0]-VT[0, 0])*(VT[2, 1]-VT[0, 1])-(VT[1, 1]-VT[0, 1])*(VT[2, 0]-VT[0, 0]))
    va2 = abs((VT2[1, 0]-VT2[0, 0])*(VT2[2, 1]-VT2[0, 1])-(VT2[1, 1]-VT2[0, 1])*(VT2[2, 0]-VT2[0, 0]))
    vb1 = abs((VT[5, 0]-VT[4, 0])*(VT[6, 1]-VT[4, 1])-(VT[5, 1]-VT[4, 1])*(VT[6, 0]-VT[4, 0]))
    vb2 = abs((VT2[5, 0]-VT2[4, 0])*(VT2[6, 1]-VT2[4, 1])-(VT2[5, 1]-VT2[4, 1])*(VT2[6, 0]-VT2[4, 0]))
    assert va2 >= 0.6 * va1 and abs(vb2 - vb1) < 1e-12, (va2, va1, vb2, vb1, fixes)
    print('OK resolve_cross_overlaps_is_minimal_and_deduped', len(fixes), fixes)


def test_relocate_cross_overlaps_preserves_area_and_scale():
    # 两个部分重叠的 2 三角方形 chart：应优先平移到空闲区域，UV 面积/形状完全不缩
    A = [(0.05, 0.05), (0.25, 0.05), (0.25, 0.25), (0.05, 0.25)]
    B = [(0.15, 0.10), (0.35, 0.10), (0.35, 0.30), (0.15, 0.30)]
    V = []; VT = []; F = []; FT = []
    for k, sq in enumerate((A, B)):
        for (x, y) in sq:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    VT2, fixes = LG.relocate_cross_uv_overlaps(V, VT, F, FT, grid_res=128, pad_px=1)
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert R['whole_pairs'] == 0 and R['audit_legal'], R
    assert len(fixes) == 1 and fixes[0]['action'] == 'relocate', fixes
    # 每个 chart 内三角 UV 面积逐面守恒（平移不缩放）
    for f in FT:
        pts0 = VT[[int(t) for t in f]]; pts1 = VT2[[int(t) for t in f]]
        a0 = abs((pts0[1, 0]-pts0[0, 0])*(pts0[2, 1]-pts0[0, 1])-(pts0[1, 1]-pts0[0, 1])*(pts0[2, 0]-pts0[0, 0]))
        a1 = abs((pts1[1, 0]-pts1[0, 0])*(pts1[2, 1]-pts1[0, 1])-(pts1[1, 1]-pts1[0, 1])*(pts1[2, 0]-pts1[0, 0]))
        assert abs(a0 - a1) < 1e-12, (a0, a1)
    assert VT2.min() >= -1e-9 and VT2.max() <= 1.0 + 1e-9, (VT2.min(), VT2.max())
    print('OK relocate_cross_overlaps_preserves_area_and_scale', fixes)


def test_zero_area_triangle_and_append():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [4, 0, 0]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    z = LG.find_zero_area_triangles(V, F)
    assert z == [[3, 4, 5]], z
    VT = np.array([[0, 0], [1, 0], [0, 1]], float)
    F0 = np.array([[0, 1, 2]], dtype=object); FT0 = np.array([[0, 1, 2]], dtype=object)
    V2, VT2, F2, FT2 = LG.append_zero_area_triangles(V[:3], VT, F0, FT0, V, z)
    assert len(V2) == 6 and len(VT2) == 6 and len(F2) == 2 and list(FT2[1]) == [3, 4, 5]
    print('OK zero_area_triangle_and_append')


def test_legalize_atlas_pipeline_end_to_end():
    # 一个非法折叠 chart（两个三角 UV 重叠）+ 参考白模中的三维零面积三角，端到端应全图合法并保留全部面
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                  [2, 0, 0], [3, 0, 0], [4, 0, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0, 0], [1, 0], [0.5, 0.8]], float)
    FT = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    out = LG.legalize_atlas_pipeline(V, VT, F, FT, ref_V=V,
                                     ref_F=np.array([[0, 1, 2], [4, 5, 6]], dtype=object),
                                     padding=1, resolution=256, brute_force=False,
                                     fill_grid_res=256, fill_pad_px=1,
                                     tri_half=0.02, tri_h=0.04)
    R = out['log']['final_audit']
    assert out['log']['legalize']['bad_parents'] >= 1, out['log']
    assert out['log']['base']['zero3_faces_in_white'] == 1, out['log']
    assert len(out['F']) == 3 and out['log']['geometry']['zero3_appended'] == 1, out['log']['geometry']
    assert R['audit_legal'] and R['whole_pairs'] == 0 and R['bad_charts'] == 0, R
    assert out['log']['fill']['filled'] >= 1, out['log']['fill']
    print('OK legalize_atlas_pipeline_end_to_end', out['log']['legalize'], out['log']['fill'])


CASES = [test_partition_fold_separates_legal, test_split_charts_to_seams_rebuilds_independent_charts,
         test_canonicalize_mirrors_negative_chart, test_whole_audit_detects_cross_chart_overlap,
         test_fill_zero_uv_faces_places_micro_triangle, test_fill_zero_uv_faces_free_preserves_existing_uv,
         test_resolve_cross_overlaps_is_minimal_and_deduped, test_relocate_cross_overlaps_preserves_area_and_scale,
         test_zero_area_triangle_and_append, test_legalize_atlas_pipeline_end_to_end]
if __name__ == '__main__':
    for c in CASES:
        c()
    print('ALL PASS', len(CASES))
