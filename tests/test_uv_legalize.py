# -*- coding: utf-8 -*-
"""uv_legalize 原语单测：非法 chart 精确拆分、拆缝重建、整岛镜像回正、跨岛重叠全图审计、零 UV 微三角补位。"""
import os, sys
from unittest.mock import patch
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_legalize as LG, uv_injectivity as inj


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


def test_repair_cross_query_prioritizes_cross_chart_candidates():
    def tri(x, y, d):
        return [(u, v, u, v) for u, v in ((x, y), (x + d, y), (x, y + d))]

    repeated = tri(0., 0., .4)
    for padding in (0, 64):
        faces = [repeated, repeated, tri(.21, .1, .45), tri(.2, .3, .15)]
        faces += [tri(2 + i, .3, .25) for i in range(padding)]
        V, VT, F, FT = _mesh(faces)
        groups = [[0, 1, 2], [3]] + [[i] for i in range(4, len(faces))]
        expected = LG.find_cross_chart_overlaps(VT, F, FT, groups)
        assert len(expected) == 1 and expected[0][:2] == (1, 0)
        assert LG.find_cross_chart_overlaps(VT, F, FT, groups, max_pairs=1) == []
        hits, saturated = LG._scan_cross_chart_overlaps(VT, F, FT, groups, max_pairs=1)
        assert hits == expected and saturated
        hits, saturated = LG._scan_cross_chart_overlaps(VT, F, FT, groups, max_pairs=2)
        assert hits == expected and not saturated


def test_repair_does_not_shrink_into_an_unlisted_chart():
    def tri(x, y, d):
        return [(u, v, u, v) for u, v in ((x, y), (x + d, y), (x, y + d))]

    V, VT, F, FT = _mesh([tri(.1, .1, .6), tri(.08, .1, .10), tri(.24, .24, .08)])
    groups = [[0], [1], [2]]
    hits, saturated = LG._scan_cross_chart_overlaps(VT, F, FT, groups, max_pairs=1)
    assert saturated and hits[0][:2] == (1, 0)
    candidate = VT.copy()
    LG._scale_chart(candidate, [0], F, FT, .5)
    assert [(a, b) for a, b, _ in LG.find_cross_chart_overlaps(candidate, F, FT, groups)] == [(0, 2)]
    with patch.object(LG, '_REPAIR_CROSS_PAIR_LIMIT', 1), patch.object(LG, '_raster_occupancy', return_value=None):
        for repair in (LG.relocate_cross_uv_overlaps, LG.resolve_cross_uv_overlaps):
            output, fixes = repair(V, VT, F, FT, groups=groups, max_iters=1, search_factors=(.5,))
            assert not fixes and np.array_equal(output, VT), fixes


def test_split_shared_uv_indices_preserves_unselected_and_reuses_clones():
    VT = np.array([[.2,.2], [.4,.2], [.2,.4], [.05,.2], [.2,.05],
                   [.4,.2], [.2,.4], [.4,.05], [.55,.2]])
    FT = [[0, 1, 2], [0, 3, 4], [0, 5, 6, 2], [5, 7, 8], [0, 6, 8]]
    groups = [[0, 1], [2, 4]]
    new_vt, new_ft = LG.split_shared_uv_indices(VT, FT, groups)
    assert new_ft.tolist() == [[0, 1, 2], [0, 3, 4], [9, 11, 6, 10], [5, 7, 8], [9, 6, 12]]
    assert np.array_equal(new_vt[:len(VT)], VT)
    assert np.array_equal(new_vt[9:], VT[[0, 2, 5, 8]])
    for old, new in zip(FT, new_ft):
        assert np.array_equal(VT[old], new_vt[list(new)])
    again, indices = LG.split_shared_uv_indices(new_vt, new_ft, groups)
    assert np.array_equal(again, new_vt) and indices.tolist() == new_ft.tolist()
    assert FT[2] == [0, 5, 6, 2]
    for invalid in ([[0], [0]], [[-1]], [[5]]):
        try:
            LG.split_shared_uv_indices(VT, FT, invalid)
        except ValueError as exc:
            assert 'disjoint valid face indices' in str(exc)
        else:
            raise AssertionError(f'invalid chart faces accepted: {invalid}')


def test_detach_then_relocate_without_3d_seam_split():
    VT = np.array([[.2,.2], [.4,.2], [.2,.4], [.05,.2], [.2,.05],
                  [.4,.2], [.2,.4], [.4,.05], [.55,.2]])
    FT = np.array([[0,1,2], [0,3,4], [0,5,6], [5,7,8]])
    F = np.arange(12).reshape(-1, 3)
    V = np.column_stack((VT[FT.ravel()], np.zeros(12)))
    groups = [[0], [1], [2], [3]]
    base_v, base_f = V.copy(), F.copy()
    new_vt, new_ft = LG.split_shared_uv_indices(VT, FT, [groups[0]])
    assert len(new_vt) == len(VT) + 1 and new_ft[0][0] == len(VT)
    assert LG.find_cross_chart_overlaps(VT, F, FT, groups) == LG.find_cross_chart_overlaps(new_vt, F, new_ft, groups)
    out, fixes = LG.relocate_cross_uv_overlaps(V, new_vt, F, new_ft, groups, grid_res=128, pad_px=1)
    assert fixes and fixes[0]['target'] == 0
    for face in (1, 2, 3):
        assert np.array_equal(out[list(new_ft[face])], VT[FT[face]])
    assert not LG.find_cross_chart_overlaps(out, F, new_ft, groups)
    assert np.array_equal(V, base_v) and np.array_equal(F, base_f)


def test_chart_relocation_commits_only_verified_layout():
    VT = np.array([[.2,.2], [.4,.2], [.2,.4], [.05,.2], [.2,.05], [.4,.2], [.2,.4]])
    FT = np.array([[0,1,2], [0,3,4], [0,5,6]])
    F = np.arange(9).reshape(-1, 3)
    args = (VT, F, FT, 0)
    start = LG.find_cross_chart_overlaps(VT, F, FT)
    assert len(start) == 1
    for delta in ([(.01, 0)], [(2., 0)]):
        with patch.object(LG, '_find_free_shifts', return_value=delta):
            a, b, receipt = LG.relocate_uv_chart_transaction(*args, grid_res=128, max_shift=None)
        assert receipt['status'] == 'NO_VALID_PLACEMENT' and receipt['added_uvs'] == 0
        assert a is VT and b is FT
    a, b, receipt = LG.relocate_uv_chart_transaction(*args, grid_res=128, max_shift=.001)
    assert receipt['status'] == 'NO_VALID_PLACEMENT' and a is VT and b is FT
    new_vt, new_ft, receipt = LG.relocate_uv_chart_transaction(*args, grid_res=128, pad_px=1, max_shift=.5)
    assert receipt['status'] == 'RELOCATED' and receipt['added_uvs'] == 1
    assert not LG.find_cross_chart_overlaps(new_vt, F, new_ft)
    assert np.array_equal(new_ft[1:], FT[1:]) and np.array_equal(new_vt[FT[1:]], VT[FT[1:]])
    assert np.allclose(new_vt[list(new_ft[0])] - VT[FT[0]], receipt['delta'])
    a, b, receipt = LG.relocate_uv_chart_transaction(new_vt, F, new_ft, 0, grid_res=128, max_shift=.5)
    assert receipt['status'] == 'NO_OVERLAP' and a is new_vt and b is new_ft


def test_repair_keeps_uvs_owned_by_other_faces():
    VT = np.array([[.2,.2], [.4,.2], [.2,.4], [.05,.2], [.2,.05],
                   [.2,.2], [.4,.2], [.2,.4], [.35,.35], [.45,.35], [.45,.45]])
    FT = np.array([[0,1,2], [0,3,4], [5,6,7], [8,9,10]])
    F = np.arange(12).reshape(-1, 3)
    V = np.zeros((12, 3))
    for groups in ([[0], [1], [2,3]], [[0], [2,3]]):
        out, fixes = LG.relocate_cross_uv_overlaps(
            V, VT, F, FT, groups=groups, grid_res=128, pad_px=1, max_iters=1)
        assert fixes and fixes[0]['target'] == len(groups) - 1, fixes
        assert np.array_equal(out[FT[:2]], VT[FT[:2]])
        assert not LG.find_cross_chart_overlaps(out, F, FT, groups=groups)
        shrunk, fixes = LG.resolve_cross_uv_overlaps(V, VT, F, FT, groups=groups, max_iters=1)
        assert np.array_equal(shrunk[FT[:2]], VT[FT[:2]])
        assert all(x['target'] == len(groups) - 1 for x in fixes)


def test_repair_and_reflection_leave_shared_indices_unmodified():
    VT = np.array([[.2,.2], [.4,.2], [.2,.4], [.05,.2], [.2,.05],
                   [.4,.2], [.2,.4], [.4,.05], [.55,.2]])
    FT = np.array([[0,2,1], [0,3,4], [0,5,6], [5,7,8]])
    F = np.arange(12).reshape(-1, 3)
    V = np.zeros((12, 3))
    groups = [[0], [1], [2], [3]]
    assert LG.find_cross_chart_overlaps(VT, F, FT, groups)
    for fn in (LG.relocate_cross_uv_overlaps, LG.resolve_cross_uv_overlaps,
               LG.canonicalize_whole_negative_charts):
        out, fixes = fn(V, VT, F, FT, groups=groups)
        assert fixes == [] and np.array_equal(out, VT), (fn, fixes)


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


def _grid_folded_chart(nx=8, ny=8, uv_all_same=True):
    """生成 nx*ny*2 个三角组成的一个 3D 网格 chart；UV 全部折叠到同一个正三角（或相邻交错）。"""
    V = []; F = []; VT = []; FT = []
    for j in range(ny + 1):
        for i in range(nx + 1):
            V.append([float(i), float(j), 0.05 * ((i * 7 + j * 13) % 5)])
    def vid(i, j): return j * (nx + 1) + i
    uv_pts = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)
    for j in range(ny):
        for i in range(nx):
            a, b, c, d = vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)
            for tri in ((a, b, c), (a, c, d)):
                F.append(list(tri))
                if uv_all_same:
                    base = len(VT)
                    VT.extend(uv_pts.tolist())
                    FT.append([base, base + 1, base + 2])
                else:
                    base = len(VT)
                    VT.extend(uv_pts.tolist())
                    FT.append([base, base + 1, base + 2])
    return np.array(V, float), np.array(VT, float), np.array(F, dtype=object), np.array(FT, dtype=object)


def test_partition_chart_spatial_splits_large_fold_to_legal_quickly():
    V, VT, F, FT = _grid_folded_chart(nx=5, ny=5)  # 50 个三角，UV 全部重叠
    g = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    # 由于每个面使用独立 VT，先把它们合成一个 chart 需要共享 UV 角点；这里直接构造单 chart 测试
    # 共享 UV 0,1,2：把所有面 FT 改为同一组角点，使其成为同一个 chart
    FT1 = np.array([[0, 1, 2] for _ in range(len(F))], dtype=object)
    VT1 = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)
    g = inj.chart_groups_from_corners(F, FT1, list(range(len(F))))
    assert len(g) == 1 and len(g[0]) == 50
    r0 = inj.audit_faces(V, VT1, F, FT1, g[0], area_tol=1e-12, include_pairs=False)
    assert not LG.exact_legal(r0)
    pieces, stats = LG.partition_chart_spatial(V, VT1, F, FT1, g[0])
    assert sorted(x for pc in pieces for x in pc) == list(range(50)), pieces
    assert stats['audits'] <= 400 and stats['nodes'] <= 200, stats
    for pc in pieces:
        assert _chart_legal(V, VT1, F, FT1, pc), pc
    print('OK partition_chart_spatial_splits_large_fold_to_legal_quickly', len(pieces), stats)


def test_make_positive_face_uv_and_repair_illegal_charts():
    # chart0：同一 chart 两个重叠三角；chart1：单面负面积；chart2：单面 UV 退化
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                  [4, 0, 0], [5, 0, 0], [4, 1, 0],
                  [8, 0, 0], [9, 0, 0], [8, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6], [7, 8, 9]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0.8],      # chart0 共享 VT0,1
                   [2, 2], [2, 3], [3, 2],                  # chart1 负面积
                   [4, 4], [4.5, 4], [5, 4]], float)        # chart2 退化
    FT = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6], [7, 8, 9]], dtype=object)
    g = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(g) == 3
    VTn, FTn, stats = LG.repair_illegal_charts(V, VT, F, FT)
    assert stats['charts_in'] == 3 and stats['bad_in'] == 3, stats
    assert stats['greedy_parents'] == 1 and stats['spatial_parents'] == 0, stats
    assert stats['bad_out'] == 0 and stats['fixed_single_faces'] == 2, stats
    assert stats['charts_out'] == 4 and stats['actual_charts'] == 4, stats
    g2 = inj.chart_groups_from_corners(F, FTn, list(range(len(F))))
    assert len(g2) == 4
    for faces in g2:
        rr = inj.audit_faces(V, VTn, F, FTn, faces, area_tol=1e-12, include_pairs=False)
        assert LG.exact_legal(rr), (faces, rr)
    # 单面修复后的 raw signed UV 面积为正（负面积镜像 / 退化补正三角）
    for fi in (2, 3):
        pts = VTn[[int(t) for t in FTn[fi]]]
        sa = 0.5 * ((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                    - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0]))
        assert sa > 0.0, (fi, sa, pts)
    # 独立正面积辅助也应修正负面积和退化
    for uv in (np.array([[0, 0], [0, 1], [1, 0]], float), np.array([[0, 0], [0.5, 0], [1, 0]], float)):
        fixed = LG.make_positive_face_uv(uv, target_area=0.02)
        pts = np.array(fixed, float)
        sa = 0.5 * ((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                    - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0]))
        assert sa > 0, (sa, pts)
    # align_vertices_by_vt：V/VT 等长、角点对应
    V2, VT2, F2, FT2 = LG.align_vertices_by_vt(V, VTn, F, FTn)
    assert len(V2) == len(VT2) == len(F2) * 3
    for fi in range(len(F2)):
        for j in range(3):
            assert np.allclose(V2[int(F2[fi][j])], V[int(F[fi][j])])
            assert np.allclose(VT2[int(FT2[fi][j])], VTn[int(FTn[fi][j])])
    g3 = inj.chart_groups_from_corners(F2, FT2, list(range(len(F2))))
    assert len(g3) == 4
    for faces in g3:
        rr = inj.audit_faces(V2, VT2, F2, FT2, faces, area_tol=1e-12, include_pairs=False)
        assert LG.exact_legal(rr), (faces, rr)
    print('OK make_positive_face_uv_and_repair_illegal_charts', stats)


def test_legalize_pipeline_auto_repairs_large_folded_chart():
    # 同一 chart 内 32 个三角全部 UV 重叠：端到端自动空间拆分 + 重排，不再依赖调用方预处理
    V, VT, F, FT = _grid_folded_chart(nx=4, ny=4)
    FT1 = np.array([[0, 1, 2] for _ in range(len(F))], dtype=object)
    VT1 = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)
    out = LG.legalize_atlas_pipeline(V, VT1, F, FT1, padding=1, resolution=256, brute_force=False,
                                     fill_grid_res=256, fill_pad_px=1, tri_half=0.02, tri_h=0.04,
                                     repair_greedy_max_faces=0)
    L = out['log']
    assert L['legalize']['bad_parents'] == 1 and L['repair']['bad_out'] == 0, L
    assert L['repair']['spatial_parents'] == 1 and L['repair']['greedy_parents'] == 0, L['repair']
    assert L['repair']['split_nodes'] >= 1 and L['legalize']['charts_after_split'] == len(F), L['repair']
    R = L['final_audit']
    assert R['audit_legal'] and R['whole_pairs'] == 0 and R['bad_charts'] == 0, R
    print('OK legalize_pipeline_auto_repairs_large_folded_chart', L['repair'], L['xatlas_pack'])


def test_repair_hybrid_switches_greedy_vs_spatial_by_size():
    # 4 个三角共享同一组 UV 角点（一个折叠 chart）：threshold 默认走贪心，=0 走空间二分；两者都修成全合法
    V, _VT, F, _FT = _grid_folded_chart(nx=2, ny=1)  # 4 个三角
    VT1 = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)
    FT1 = np.array([[0, 1, 2] for _ in range(4)], dtype=object)
    for thr, use_greedy in ((256, True), (0, False)):
        VTn, FTn, st = LG.repair_illegal_charts(V, VT1, F, FT1, greedy_max_faces=thr)
        assert st['bad_out'] == 0 and st['charts_out'] == 4 and st['fixed_single_faces'] == 0, st
        if use_greedy:
            assert st['greedy_parents'] == 1 and st['spatial_parents'] == 0, st
        else:
            assert st['greedy_parents'] == 0 and st['spatial_parents'] == 1 and st['split_nodes'] >= 1, st
        g = inj.chart_groups_from_corners(F, FTn, list(range(4)))
        for faces in g:
            assert _chart_legal(V, VTn, F, FTn, faces)
    print('OK repair_hybrid_switches_greedy_vs_spatial_by_size')


def test_repair_illegal_charts_lineage_maps_every_face_to_parent():
    # 3 个输入 chart（单面负面积、单面退化、2 面折叠）；lineage 把同父输出 chart 归到同一 parent id
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                  [4, 0, 0], [5, 0, 0], [4, 1, 0],
                  [8, 0, 0], [9, 0, 0], [8, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6], [7, 8, 9]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0.8],
                   [2, 2], [2, 3], [3, 2],
                   [4, 4], [4.5, 4], [5, 4]], float)
    FT = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6], [7, 8, 9]], dtype=object)
    VTn, FTn, st, face_parent = LG.repair_illegal_charts(V, VT, F, FT, return_lineage=True)
    assert len(face_parent) == 4 and all(isinstance(x, int) and x >= 0 for x in face_parent), face_parent
    # 同一输出 chart 内所有面 parent 相同；折叠对的两个面同 parent；单面各自成父
    g = inj.chart_groups_from_corners(F, FTn, list(range(4)))
    for faces in g:
        assert len({face_parent[int(fi)] for fi in faces}) == 1, (faces, face_parent)
    assert face_parent[0] == face_parent[1] and face_parent[0] != face_parent[2] and face_parent[2] != face_parent[3], face_parent
    # 默认返回值保持三元组兼容
    VT2, FT2, st2 = LG.repair_illegal_charts(V, VT, F, FT)
    assert len(VT2) == len(VTn) and st2['charts_out'] == st['charts_out']
    print('OK repair_illegal_charts_lineage_maps_every_face_to_parent', face_parent)


def test_write_uv_obj_keeps_sub_pixel_uv_precision():
    import tempfile
    from tools.uv import uv_semantic_core as core
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    VT = np.array([[0.123456789012, 0.887654321098], [0.223456789012, 0.887654321098],
                   [0.223456789012, 0.987654321098], [0.123456789012, 0.987654321098]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, 'tiny.obj')
        LG.write_uv_obj(path, V, VT, F, FT)
        V2, VT2, F2, FT2 = core.load_obj(path)
        assert float(np.max(np.abs(np.asarray(VT2, float) - VT))) < 1e-11, np.max(np.abs(np.asarray(VT2, float) - VT))
        assert LG.exact_legal(inj.audit_faces(V2, VT2, F2, FT2, list(range(len(F2))), include_pairs=False))
    print('OK write_uv_obj_keeps_sub_pixel_uv_precision')



def test_make_positive_face_uv_repairs_sub_area_tol_positive_triangle():
    # 极小但 signed area >1e-16 的正面积 UV（5e-13）在 area_tol=1e-12 审计下仍是退化面；
    # make_positive_face_uv / repair_illegal_charts 必须按 area_tol 判退化并放大修复。
    uv = np.array([[0.0, 0.0], [1e-6, 0.0], [0.0, 1e-6]], float)
    fixed = LG.make_positive_face_uv(uv, target_area=0.02, area_tol=1e-12)
    pts = np.array(fixed, float)
    sa = 0.5 * abs((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                   - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0]))
    assert sa > 1e-12, sa
    # 极小 3D 三角（面积约 1.2e-7）带极小正面积 UV：repair 后 bad_out 必须为 0
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float) * 0.0005
    F = np.array([[0, 1, 2]], dtype=object)
    VT = np.array([[0.0, 0.0], [1e-6, 0.0], [0.0, 1e-6]], float)
    FT = np.array([[0, 1, 2]], dtype=object)
    VTn, FTn, stats = LG.repair_illegal_charts(V, VT, F, FT)
    assert stats['bad_out'] == 0 and stats['fixed_single_faces'] == 1, stats
    rr = inj.audit_faces(V, VTn, F, FTn, [0], area_tol=1e-12, include_pairs=False)
    assert LG.exact_legal(rr), rr
    print('OK make_positive_face_uv_repairs_sub_area_tol_positive_triangle', sa, stats['bad_out'])

def _micro_chart_under_tolerance():
    """一个 chart：大三角 + 一个共享顶点的微三角（area2≈9.66e-13 < 1e-12），模拟标定后压线。"""
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.3], [0.4 + 9.83e-7, 0.3], [0.4, 0.3 + 9.83e-7]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    return V, VT, F, FT


def test_nudge_degenerate_faces_restores_legal_without_disturbing_chart():
    V, VT, F, FT = _micro_chart_under_tolerance()
    faces = [0, 1]
    before = inj.audit_faces(V, VT, F, FT, faces, include_pairs=True)
    assert before['degenerate_triangles'] == 1 and not LG.exact_legal(before), before['degenerate_triangles']
    VT2, rep = LG.nudge_degenerate_faces(V, VT, F, FT, faces, area_tol=1e-12, target_mult=4.0)
    after = inj.audit_faces(V, VT2, F, FT, faces, include_pairs=True)
    assert LG.exact_legal(after), after
    assert rep['moved'] and rep['moved'][0]['face'] == 1, rep['moved']
    assert rep['max_displacement'] < 1e-4, rep['max_displacement']
    assert np.allclose(VT[0], VT2[0]) and np.allclose(VT[1], VT2[1])
    VT3, rep3 = LG.nudge_degenerate_faces(V, VT, F, FT, faces, area_tol=1e-12, target_mult=4.0)
    assert np.allclose(VT2, VT3) and rep3['moved'] == rep['moved']
    print('OK nudge_degenerate_faces_restores_legal_without_disturbing_chart', rep['moved'], round(rep['max_displacement'], 9))


def test_nudge_degenerate_faces_is_noop_when_already_legal():
    V, VT, F, FT = _micro_chart_under_tolerance()
    VT2, rep = LG.nudge_degenerate_faces(V, VT * 4.0, F, FT, [0, 1], area_tol=1e-12, target_mult=4.0)
    assert np.allclose(VT2, VT * 4.0) and rep['moved'] == [] and rep['unfixed'] == []
    print('OK nudge_degenerate_faces_is_noop_when_already_legal')


def test_nudge_degenerate_faces_makes_progress_on_multi_defect_chart():
    """一个 chart 里有 2 个相邻的退化三角：只修一个仍不合法，nudge 必须按“缺陷数下降”继续推进。"""
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.3],
                   [0.4 + 9.83e-7, 0.3], [0.4, 0.3 + 9.83e-7],
                   [0.4 + 1.2e-6, 0.3 + 1.2e-6], [0.4 + 2.2e-6, 0.3 + 9.0e-7]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4], [3, 5, 6]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4], [3, 6, 5]], dtype=object)
    faces = [0, 1, 2]
    VT2, rep = LG.nudge_degenerate_faces(V, VT, F, FT, faces, area_tol=1e-12, target_mult=4.0, max_rounds=3)
    assert rep['legal'], (rep['audit']['degenerate_triangles'], rep['unfixed'])
    assert len(rep['moved']) >= 1
    print('OK nudge_degenerate_faces_makes_progress_on_multi_defect_chart', len(rep['moved']), rep['unfixed'])


def test_nudge_degenerate_faces_margin_mult_lifts_near_threshold_triangle():
    """margin_mult=4：把 ~2e-12（合法但贴阈值）的微三角抬到 ≥4e-12；默认 margin_mult=1 不动它。"""
    a = 1.42e-6  # 直角边 a → area2 = a² ≈ 2.02e-12
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.3], [0.4 + a, 0.3], [0.4, 0.3 + a]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    faces = [0, 1]
    a2 = lambda arr: abs(inj.triangle_faces(arr, F, FT, [1])[0]['area2'])
    assert 1e-12 < a2(VT) <= 4e-12, a2(VT)
    VT0, rep0 = LG.nudge_degenerate_faces(V, VT, F, FT, faces, area_tol=1e-12, target_mult=4.0)
    assert rep0['moved'] == [] and np.allclose(VT0, VT)
    VT1, rep1 = LG.nudge_degenerate_faces(V, VT, F, FT, faces, area_tol=1e-12, target_mult=4.0, margin_mult=4.0)
    assert rep1['moved'] and rep1['unfixed'] == [] and rep1['legal'], rep1
    assert a2(VT1) > 4e-12, a2(VT1)
    assert rep1['threshold'] == 4e-12 and rep1['margin_mult'] == 4.0
    print('OK nudge_degenerate_faces_margin_mult_lifts_near_threshold', round(a2(VT), 3), '->', round(a2(VT1), 3))


def _legal_square_and_micro():
    a = 1.42e-6
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.3], [0.4 + a, 0.3], [0.4, 0.3 + a]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    return V, VT, F, FT


def test_roundtrip_audit_stable_legal_and_critical_count():
    """四平八稳的合法 chart：内存/回读都 legal，刀锋计数 0；~2e-12 微三角：critical=1（4× 阈值内）。"""
    V, VT, F, FT = _legal_square_and_micro()
    r = LG.roundtrip_audit(V, VT, F, FT)
    assert r['in_memory_legal'] and r['reload_legal'] and r['legal_stable'], r
    assert r['bad_charts_in_memory'] == 0 and r['bad_charts_reload'] == 0
    assert r['degenerate_in_memory'] == 0 and r['degenerate_reload'] == 0
    assert r['critical_triangles'] == 1 and r['min_abs_area2'] <= 4e-12, r
    r0 = LG.roundtrip_audit(V, VT, F, FT, margin_mult=1.0)
    assert r0['critical_triangles'] == 0, r0
    print('OK roundtrip_audit_stable_legal_and_critical_count', r['min_abs_area2'], r['critical_triangles'])


def test_roundtrip_audit_flags_unstable_legal_when_rounding_flips():
    """落盘把微三角压到阈值下（模拟 12 位舍入翻转）：legal_stable 必须 False 且计数对得上。"""
    V, VT, F, FT = _legal_square_and_micro()
    orig = LG.write_uv_obj

    def bad_write(path, V_, VT_, F_, FT_):
        VT2 = np.array(VT_, float, copy=True)
        VT2[4] = VT2[2] + np.array([0.0, 5e-7])   # area2 = 1.42e-6 * 5e-7 = 7.1e-13 <= 1e-12
        orig(path, V_, VT2, F_, FT_)

    LG.write_uv_obj = bad_write
    try:
        r = LG.roundtrip_audit(V, VT, F, FT)
    finally:
        LG.write_uv_obj = orig
    assert r['in_memory_legal'] and not r['reload_legal'] and not r['legal_stable'], r
    assert r['degenerate_in_memory'] == 0 and r['degenerate_reload'] == 1, r
    assert r['bad_charts_in_memory'] == 0 and r['bad_charts_reload'] == 1, r
    print('OK roundtrip_audit_flags_unstable_legal', r['bad_charts_in_memory'], '->', r['bad_charts_reload'])


def test_whole_atlas_scan_cutoff_tracks_area_tol():
    """全图重叠扫描会跳过 |area2| <= 2*area_tol 的三角（数学安全），但门槛须随 area_tol 联动。"""
    a = 1.2247e-6                      # area2 = a² ≈ 1.5e-12：>1e-12 合法，但 <=2e-12 默认不扫
    VT = np.array([[0.05, 0.05], [0.45, 0.05], [0.45, 0.45], [0.05, 0.45],
                   [0.60, 0.60], [0.60 + a, 0.60], [0.60, 0.60 + a]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2, 3], [4, 5, 6]], dtype=object)
    FT = np.array([[0, 1, 2, 3], [4, 5, 6]], dtype=object)
    r1 = LG.whole_atlas_audit(V, VT, F, FT)                 # area_tol=1e-12 → min_area2=2e-12
    assert r1['triangles'] == 2 and r1['bad_charts'] == 0 and r1['whole_pairs'] == 0, r1
    r2 = LG.whole_atlas_audit(V, VT, F, FT, area_tol=1e-13)  # min_area2=2e-13 → 微三角进扫描
    assert r2['triangles'] == 3 and r2['bad_charts'] == 0 and r2['whole_pairs'] == 0, r2
    print('OK whole_atlas_scan_cutoff_tracks_area_tol', r1['triangles'], r2['triangles'])


def _dormant_pair_mesh(L=1.4e-6):
    """A 覆盖 x<=0 半侧（大三角），B=[(-L,0),(L,0),(0,L)] 只有左半落在 A 里：
    重叠 = ~0.98e-12 <= area_tol（whole_atlas_audit 判合法、whole_pairs=0），但 B 自身面积 1.96e-12 > tol。"""
    A = [(0.0, -1.0), (0.0, 1.0), (-1.0, 0.0)]
    B = [(-L, 0.0), (L, 0.0), (0.0, L)]
    V = np.zeros((6, 3)); VT = np.array(A + B, float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    return V, VT, F, FT


def test_subthreshold_overlap_audit_sees_dormant_pair_that_whole_audit_passes():
    V, VT, F, FT = _dormant_pair_mesh()
    wa = LG.whole_atlas_audit(V, VT, F, FT, include_pairs=True)
    assert wa['audit_legal'] is True and wa['whole_pairs'] == 0
    r = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=1e-12, flag_frac=0.25)
    assert r['dormant_pairs'] == 1 and r['dormant_cross_chart'] == 1, r
    assert 0.9 < r['dormant_max_frac'] < 1.0 and r['dormant_flagged'] == 1, r
    d = r['dormant_flagged_detail'][0]
    assert {d['face_a'], d['face_b']} == {0, 1} and d['chart_a'] != d['chart_b']
    assert r['truncated'] is False


def test_subthreshold_overlap_audit_excludes_pair_over_tolerance():
    V, VT, F, FT = _dormant_pair_mesh(L=1.5e-6)  # 重叠 1.125e-12 > tol
    wa = LG.whole_atlas_audit(V, VT, F, FT, include_pairs=True)
    assert wa['audit_legal'] is False and wa['whole_pairs'] == 1
    r = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=1e-12)
    assert r['dormant_pairs'] == 0 and r['dormant_flagged'] == 0 and r['dormant_max_area'] == 0.0


def test_subthreshold_overlap_audit_flag_frac_threshold():
    V, VT, F, FT = _dormant_pair_mesh()
    hi = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=1e-12, flag_frac=0.99)
    assert hi['dormant_pairs'] == 1 and hi['dormant_flagged'] == 0, hi
    lo = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=1e-12, flag_frac=0.5)
    assert lo['dormant_flagged'] == 1, lo


def test_subthreshold_overlap_audit_clean_mesh_has_zero():
    V = np.zeros((6, 3)); VT = np.array([(0, 0), (1, 0), (0, 1), (3, 0), (4, 0), (3, 1)], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object); FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    r = LG.subthreshold_overlap_audit(VT, F, FT)
    assert r['dormant_pairs'] == 0 and r['dormant_max_area'] == 0.0 and r['dormant_flagged'] == 0
    # 共对角线的两三角（邻接接触）：裁剪残差应是精确 0，不能以 ~1e-17 尘埃冒充灰区重叠对
    VT2 = np.array([[0.05, 0.05], [0.45, 0.05], [0.45, 0.45], [0.05, 0.45]], float)
    F2 = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    r2 = LG.subthreshold_overlap_audit(VT2, F2, F2.copy(), area_tol=1e-12)
    assert r2['dormant_pairs'] == 0 and r2['dormant_max_area'] == 0.0, r2


def test_subthreshold_overlap_audit_sees_micro_shallow_overlap():
    # 1e-6 量级微三角浅重叠（0.405×tol）：SAT 法向若未归一化，eps=1e-12 会按 L·距离 量纲
    # 把整对判为分离，灰区审计静默漏报。
    s = 1e-6
    A = [(0.0, 0.0), (s, 0.0), (0.0, s)]
    B = [(x + 1e-7, y) for x, y in A]
    VT = np.array(A + B, float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object); FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    r = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=1e-12)
    assert r['dormant_pairs'] == 1 and 0.35 < r['dormant_max_frac'] < 0.45 and r['dormant_flagged'] == 1, r


def test_nudge_degenerate_faces_rejects_non_triangles():
    V = np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.]])
    VT = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]])
    F = np.array([[0, 1, 2, 3]], dtype=object); FT = F.copy()
    try:
        LG.nudge_degenerate_faces(V, VT, F, FT, [0])
        raise AssertionError("quad input must be rejected instead of silently testing only first 3 corners")
    except ValueError as exc:
        assert "三角面" in str(exc), exc


def _within_and_cross_overlap_mesh():
    """chart A：方块 [0,1,2],[0,2,3] + 同 chart 重叠三角 [0,1,4]（共享 (v0,t0),(v1,t1)）；
    chart B：独立方块 [5,6,7],[5,7,8]（与 A 不重叠）。"""
    VT = np.array([(0.1, 0.1), (0.4, 0.1), (0.4, 0.4), (0.1, 0.4),
                   (0.2, 0.35),                       # 三角 [0,1,4] 的第三点（与 A 重叠）
                   (0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)], float)
    V = np.hstack([VT, np.zeros((len(VT), 1))])
    F = np.array([[0, 1, 2], [0, 2, 3], [0, 1, 4], [5, 6, 7], [5, 7, 8]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3], [0, 1, 4], [5, 6, 7], [5, 7, 8]], dtype=object)
    return V, VT, F, FT


def test_whole_atlas_fast_path_matches_per_chart_overlap_counts():
    """whole_atlas_audit 的快路径（全图扫描按 chart 回填）与逐 chart audit_faces 口径一致。"""
    V, VT, F, FT = _within_and_cross_overlap_mesh()
    groups = LG.inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    manual = [LG.inj.audit_faces(V, VT, F, FT, g, include_pairs=True) for g in groups]
    manual_pairs = sum(int(r['overlap_pairs']) for r in manual)
    manual_bad = sum(1 for r in manual if not LG.exact_legal(r))
    wa = LG.whole_atlas_audit(V, VT, F, FT, include_pairs=True)
    assert wa['within']['overlap_pairs'] == manual_pairs > 0, (wa['within'], manual_pairs)
    assert wa['bad_charts'] == manual_bad == 1, (wa['bad_charts'], manual_bad)
    assert wa['whole_pairs'] == manual_pairs and wa['cross_chart_pairs'] == 0
    # 截断触发回退逐 chart 扫描：within 口径必须与快路径一致
    wa_tr = LG.whole_atlas_audit(V, VT, F, FT, include_pairs=True, max_pairs=1)
    assert wa_tr['whole_pairs'] == 1
    assert wa_tr['within']['overlap_pairs'] == manual_pairs
    assert wa_tr['bad_charts'] == manual_bad


def test_audit_faces_compute_overlaps_false_skips_scan():
    V, VT, F, FT = _within_and_cross_overlap_mesh()
    groups = LG.inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    g = max(groups, key=len)  # chart A（3 面，含重叠）
    full = LG.inj.audit_faces(V, VT, F, FT, g, include_pairs=True)
    skip = LG.inj.audit_faces(V, VT, F, FT, g, include_pairs=False, compute_overlaps=False)
    assert full['overlap_pairs'] > 0 and 'overlap_pairs_detail' in full
    assert skip['overlap_pairs'] == 0 and skip['overlap_faces'] == 0
    assert 'overlap_pairs_detail' not in skip
    assert skip['flipped_faces'] == full['flipped_faces'] == 0
    # compute_overlaps=False 只跳过重叠键；回填 overlap_pairs 后 exact_legal 恢复原判
    skip['overlap_pairs'] = full['overlap_pairs']
    assert LG.exact_legal(skip) == LG.exact_legal(full) is False


def _two_squares_fixture():
    V = np.zeros((8, 3))
    VT = np.array([(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45),
                   (0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    return V, VT, F, FT


def test_roundtrip_audit_accepts_precomputed_mem():
    V, VT, F, FT = _two_squares_fixture()
    mem = LG.whole_atlas_audit(V, VT, F, FT)
    a = LG.roundtrip_audit(V, VT, F, FT)
    b = LG.roundtrip_audit(V, VT, F, FT, mem=mem)
    assert a == b
    assert b['in_memory_legal'] is True and b['reload_legal'] is True and b['legal_stable'] is True


def test_roundtrip_audit_identity_fast_path_matches_full_reload():
    """回读几何逐值无损（≤12 位小数）时走快路径；结果与强制全量回读审计逐键一致。"""
    V, VT, F, FT = _legal_square_and_micro()
    mem = LG.whole_atlas_audit(V, VT, F, FT)
    fast = LG.roundtrip_audit(V, VT, F, FT, mem=mem)
    orig = LG._same_geometry
    LG._same_geometry = lambda *a, **k: False
    try:
        slow = LG.roundtrip_audit(V, VT, F, FT, mem=mem)
    finally:
        LG._same_geometry = orig
    assert fast == slow
    assert fast['in_memory_legal'] and fast['reload_legal'] and fast['legal_stable']


def test_roundtrip_audit_skips_reload_rescan_when_geometry_identical():
    """逐值无损时复用 mem：不再对回读数据调 whole_atlas_audit；有 13 位小数舍入时仍必须重扫。"""
    V, VT, F, FT = _two_squares_fixture()
    mem = LG.whole_atlas_audit(V, VT, F, FT)
    calls = []
    orig = LG.whole_atlas_audit

    def counting(*a, **k):
        calls.append(1)
        return orig(*a, **k)

    LG.whole_atlas_audit = counting
    try:
        r_fast = LG.roundtrip_audit(V, VT, F, FT, mem=mem)
        n_fast = len(calls)
        calls.clear()
        VT13 = np.array(VT, float, copy=True)
        VT13[0, 0] = 0.05000000000004          # 13 位有效位：%.12f 回读必舍入 → 数组不再相同
        r_slow = LG.roundtrip_audit(V, VT13, F, FT)
        n_slow = len(calls)
    finally:
        LG.whole_atlas_audit = orig
    assert n_fast == 0, n_fast
    assert n_slow == 2, n_slow   # mem 未传时算一次内存审计 + 回读几何不同再算一次
    assert r_fast['legal_stable'] is True and r_slow['in_memory_legal'] is True


def test_whole_chart_aggregate_fast_path_matches_per_chart_audit():
    """whole_atlas_audit 非截断快路径（批量 area2 聚合）与逐 chart audit_faces 聚合逐键一致。

    夹具含：合法 chart、反向绕序（镜像）chart、近阈值微三角 chart、退化三角 chart、四边形面；
    并验证 zero_tol_rel / area_tol 变体与缺 UV 角点时的回退报错。
    """
    a = 1.42e-6
    V = np.zeros((14, 3))
    VT = np.array([
        (0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45),       # chart A 正常方
        (0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95),       # chart B 镜像方（FT 反向）
        (0.05, 0.60), (0.05 + a, 0.60), (0.05, 0.60 + a),             # chart C 微三角 area2≈2e-12
        (0.20, 0.80), (0.20, 0.80), (0.20, 0.80),                     # chart D 退化三角
    ], float)
    F = [[0, 1, 2], [0, 2, 3],
         [4, 5, 6], [4, 6, 7],
         [8, 9, 10],
         [11, 12, 13]]
    FT = [[0, 1, 2], [0, 2, 3],
          [4, 6, 5], [4, 7, 6],
          [8, 9, 10],
          [11, 12, 13]]
    F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    for kw in (dict(), dict(zero_tol_rel=0.01), dict(area_tol=1e-13)):
        fast = LG.whole_atlas_audit(V, VT, F, FT, **kw)
        orig = LG._whole_chart_aggregate
        LG._whole_chart_aggregate = lambda *ar, **k: None
        try:
            slow = LG.whole_atlas_audit(V, VT, F, FT, **kw)
        finally:
            LG._whole_chart_aggregate = orig
        assert fast == slow, (kw, fast, slow)
        assert fast['charts'] == 4 and fast['bad_charts'] == 2, fast   # 镜像(chart B) + 退化(chart D)
        assert fast['within']['degenerate_triangles'] == 1, fast
        assert fast['within']['flipped_faces'] == 2, fast              # chart B 两面负面积
        assert fast['within']['canonical_whole_island_mirrored'] == 1, fast
    # 缺 UV 角点：快路径返回 None 回退旧路径，报错文案与原路径一致
    FT_bad = np.array(FT, dtype=object)
    FT_bad[0] = [0, -1, 2]
    try:
        LG.whole_atlas_audit(V, VT, F, FT_bad)
        raise AssertionError('应报 UV 角点缺失')
    except ValueError as e:
        assert '角点缺失' in str(e)


def test_dual_scan_matches_separate_scans_and_whole():
    # 一趟双门槛扫描（scan_tol 低门槛 + area_tol）必须与分别调 _scan_pairs 逐对逐面积一致，
    # 且 whole_atlas_audit 接收 exact area_scan 与自行重扫结果逐键一致（含截断/未截断两种）。
    rng = np.random.default_rng(5)
    m = 90
    VT = []; F = []; FT = []
    for k in range(m):
        c = rng.random(2) * 0.02
        tri = c + rng.uniform(-0.01, 0.01, size=(3, 2))
        base = len(VT)
        VT.extend([list(p) for p in tri]); F.append([base, base + 1, base + 2]); FT.append([base, base + 1, base + 2])
    VT = np.array(VT); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    V = np.array([[p[0], p[1], 0.0] for p in VT])
    groups = [list(range(m))]
    def faces_pairs(sc):
        return [(sc['tris'][j]['face'], sc['tris'][i]['face'], ar) for j, i, ar in sc['pairs']]
    for mp in (40, 100000):
        s1, s2 = LG._scan_pairs_dual(VT, F, FT, groups, scan_tol=1e-18, area_tol=1e-6, eps=1e-12, max_pairs=mp)
        a = LG._scan_pairs(VT, F, FT, groups, scan_tol=1e-18, eps=1e-12, max_pairs=mp)
        b = LG._scan_pairs(VT, F, FT, groups, scan_tol=1e-6, eps=1e-12, max_pairs=mp)
        assert s1['pairs'] == a['pairs'] and s1['pair_area'] == a['pair_area'] and s1['truncated'] == a['truncated']
        assert faces_pairs(s2) == faces_pairs(b) and s2['pair_area'] == b['pair_area'] and s2['truncated'] == b['truncated']
        assert s2['exact'] is True and s2['tris'] is s1['tris']
        w_exact = LG.whole_atlas_audit(V, VT, F, FT, groups=groups, area_tol=1e-6, max_pairs=mp, scan=s2)
        w_rescan = LG.whole_atlas_audit(V, VT, F, FT, groups=groups, area_tol=1e-6, max_pairs=mp)
        for k in w_exact:
            assert w_exact[k] == w_rescan[k], (mp, k, w_exact[k], w_rescan[k])
    print('OK dual_scan_matches_separate_scans_and_whole')

def test_dual_scan_handles_single_triangle_and_empty_scan():
    # find_overlaps 的 n<2 早退分支必须与正常双门槛返回同序同型：
    # (pairs, pair_area_sum, byface, pairs2, pair_area_sum2, byface2)
    VT = np.array([[0.1, 0.1], [0.3, 0.1], [0.1, 0.3]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = np.array([[0, 1, 2]], dtype=object)
    s1, s2 = LG._scan_pairs_dual(VT, F, FT, [[0]], scan_tol=1e-18, area_tol=1e-6)
    assert s1['pairs'] == [] and s1['pair_area'] == 0.0 and s1['truncated'] is False
    assert s2['pairs'] == [] and s2['pair_area'] == 0.0 and s2['truncated'] is False
    assert isinstance(s1['pair_area'], float) and isinstance(s2['pair_area'], float)
    empty = np.array([], dtype=object)
    p, a, b, p2, a2, b2 = inj.find_overlaps([], area_tol=1e-18, second_tol=1e-6)
    assert p == [] and p2 == [] and a == 0.0 and a2 == 0.0 and isinstance(a2, float), (p, a, p2, a2)
    print('OK dual_scan_handles_single_triangle_and_empty_scan')


def test_roundtrip_audit_empty_mesh_does_not_crash():
    # 空图集（0 面）时 whole_atlas_audit 的 within 聚合为空字典；roundtrip 必须给出 0 而不是 KeyError
    V = np.zeros((0, 3), float); VT = np.zeros((0, 2), float)
    F = np.array([], dtype=object); FT = np.array([], dtype=object)
    r = LG.roundtrip_audit(V, VT, F, FT)
    assert r['in_memory_legal'] is True and r['reload_legal'] is True and r['legal_stable'] is True
    assert r['degenerate_in_memory'] == 0 and r['degenerate_reload'] == 0
    assert r['bad_charts_in_memory'] == 0 and r['whole_pairs_reload'] == 0
    print('OK roundtrip_audit_empty_mesh_does_not_crash')


def _grid_quad_chart(mirror=False, u0=0.1, u1=0.5, v0=0.1, v1=0.5, xoff=0.0):
    """3x3 平面网格组成的单个 UV chart；mirror=True 时整岛 signed area 为负。"""
    nx = ny = 2
    V = []; VT = []; F = []; FT = []
    for j in range(ny + 1):
        for i in range(nx + 1):
            V.append([xoff + float(i), float(j), 0.0])
            u = u0 + (u1 - u0) * i / nx
            if mirror:
                u = u0 + (u1 - u0) - (u - u0)
            VT.append([u, v0 + (v1 - v0) * j / ny])
    def vid(i, j): return j * (nx + 1) + i
    for j in range(ny):
        for i in range(nx):
            a, b, c, d = vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)
            F.append([a, b, c]); FT.append([a, b, c])
            F.append([a, c, d]); FT.append([a, c, d])
    return (np.array(V, float), np.array(VT, float),
            np.array(F, dtype=object), np.array(FT, dtype=object))


def test_legalize_pipeline_precanonicalizes_whole_negative_chart():
    V, VT, F, FT = _grid_quad_chart(mirror=True)
    g = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(g) == 1
    r0 = inj.audit_faces(V, VT, F, FT, g[0], include_pairs=False)
    assert r0['canonical_whole_island_mirrored'] is True and not _chart_legal(V, VT, F, FT, g[0]), r0
    # 旧行为敏感性：直接进 repair 会把整岛镜像逐面修掉（fixed_single_faces>0 / charts 膨胀）
    _, _, rep_raw = LG.repair_illegal_charts(V, VT, F, FT)
    assert rep_raw['fixed_single_faces'] > 0 or rep_raw['charts_out'] > 1, rep_raw
    out = LG.legalize_atlas_pipeline(V, VT, F, FT, padding=1, resolution=256, brute_force=False,
                                     fill_grid_res=256, fill_pad_px=1, tri_half=0.02, tri_h=0.04)
    L = out['log']; R = L['final_audit']
    assert L['pre_canonicalize']['mirrored_charts'] == 1, L['pre_canonicalize']
    assert L['repair']['bad_in'] == 0 and L['repair']['fixed_single_faces'] == 0, L['repair']
    assert L['prepack']['charts'] == 1 and len(out['F']) == 8, (L['prepack'], len(out['F']))
    assert R['audit_legal'] and R['whole_pairs'] == 0 and R['bad_charts'] == 0, R
    print('OK legalize_pipeline_precanonicalizes_whole_negative_chart', L['pre_canonicalize'], L['repair'])


def test_legalize_pipeline_repairs_mixed_flip_without_whole_mirror():
    # 共享顶点 A,C 的蝴蝶结四边形：一个三角正面积、一个负面积（局部混合翻面，总面积 0）
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    VT = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 0.1], [1.0, 1.0]], float)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    g = inj.chart_groups_from_corners(F, FT, [0, 1])
    assert len(g) == 1
    areas = []
    for fi in range(2):
        pts = VT[[int(t) for t in FT[fi]]]
        areas.append((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1]) - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0]))
    assert areas[0] > 0 and areas[1] < 0, areas
    out = LG.legalize_atlas_pipeline(V, VT, F, FT, padding=1, resolution=256, brute_force=False,
                                     fill_grid_res=256, fill_pad_px=1, tri_half=0.02, tri_h=0.04)
    L = out['log']; R = L['final_audit']
    assert L['pre_canonicalize']['mirrored_charts'] == 0, L['pre_canonicalize']
    assert L['legalize']['bad_parents'] >= 1, L['legalize']
    assert R['audit_legal'] and R['whole_pairs'] == 0 and R['bad_charts'] == 0 and len(out['F']) == 2, R
    print('OK legalize_pipeline_repairs_mixed_flip_without_whole_mirror', L['legalize'])


def test_legalize_pipeline_handles_overlap_created_by_precanonicalize_and_repeatable():
    # 两个独立 chart 占同一 UV 区域：A 负镜像、B 正常；A 回正后仍与 B 跨岛重叠，后续 pack/relocate 必须清掉
    Va, VTa, Fa, FTa = _grid_quad_chart(mirror=True, u0=0.1, u1=0.5, v0=0.1, v1=0.5, xoff=0.0)
    Vb, VTb, Fb, FTb = _grid_quad_chart(mirror=False, u0=0.1, u1=0.5, v0=0.1, v1=0.5, xoff=10.0)
    na, nb = len(Va), len(Vb); nta = len(VTa)
    V = np.vstack([Va, Vb])
    VT = np.vstack([VTa, VTb])
    F = np.array([list(r) for r in Fa] + [[int(x) + na for x in r] for r in Fb], dtype=object)
    FT = np.array([list(r) for r in FTa] + [[int(x) + nta for x in r] for r in FTb], dtype=object)
    out = LG.legalize_atlas_pipeline(V, VT, F, FT, padding=1, resolution=256, brute_force=False,
                                     fill_grid_res=256, fill_pad_px=1, tri_half=0.02, tri_h=0.04)
    L = out['log']; R = L['final_audit']
    assert L['pre_canonicalize']['mirrored_charts'] == 1, L['pre_canonicalize']
    assert R['audit_legal'] and R['whole_pairs'] == 0 and R['bad_charts'] == 0 and len(out['F']) == 16, R
    charts1 = len(inj.chart_groups_from_corners(out['F'], out['FT'], list(range(len(out['F'])))))
    out2 = LG.legalize_atlas_pipeline(out['V'], out['VT'], out['F'], out['FT'], padding=1, resolution=256,
                                      brute_force=False, fill_grid_res=256, fill_pad_px=1,
                                      tri_half=0.02, tri_h=0.04)
    L2 = out2['log']; R2 = L2['final_audit']
    charts2 = len(inj.chart_groups_from_corners(out2['F'], out2['FT'], list(range(len(out2['F'])))))
    assert L2['pre_canonicalize']['mirrored_charts'] == 0, L2['pre_canonicalize']
    assert R2['audit_legal'] and R2['whole_pairs'] == 0 and R2['bad_charts'] == 0, R2
    assert charts2 <= charts1 + 1, (charts1, charts2)
    print('OK legalize_pipeline_handles_overlap_created_by_precanonicalize_and_repeatable', charts1, charts2)


def test_normalize_legalize_atlas_params_defaults_overrides_and_unknown():
    base = LG.normalize_legalize_atlas_params()
    assert base["padding"] == 2 and base["resolution"] == 2048 and base["brute_force"] is True
    cfg = LG.normalize_legalize_atlas_params({"padding": 1, "resolution": 512}, resolution=256,
                                             merge_same_parent_charts=True)
    assert cfg["padding"] == 1 and cfg["resolution"] == 256 and cfg["merge_same_parent_charts"] is True
    assert base["resolution"] == 2048
    try:
        LG.normalize_legalize_atlas_params({"not_a_param": 1})
    except ValueError:
        pass
    else:
        raise AssertionError("unknown mapping key must fail")
    try:
        LG.normalize_legalize_atlas_params(not_a_param=1)
    except TypeError:
        pass
    else:
        raise AssertionError("unknown keyword must fail")
    print("OK normalize_legalize_atlas_params_defaults_overrides_and_unknown")



def test_normalize_repair_and_nudge_params_name_call_modes_equivalence():
    # repair_illegal_charts: 默认值、params / 关键字 / 旧位置参数等价
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                  [4, 0, 0], [5, 0, 0], [4, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0.8], [2, 2], [2, 3], [3, 2]], float)
    FT = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6]], dtype=object)
    rbase = LG.normalize_repair_illegal_params()
    assert rbase["zero_tol"] == 1e-12 and rbase["greedy_max_faces"] == 256
    assert rbase["verbose"] is False and rbase["return_lineage"] is False
    rkw = dict(zero_tol=1e-11, area_tol=1e-11, eps=1e-11, greedy_max_faces=2,
               verbose=False, return_lineage=True)
    a = LG.repair_illegal_charts(V, VT, F, FT, **rkw)
    b = LG.repair_illegal_charts(V, VT, F, FT, params=rkw)
    c = LG.repair_illegal_charts(V, VT, F, FT, *rkw.values())
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[0], c[0])
    assert a[1].tolist() == b[1].tolist() == c[1].tolist() and a[3] == b[3] == c[3]
    for k in a[2]:
        if k != "elapsed_s":
            assert a[2][k] == b[2][k] == c[2][k], k
    # nudge_degenerate_faces: 默认值、params / 关键字 / 旧位置参数等价
    Vm, VTm, Fm, FTm = _micro_chart_under_tolerance()
    nbase = LG.normalize_nudge_degenerate_params()
    assert nbase["area_tol"] == 1e-12 and nbase["target_mult"] == 4.0 and nbase["safety"] == 1.3
    assert nbase["include_pairs"] is True and nbase["max_rounds"] == 2
    assert nbase["search_dirs"] == 8 and nbase["margin_mult"] == 1.0
    nkw = dict(area_tol=1e-12, target_mult=6.0, safety=1.5, include_pairs=False,
               max_rounds=1, search_dirs=4, margin_mult=1.0)
    na = LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], **nkw)
    nb = LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], params=nkw)
    nc = LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], *nkw.values())
    assert np.array_equal(na[0], nb[0]) and np.array_equal(na[0], nc[0])
    assert na[1] == nb[1] == nc[1]
    for fn in (LG.normalize_repair_illegal_params, LG.normalize_nudge_degenerate_params):
        try:
            fn({"not_a_param": 1})
            assert False, "unknown mapping key must fail"
        except ValueError:
            pass
        try:
            fn(not_a_param=1)
            assert False, "unknown keyword must fail"
        except TypeError:
            pass
    for call in (lambda: LG.repair_illegal_charts(V, VT, F, FT, 1e-12, zero_tol=1e-12),
                 lambda: LG.repair_illegal_charts(V, VT, F, FT, 1e-12, params={"zero_tol": 1e-12}),
                 lambda: LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], 1e-12, area_tol=1e-12),
                 lambda: LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], 1e-12, params={"area_tol": 1e-12})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    try:
        LG.repair_illegal_charts(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7)
        assert False, "too many repair positional config args must fail"
    except TypeError:
        pass
    try:
        LG.nudge_degenerate_faces(Vm, VTm, Fm, FTm, [0, 1], 1, 2, 3, 4, 5, 6, 7, 8)
        assert False, "too many nudge positional config args must fail"
    except TypeError:
        pass
    print("OK normalize_repair_and_nudge_params_name_call_modes_equivalence")


def test_normalize_whole_and_roundtrip_params_name_call_modes_equivalence():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                  [4, 0, 0], [5, 0, 0], [4, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6]], dtype=object)
    VT = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0.8], [2, 2], [2, 3], [3, 2]], float)
    FT = np.array([[0, 1, 2], [0, 1, 3], [4, 5, 6]], dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    wb = LG.normalize_whole_atlas_audit_params()
    assert wb["zero_tol"] == 1e-12 and wb["area_tol"] == 1e-12 and wb["eps"] == 1e-12
    assert wb["include_pairs"] is True and wb["max_pairs"] == 200000
    assert wb["zero_tol_rel"] is None and wb["groups"] is None and wb["scan"] is None
    wkw = dict(zero_tol=1e-11, area_tol=1e-11, eps=1e-11, include_pairs=False,
               max_pairs=500, zero_tol_rel=1e-5, groups=groups, scan=None)
    wa = LG.whole_atlas_audit(V, VT, F, FT, **wkw)
    wp = LG.whole_atlas_audit(V, VT, F, FT, params=wkw)
    wl = LG.whole_atlas_audit(V, VT, F, FT, *wkw.values())
    assert wa == wp == wl
    rb = LG.normalize_roundtrip_audit_params()
    assert rb["zero_tol"] == 1e-12 and rb["margin_mult"] == 4.0
    assert rb["tmp_path"] is None and rb["mem"] is None and rb["groups"] is None
    rkw = dict(zero_tol=1e-11, area_tol=1e-11, eps=1e-11, include_pairs=False,
               max_pairs=500, margin_mult=2.0, tmp_path=None, mem=None, groups=groups)
    ra = LG.roundtrip_audit(V, VT, F, FT, **rkw)
    rp = LG.roundtrip_audit(V, VT, F, FT, params=rkw)
    rl = LG.roundtrip_audit(V, VT, F, FT, *rkw.values())
    assert ra == rp == rl
    for fn in (LG.normalize_whole_atlas_audit_params, LG.normalize_roundtrip_audit_params):
        try:
            fn({"not_a_param": 1})
            assert False, "unknown mapping key must fail"
        except ValueError:
            pass
        try:
            fn(not_a_param=1)
            assert False, "unknown keyword must fail"
        except TypeError:
            pass
    for call in (lambda: LG.whole_atlas_audit(V, VT, F, FT, 1e-12, zero_tol=1e-12),
                 lambda: LG.whole_atlas_audit(V, VT, F, FT, 1e-12, params={"zero_tol": 1e-12}),
                 lambda: LG.roundtrip_audit(V, VT, F, FT, 1e-12, zero_tol=1e-12),
                 lambda: LG.roundtrip_audit(V, VT, F, FT, 1e-12, params={"zero_tol": 1e-12})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    try:
        LG.whole_atlas_audit(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7, 8, 9)
        assert False, "too many whole positional config args must fail"
    except TypeError:
        pass
    try:
        LG.roundtrip_audit(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
        assert False, "too many roundtrip positional config args must fail"
    except TypeError:
        pass
    print("OK normalize_whole_and_roundtrip_params_name_call_modes_equivalence")

CASES = [test_chart_relocation_commits_only_verified_layout, test_split_shared_uv_indices_preserves_unselected_and_reuses_clones,
         test_detach_then_relocate_without_3d_seam_split, test_repair_keeps_uvs_owned_by_other_faces, test_repair_and_reflection_leave_shared_indices_unmodified,
         test_repair_cross_query_prioritizes_cross_chart_candidates,
         test_repair_does_not_shrink_into_an_unlisted_chart, test_roundtrip_audit_empty_mesh_does_not_crash, test_dual_scan_handles_single_triangle_and_empty_scan, test_legalize_pipeline_precanonicalizes_whole_negative_chart, test_legalize_pipeline_repairs_mixed_flip_without_whole_mirror, test_legalize_pipeline_handles_overlap_created_by_precanonicalize_and_repeatable, test_dual_scan_matches_separate_scans_and_whole, test_partition_fold_separates_legal, test_split_charts_to_seams_rebuilds_independent_charts,
         test_canonicalize_mirrors_negative_chart, test_whole_audit_detects_cross_chart_overlap,
         test_fill_zero_uv_faces_places_micro_triangle, test_fill_zero_uv_faces_free_preserves_existing_uv,
         test_resolve_cross_overlaps_is_minimal_and_deduped, test_relocate_cross_overlaps_preserves_area_and_scale,
         test_zero_area_triangle_and_append, test_legalize_atlas_pipeline_end_to_end,
         test_partition_chart_spatial_splits_large_fold_to_legal_quickly,
         test_make_positive_face_uv_and_repair_illegal_charts,
         test_legalize_pipeline_auto_repairs_large_folded_chart,
         test_repair_hybrid_switches_greedy_vs_spatial_by_size,
         test_repair_illegal_charts_lineage_maps_every_face_to_parent,
         test_write_uv_obj_keeps_sub_pixel_uv_precision,
         test_make_positive_face_uv_repairs_sub_area_tol_positive_triangle,
         test_nudge_degenerate_faces_restores_legal_without_disturbing_chart,
         test_nudge_degenerate_faces_is_noop_when_already_legal,
         test_nudge_degenerate_faces_makes_progress_on_multi_defect_chart,
         test_nudge_degenerate_faces_margin_mult_lifts_near_threshold_triangle,
         test_roundtrip_audit_stable_legal_and_critical_count,
         test_roundtrip_audit_flags_unstable_legal_when_rounding_flips,
         test_whole_atlas_scan_cutoff_tracks_area_tol,
         test_subthreshold_overlap_audit_sees_dormant_pair_that_whole_audit_passes,
         test_subthreshold_overlap_audit_excludes_pair_over_tolerance,
         test_subthreshold_overlap_audit_flag_frac_threshold,
         test_subthreshold_overlap_audit_clean_mesh_has_zero,
         test_subthreshold_overlap_audit_sees_micro_shallow_overlap,
         test_nudge_degenerate_faces_rejects_non_triangles,
         test_whole_atlas_fast_path_matches_per_chart_overlap_counts,
         test_audit_faces_compute_overlaps_false_skips_scan,
         test_roundtrip_audit_accepts_precomputed_mem,
         test_roundtrip_audit_identity_fast_path_matches_full_reload,
         test_roundtrip_audit_skips_reload_rescan_when_geometry_identical,
         test_whole_chart_aggregate_fast_path_matches_per_chart_audit,
         test_normalize_repair_and_nudge_params_name_call_modes_equivalence,
         test_normalize_whole_and_roundtrip_params_name_call_modes_equivalence]
if __name__ == '__main__':
    for c in CASES:
        c()
    print('ALL PASS', len(CASES))
