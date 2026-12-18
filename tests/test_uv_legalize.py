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
    # 不再保留未被 FTn 引用的旧 VT，避免 OBJ 写出体积翻倍
    used_vt = {int(t) for row in FTn for t in row}
    assert used_vt == set(range(len(VTn))), (len(VTn), min(used_vt), max(used_vt))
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
    from uv import uv_semantic_core as core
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


def test_xatlas_pack_existing_preserves_aspect_and_reports_atlas():
    # 4:1 矩形 chart：xatlas 输出 atlas 非方形；修复后 UV 必须保持原始 4:1 形状并报告 atlas 尺寸
    V = np.array([[0, 0, 0], [4, 0, 0], [4, 1, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    VT = np.array([[0, 0], [0.8, 0], [0.8, 0.2], [0, 0.2]], float)
    pk = LG.xatlas_pack_existing(V, VT, F, FT, resolution=256, brute_force=False)
    meta = pk['meta']
    for k in ('atlas_width', 'atlas_height', 'atlas_aspect', 'square_scale', 'square_utilization'):
        assert k in meta, meta
    assert meta['atlas_width'] > 0 and meta['atlas_height'] > 0, meta
    assert abs(meta['atlas_aspect'] - meta['atlas_width'] / meta['atlas_height']) < 1e-6, meta
    assert abs(meta['atlas_aspect'] - 1.0) > 0.05, ('本用例需要 xatlas 产出非方形 atlas', meta)
    uv_in = VT[[0, 1, 2]]; uv_out = np.asarray(pk['VT'], float)[[int(t) for t in pk['FT'][0]]]
    r_in = np.linalg.norm(uv_in - np.roll(uv_in, 1, axis=0), axis=1)
    r_out = np.linalg.norm(uv_out - np.roll(uv_out, 1, axis=0), axis=1)
    r_in = r_in / r_in[0]; r_out = r_out / r_out[0]
    assert float(np.max(np.abs(r_in - r_out))) < 0.05, (r_in, r_out, meta)
    bb = np.ptp(np.asarray(pk['VT'], float), axis=0)
    assert bb.min() > 0 and abs((bb[0] / bb[1]) / 4.0 - 1.0) < 0.05, (bb, meta)
    print('OK xatlas_pack_existing_preserves_aspect_and_reports_atlas', meta)


def test_exact_tri_index_catches_thin_triangle_overlap():
    # 极薄三角（约 1px@2048）在栅格占位中容易漏画；精确索引必须能判定候选微三角压进其内部
    thin = np.array([[0.95, 0.5000], [0.995, 0.5005], [0.95, 0.5010]], float)
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2]], dtype=object)
    FT = np.array([[0, 1, 2]], dtype=object)
    VT = thin.copy()
    idx = LG._build_exact_tri_index(VT, F, FT)
    hit = np.array([[0.97, 0.5003], [0.972, 0.5003], [0.971, 0.5007]], float)
    miss = np.array([[0.8, 0.5], [0.81, 0.5], [0.8, 0.51]], float)
    assert LG._tri_overlaps_index(hit, idx) is True
    assert LG._tri_overlaps_index(miss, idx) is False
    print('OK exact_tri_index_catches_thin_triangle_overlap')


def test_converge_atlas_legality_repairs_within_and_cross_overlap():
    # 同一 chart 两个三角局部重叠：converge 应先拆坏 chart，再平移/缩放分离子 chart，最终精确合法
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    VT = np.array([[0.05, 0.05], [0.35, 0.05], [0.05, 0.35], [0.28, 0.30]], float)
    R0 = LG.whole_atlas_audit(V, VT, F, FT)
    assert not R0['audit_legal'] and R0['bad_charts'] >= 1, R0
    VT2, FT2, log = LG.converge_atlas_legality(V, VT, F, FT, grid_res=256, pad_px=1, max_iters=8, max_rounds=2)
    R = log['final_audit']
    assert R['audit_legal'] and R['bad_charts'] == 0 and R['whole_pairs'] == 0, (R, log)
    assert log['repaired'] is True and len(log['rounds']) >= 2, log
    print('OK converge_atlas_legality_repairs_within_and_cross_overlap', len(log['rounds']))


def test_final_audit_gate_raises_on_illegal_atlas():
    ok = {'audit_legal': True, 'bad_charts': 0, 'whole_pairs': 0}
    assert LG.final_audit_gate(ok) is ok
    bad = {'audit_legal': False, 'bad_charts': 1, 'whole_pairs': 2, 'cross_chart_pairs': 0,
           'whole_area': 2.3e-9}
    try:
        LG.final_audit_gate(bad)
    except RuntimeError as e:
        msg = str(e)
        assert 'bad_charts=1' in msg and 'whole_pairs=2' in msg, msg
    else:
        raise AssertionError('final_audit_gate 应对 audit_legal=False 抛错')
    assert LG.final_audit_gate(bad, allow_illegal=True) is bad
    print('OK final_audit_gate_raises_on_illegal_atlas')


def test_pipeline_strict_final_audit_gate_is_wired():
    from unittest import mock
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2]], dtype=object)
    VT = np.array([[0.1, 0.1], [0.5, 0.1], [0.1, 0.5]], float)
    FT = np.array([[0, 1, 2]], dtype=object)
    bad = {'audit_legal': False, 'bad_charts': 1, 'whole_pairs': 2, 'cross_chart_pairs': 0,
           'whole_area': 2.3e-9, 'within': {}, 'charts': 1, 'faces': 1, 'triangles': 1}
    fake = lambda V_, VT_, F_, FT_, **kw: (np.array(VT_, float), np.array(FT_, dtype=object),
                                             {'final_audit': bad, 'repaired': False,
                                              'converged': False, 'rounds': [], 'vt_delta': 0})
    kw = dict(padding=1, resolution=128, brute_force=False, fill_grid_res=128, fill_pad_px=1,
              tri_half=0.02, tri_h=0.04)
    with mock.patch.object(LG, 'converge_atlas_legality', side_effect=fake):
        try:
            LG.legalize_atlas_pipeline(V, VT, F, FT, strict_final_audit=True, **kw)
        except RuntimeError as e:
            assert 'bad_charts=1' in str(e), str(e)
        else:
            raise AssertionError('strict_final_audit=True 时非法 final_audit 必须抛错')
        out = LG.legalize_atlas_pipeline(V, VT, F, FT, strict_final_audit=False, **kw)
        assert out['log']['final_audit']['audit_legal'] is False
    print('OK pipeline_strict_final_audit_gate_is_wired')


def test_occupancy_index_incremental_and_downsampled_search():
    # 两枚互不重叠的方形 chart；验证增量占据索引在 set_anchor / rebuild 后仍然与几何一致，
    # 且降采样搜索（search_resolution=64）仍能无缩放合法分离重叠。
    A = [(0.10, 0.10), (0.30, 0.10), (0.30, 0.30), (0.10, 0.30)]
    B = [(0.50, 0.50), (0.70, 0.50), (0.70, 0.70), (0.50, 0.70)]
    V = []; VT = []; F = []; FT = []
    for k, sq in enumerate((A, B)):
        for (x, y) in sq:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    groups = LG.inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(groups) == 2, groups
    idx = LG._ChartOccupancyIndex(VT, F, FT, groups, 128)
    assert idx.available
    occ0 = idx.occupied_excluding(0)
    # chart0 自身区域被排除、chart1 区域仍占位
    ax, ay = idx.anchors[0]
    bx, by = idx.anchors[1]
    m0 = idx.templates[0][0]; m1 = idx.templates[1][0]
    assert occ0[ay + m0.shape[0] // 2, ax + m0.shape[1] // 2] == 0
    assert occ0[by + m1.shape[0] // 2, bx + m1.shape[1] // 2] == 1
    # 平移 chart1 到 chart0 原锚点：计数总量守恒，且排除 chart0 后该区域应被 chart1 占住
    total = int(idx.counts.sum())
    idx.set_anchor(1, ax, ay)
    assert int(idx.counts.sum()) == total
    occ0_after = idx.occupied_excluding(0)
    assert occ0_after[ay + m0.shape[0] // 2, ax + m0.shape[1] // 2] == 1
    # rebuild 后计数应等于旧总量减去旧模板面积再加新模板面积，且占位图与新几何一致
    VT_scaled = VT.copy(); LG._scale_chart(VT_scaled, groups[1], F, FT, 0.8)
    idx.rebuild(1, VT_scaled, F, FT, groups)
    new_mask = idx.templates[1][0]
    assert int(idx.counts.sum()) == total - int(m1.sum()) + int(new_mask.sum())
    # 重叠场景启用降采样搜索：应保持无损 relocate 且最终 exact audit 合法
    B2 = [(0.20, 0.15), (0.40, 0.15), (0.40, 0.35), (0.20, 0.35)]
    VT3 = VT.copy(); VT3[4:8] = np.array(B2)
    VT4, fixes = LG.relocate_cross_uv_overlaps(V, VT3, F, FT, grid_res=128, pad_px=1, search_resolution=64)
    R = LG.whole_atlas_audit(V, VT4, F, FT)
    assert R['audit_legal'] and R['whole_pairs'] == 0, R
    assert len(fixes) == 1 and fixes[0]['action'] == 'relocate', fixes
    print('OK occupancy_index_incremental_and_downsampled_search', fixes)


def test_repair_illegal_charts_honors_known_bad_ids_and_fast_path():
    # 合法 chart + 单个负面积非法 chart；传入 whole_atlas_audit 的 bad_chart_ids 时应跳过好 chart 复审但结果一致
    from unittest import mock
    V = np.array([[0,0,0],[1,0,0],[0,1,0],[2,0,0],[2,1,0],[3,0,0]], float)
    F = np.array([[0,1,2],[3,4,5]], dtype=object)
    VT = np.array([[0.0,0.0],[0.2,0.0],[0.0,0.2],
                   [0.5,0.5],[0.5,0.7],[0.7,0.5]], float)
    FT = np.array([[0,1,2],[3,4,5]], dtype=object)
    R = LG.whole_atlas_audit(V, VT, F, FT)
    assert not R['audit_legal'] and R['bad_chart_ids'], R
    calls = []
    orig_audit = LG.inj.audit_faces
    def counting_audit(*a, **k):
        calls.append(1)
        return orig_audit(*a, **k)
    # 全量路径
    calls.clear()
    with mock.patch.object(LG.inj, 'audit_faces', side_effect=counting_audit):
        VT_full, FT_full, st_full = LG.repair_illegal_charts(V, VT, F, FT)
    full_calls = len(calls)
    # 已知 bad_chart_ids 路径
    calls.clear()
    with mock.patch.object(LG.inj, 'audit_faces', side_effect=counting_audit):
        VT_s, FT_s, st_s = LG.repair_illegal_charts(V, VT, F, FT, bad_chart_ids=R['bad_chart_ids'])
    smart_calls = len(calls)
    assert smart_calls <= full_calls, (smart_calls, full_calls)  # 第十轮起好 chart 全部由向量化预检跳过，两条路径都只审坏 chart
    assert st_s['charts_in'] == st_full['charts_in'] and st_s['bad_in'] == st_full['bad_in']
    assert st_s['charts_out'] == st_full['charts_out'] and st_s['subcharts'] == st_full['subcharts']
    assert st_s['bad_out'] == 0 and st_full['bad_out'] == 0, (st_s, st_full)
    R2 = LG.whole_atlas_audit(V, VT_s, F, FT_s)
    assert R2['audit_legal'], R2
    # 已知无坏 chart（bad_chart_ids=[]）走快路径：零 audit、几何原样保留
    calls.clear()
    with mock.patch.object(LG.inj, 'audit_faces', side_effect=counting_audit):
        VT_n, FT_n, st_n = LG.repair_illegal_charts(V, VT, F, FT, bad_chart_ids=[])
    assert len(calls) == 0, len(calls)
    assert st_n['bad_in'] == 0 and st_n['bad_out'] == 0 and st_n['charts_out'] == st_n['charts_in']
    assert np.allclose(np.asarray(VT_n, float), VT)
    print('OK repair_illegal_charts_honors_known_bad_ids_and_fast_path', full_calls, smart_calls)


def test_topk_free_positions_matches_global_selection():
    # 局部扩窗 top-k 必须与全图非零+距离排序结果一致（含偏好点在图像外/边缘、稀疏与稠密空闲图）
    rng = np.random.default_rng(20261218)
    for trial in range(24):
        frac = (0.02, 0.2, 0.55, 0.9)[trial % 4]
        free = rng.random((48, 64)) < frac
        if free.sum() < 12:
            free.flat[:12] = True
        px = float(rng.uniform(-4, 68)); py = float(rng.uniform(-4, 52))
        res = LG._topk_free_positions(free, px, py, top_k=8)
        ys, xs = np.nonzero(free)
        d2 = (xs.astype(np.float64) - px) ** 2 + (ys.astype(np.float64) - py) ** 2
        k = min(8, len(d2))
        order = np.argsort(d2)[:k]
        exp = set((int(xs[i]), int(ys[i])) for i in order)
        got_x, got_y = res
        got = set(zip([int(v) for v in got_x], [int(v) for v in got_y]))
        assert got == exp, (trial, frac, px, py, got, exp)
        got_d = (np.asarray(got_x, float) - px) ** 2 + (np.asarray(got_y, float) - py) ** 2
        assert np.all(np.diff(got_d) >= -1e-9), got_d
    empty = np.zeros((10, 10), bool)
    assert LG._topk_free_positions(empty, 5.0, 5.0, top_k=8) is None
    print('OK topk_free_positions_matches_global_selection')


def _quad_atlas(extra=None):
    """返回 4 个铺满 [0,1]² 的四边形 chart（各 2 三角）+ 可选的额外方形 chart。"""
    sqs = [[(0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5)], [(0.5, 0), (1, 0), (1, 0.5), (0.5, 0.5)],
           [(0, 0.5), (0.5, 0.5), (0.5, 1), (0, 1)], [(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)]]
    if extra is not None:
        sqs.append(extra)
    V = []; VT = []; F = []; FT = []
    for k, sq in enumerate(sqs):
        for (x, y) in sq:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    return (np.array(V, float), np.array(VT, float), np.array(F, dtype=object), np.array(FT, dtype=object))


def test_free_shifts_crop_matches_full_inside_window():
    # 窗口化卷积必须与全图卷积在同一 box 内给出同样的“可放位置”，否则会漏掉近处空位、把
    # chart 推远或误判 unresolved（DFT 成本 ∝ 搜索图面积，裁剪是第八轮的主要优化点）
    rng = np.random.default_rng(20261218)
    R = 128
    for trial in range(16):
        occ = (rng.random((R, R)) < (0.06, 0.25, 0.6)[trial % 3]).astype(np.uint8)
        th = int(rng.integers(3, 22)); tw = int(rng.integers(3, 22))
        m = np.zeros((th, tw), np.uint8); m[1:th - 1, 1:tw - 1] = 1
        bx = float(rng.integers(20, R - 20)); by = float(rng.integers(20, R - 20))
        tpl = (m, bx, by)
        pad = 2
        win = int(rng.choice([24, 48, 64]))
        box, origin = LG._search_box(tpl, R, win, pad)
        assert box is not None
        crop = occ[origin[1]:origin[3], origin[0]:origin[2]]
        got = LG._free_shifts_crop(tpl, crop, R, pad, 8, (origin[0], origin[1]), box)
        # 全图基准：把全图结果限制到同一 box、同一 top_k
        full = LG._free_shifts_from_template(tpl, occ, R, pad_px=pad, top_k=8)
        P = R - 1
        exp = []
        for du, dv in full:
            cx = bx + du * P; cy = by + dv * P
            if box[0] - 1e-9 <= cx <= box[2] + 1e-9 and box[1] - 1e-9 <= cy <= box[3] + 1e-9:
                exp.append((round(du, 6), round(dv, 6)))
        got_r = [(round(u, 6), round(v, 6)) for u, v in got]
        assert got_r == exp, (trial, win, got_r, exp)
    print('OK free_shifts_crop_matches_full_inside_window')


def test_free_shifts_auto_escalates_and_matches_full_nearest():
    # 逐档窗口搜索：近处有空位时必须给出与全图一致的最近位移；近处没有时必须扩档找到远处的空位，
    # 不能因为“窗口内没有”就误报无解
    A = [(0.05, 0.05), (0.15, 0.05), (0.15, 0.15), (0.05, 0.15)]
    B = [(0.30, 0.30), (0.40, 0.30), (0.40, 0.40), (0.30, 0.40)]
    V = []; VT = []; F = []; FT = []
    for k, sq in enumerate((A, B)):
        for (x, y) in sq:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    groups = LG.inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    idx = LG._ChartOccupancyIndex(VT, F, FT, groups, 256)
    tgt = 1
    got = LG._free_shifts_auto(idx, tgt, 256, pad_px=1, top_k=8, windows=(32, 64))
    full = LG._free_shifts_from_template(idx.templates[tgt], idx.occupied_excluding(tgt), 256,
                                        pad_px=1, top_k=8)
    assert got and full
    assert (round(got[0][0], 6), round(got[0][1], 6)) == (round(full[0][0], 6), round(full[0][1], 6)), (got[0], full[0])
    # 把占据图铺成“下半张全占、上半张留空”，而目标 chart 位于被占区中间：±16 窗口内必然无解，
    # 必须扩档/全图回退才能找到 120+ texel 之外的空位
    idx2_counts = np.zeros_like(idx.counts)
    idx2_counts[0:200, :] = 1
    idx.counts = idx2_counts
    idx.set_anchor(0, 0, 0)
    anchor_y = int(round(idx.templates[tgt][2]))
    assert anchor_y < 190, anchor_y
    far = LG._free_shifts_auto(idx, tgt, 256, pad_px=1, top_k=8, windows=(16,))
    assert far, '窗口内无空位时必须扩档/全图回退，不能返回空'
    full_far = LG._free_shifts_from_template(idx.templates[tgt], idx.occupied_excluding(tgt), 256,
                                            pad_px=1, top_k=8)
    assert far[0] == full_far[0], (far[0], full_far[0])
    print('OK free_shifts_auto_escalates_and_matches_full_nearest', got[0], far[0])


def test_containment_pair_short_circuits_to_unresolved():
    # 包含关系（小块整个落在大块内部）：局部缩放永远解不开，必须一轮直接记 containment，
    # 不得先白缩两轮 0.95（那会把外层 chart 缩坏并触发一次全图重扫）
    V, VT, F, FT = _quad_atlas([(0.10, 0.10), (0.14, 0.10), (0.14, 0.14), (0.10, 0.14)])
    stats = {}
    VT2, fixes = LG.relocate_cross_uv_overlaps(V, VT, F, FT, grid_res=256, pad_px=1,
                                               allow_shrink=True, shrink_area_limit=None, stats=stats)
    acts = [f['action'] for f in fixes]
    assert acts == ['unresolved'], fixes
    assert fixes[0].get('reason') == 'containment', fixes
    assert np.allclose(VT2, VT), '包含关系不应白缩几何'
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert not R['audit_legal'], '包含关系不应被伪造成合法'
    # 分支计数必须真实反映“条件进了”：否则条件等于没启用（stats 是每次运行可核对的读数）
    assert stats.get('containment_hit') == 1 and stats.get('containment_checked', 0) >= 1, stats
    assert stats.get('rounds_scanned') == 1, stats
    print('OK containment_pair_short_circuits_to_unresolved', acts, stats)


def test_relocate_carries_unresolved_pairs_without_rescan():
    # 一个 chart 同时牵涉“已解决的对”和“未解的对”时，未解的对必须被带到下一轮继续处理
    # （几何没变就不许重扫全图；这条路径曾因 pending 结构与 cross 结构不一致直接崩）
    def sq(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    quads = [sq(0.00, 0.00, 0.25, 1.00),   # 0 大块铺满左半
             sq(0.25, 0.00, 0.50, 1.00),   # 1 大块铺满左半
             sq(0.02, 0.02, 0.17, 0.17),   # 2 T：完全落在 0 里（包含关系，无空位可去）
             sq(0.10, 0.02, 0.25, 0.17),   # 3 C：与 T/0 都重叠
             sq(0.50, 0.00, 1.00, 0.97),   # 4 R：铺满右半，只留顶部 0.03 窄条
             sq(0.55, 0.973, 0.57, 0.993),  # 5 D：小方块，与 E 重叠，可在窄条里横移
             sq(0.56, 0.973, 0.58, 0.993)]  # 6 E
    V = []; VT = []; F = []; FT = []
    for k, q in enumerate(quads):
        for (x, y) in q:
            V.append([x, y, 0.0]); VT.append([x, y])
        base = 4 * k
        for tri in ((0, 1, 2), (0, 2, 3)):
            F.append([base + tri[0], base + tri[1], base + tri[2]])
            FT.append([base + tri[0], base + tri[1], base + tri[2]])
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    VT2, fixes = LG.relocate_cross_uv_overlaps(V, VT, F, FT, grid_res=512, pad_px=1,
                                               allow_shrink=False, search_windows=(16, 32, 64))
    acts = [f['action'] for f in fixes]
    assert 'relocate' in acts, fixes
    assert any(f.get('reason') == 'containment' for f in fixes), fixes
    # 接力生效：第二轮（step>=1）仍处理了包含关系之外、被跳过的对
    assert any(f['step'] >= 1 for f in fixes), fixes
    # D/E 这一对必须被移动干净（包含关系本身仍非法，这里只查这一对）
    groups = LG.inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    n, _s = LG._pair_overlap(LG._chart_tris(VT2, F, FT, groups[5]), LG._chart_tris(VT2, F, FT, groups[6]))
    assert n == 0, '可解的对必须被解决'
    print('OK relocate_carries_unresolved_pairs_without_rescan', acts)


def test_branch_stats_report_actual_hits():
    # 分支统计必须报告真实发生的事件：可解场景要有 relocate_hit 与窗口档位键；
    # 无覆盖、无包含的场景不得出现 containment_hit（防止计数写死/永远 +1 的假统计）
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
    stats = {}
    VT2, fixes, used = LG.relocate_with_uniform_scale_search(
        V, VT, F, FT, scales=(1.0, 0.9), grid_res=512, pad_px=1, search_resolution=512,
        stats=stats)
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert R['audit_legal'] and fixes and fixes[0]['action'] == 'relocate', fixes
    assert stats.get('relocate_hit') == len(fixes), stats
    assert stats.get('rounds_scanned', 0) >= 1, stats
    assert any(k in stats for k in ('win_64', 'win_256', 'win_full')), stats
    assert not stats.get('containment_hit'), stats
    print('OK branch_stats_report_actual_hits', stats)


def test_shrink_area_limit_defers_big_charts_to_caller():
    # 满占 atlas + 一个与 Q0 完全重叠的大 chart：无空位、面积超限 ⇒ 既不平移也不缩放，记 unresolved
    V, VT, F, FT = _quad_atlas([(0.02, 0.02), (0.48, 0.02), (0.48, 0.48), (0.02, 0.48)])
    VT2, fixes = LG.relocate_cross_uv_overlaps(V, VT, F, FT, grid_res=256, pad_px=1,
                                               allow_shrink=True, shrink_area_limit=1024)
    assert [f['action'] for f in fixes] == ['unresolved'], fixes
    assert np.allclose(VT2, VT), 'unresolved 不应改动几何'
    # 不设上限也解不开（完全包含关系）：一轮就记 containment，绝不允许靠反复 ×0.95
    # 把 chart 缩到 0.5 以下，也不允许白缩两轮 0.95 再去全图重扫
    VT3, fixes3 = LG.relocate_cross_uv_overlaps(V, VT, F, FT, grid_res=256, pad_px=1,
                                                allow_shrink=True, shrink_area_limit=None)
    acts = [f['action'] for f in fixes3]
    assert acts == ['unresolved'], fixes3
    assert fixes3[-1].get('reason') == 'containment', fixes3
    assert np.allclose(VT3, VT), '包含关系不应白缩几何'
    R = LG.whole_atlas_audit(V, VT3, F, FT)
    assert not R['audit_legal'], '包含关系不应被伪造成合法'
    print('OK shrink_area_limit_defers_big_charts_to_caller', acts)


def test_uniform_scale_search_escalates_tier_until_clean():
    # 满占 atlas + 小 chart 完全落在 Q0 内：1.0 档无空位；0.9 档留出 0.05 边框带，小 chart 可无损平移
    V, VT, F, FT = _quad_atlas([(0.20, 0.20), (0.245, 0.20), (0.245, 0.245), (0.20, 0.245)])
    VT2, fixes, used = LG.relocate_with_uniform_scale_search(
        V, VT, F, FT, scales=(1.0, 0.9), grid_res=512, pad_px=1, search_resolution=512)
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert used == 0.9, (used, fixes)
    assert R['audit_legal'], (R, fixes)
    assert {f['action'] for f in fixes} <= {'relocate', 'unresolved'}, fixes
    assert sum(1 for f in fixes if f['action'] == 'relocate') >= 1, fixes
    print('OK uniform_scale_search_escalates_tier_until_clean', used, len(fixes))


def test_uniform_scale_search_stops_at_first_clean_tier():
    # 宽裕布局：第一档就全部无损平移，不得继续降档（used_scale 必须等于首档）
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
    VT2, fixes, used = LG.relocate_with_uniform_scale_search(
        V, VT, F, FT, scales=(0.96, 0.92), grid_res=128, pad_px=1, search_resolution=128)
    R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert used == 0.96, (used, fixes)
    assert R['audit_legal'], R
    assert all(abs(f.get('uniform_scale', used) - 0.96) < 1e-12 for f in fixes), fixes
    print('OK uniform_scale_search_stops_at_first_clean_tier', used, len(fixes))


def _zero_area_ref(V, F, area_tol=1e-14):
    V = np.asarray(V, float); out = []
    for fi in range(len(F)):
        f = [int(x) for x in F[fi]]
        if len(f) < 3:
            continue
        p0 = V[f[0]]
        for k in range(1, len(f) - 1):
            a = 0.5 * float(np.linalg.norm(np.cross(V[f[k]] - p0, V[f[k + 1]] - p0)))
            if a <= area_tol:
                out.append([f[0], f[k], f[k + 1]])
    return out


def test_zero_area_triangles_vectorized_matches_profile_loop():
    rng = np.random.RandomState(7)
    V = rng.rand(60, 3)
    F = rng.randint(0, 60, size=(200, 3))
    V[10] = V[11]; V[12] = V[13]
    F[0] = [10, 11, 12]; F[1] = [10, 11, 20]; F[2] = [10, 12, 13]; F[3] = [3, 4, 4]
    F = np.array(F, dtype=object)
    got = LG.find_zero_area_triangles(V, F)
    ref = _zero_area_ref(V, F)
    assert got == ref and len(got) >= 4, (len(got), len(ref), got[:4], ref[:4])
    # 非全三角（多边形 + 不等长行）走回退路径，结果与原逐面循环一致
    Fp = np.array([[0, 1, 2, 3], [3, 4, 5], [10, 11, 12]], dtype=object)
    assert LG.find_zero_area_triangles(V, Fp) == _zero_area_ref(V, Fp)
    # 空面表
    assert LG.find_zero_area_triangles(V, []) == []
    print('OK zero_area_vectorized_matches_profile_loop', len(got))


def test_whole_atlas_audit_reuses_groups_and_split_chart_count():
    V = []; VT = []; F = []; FT = []
    for (x0, y0) in ((0.1, 0.1), (0.6, 0.1)):
        bv = len(V); bt = len(VT)
        for (dx, dy) in ((0, 0), (.2, 0), (.2, .2), (0, .2)):
            V.append([x0 + dx, y0 + dy, 0.0]); VT.append([x0 + dx, y0 + dy])
        F += [[bv, bv + 1, bv + 2], [bv, bv + 2, bv + 3]]
        FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    g = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(g) == 2, g
    R0 = LG.whole_atlas_audit(V, VT, F, FT)
    R1 = LG.whole_atlas_audit(V, VT, F, FT, groups=g)
    assert R0 == R1 and R0['audit_legal'], R0
    # 拆缝后每 chart 独立命名空间：重算分组数必等于 chart_faces 数
    Vn, VTn, Fn, FTn, _fc = LG.split_charts_to_seams(V, VT, F, FT, g)
    gn = inj.chart_groups_from_corners(Fn, FTn, list(range(len(Fn))))
    assert len(gn) == len(g), (len(gn), len(g))
    # FT 对象数组拷贝：内容逐项一致、改行不影响原 FT
    FTc = LG._ft_copy_object_array(FT)
    assert FTc.dtype == object and [list(r) for r in FTc] == [list(r) for r in FT]
    FTc[0] = [99, 98, 97]
    assert list(FT[0]) != [99, 98, 97]
    print('OK whole_atlas_audit_reuses_groups_and_split_chart_count')



def test_occupancy_index_cached_templates_match_rebuild():
    V = []; VT = []; F = []; FT = []
    for (x0, y0) in ((0.1, 0.1), (0.5, 0.3), (0.7, 0.7)):
        b = len(V); bt = len(VT)
        for dx, dy in ((0, 0), (.15, 0), (.15, .12), (0, .12)):
            V.append([x0 + dx, y0 + dy, 0.0]); VT.append([x0 + dx, y0 + dy])
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]; FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    R = 128
    idx1 = LG._ChartOccupancyIndex(VT, F, FT, groups, R)
    cache = idx1.export_templates(VT)
    # 整像素平移每个 chart（与 relocate 的平移候选同构）
    VT2 = VT.copy()
    for ci, faces in enumerate(groups):
        ids = LG._chart_uv_ids(F, FT, faces)
        d = (3 * ci + 1) / float(R - 1)
        VT2[ids] += np.array([d, -d * 0.5])
    idx_ref = LG._ChartOccupancyIndex(VT2, F, FT, groups, R)
    idx_cache = LG._ChartOccupancyIndex(VT2, F, FT, groups, R, cached_templates=cache)
    assert idx_ref.anchors == idx_cache.anchors, (idx_ref.anchors, idx_cache.anchors)
    assert np.array_equal(idx_ref.counts, idx_cache.counts)
    for ci in range(len(groups)):
        assert np.array_equal(idx_ref.occupied_excluding(ci), idx_cache.occupied_excluding(ci))
    print('OK occupancy_index_cached_templates_match_rebuild', idx_cache.anchors)


def test_uniform_scale_search_reuses_templates_in_finishing_pass():
    # 两块填满网格的方块，平移无空间 → 首轮 unresolved=1 ≤ small_fix_tol 触发 allow_shrink=True 收尾 pass
    V = []; VT = []; F = []; FT = []
    for (x0, y0, x1, y1) in ((0.0, 0.0, 0.6, 0.6), (0.5, 0.5, 1.0, 1.0)):
        b = len(V); bt = len(VT)
        for (x, y) in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            V.append([x, y, 0.0]); VT.append([x, y])
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]; FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    calls = {'n': 0}
    orig = LG._chart_template
    def wrap(*a, **k):
        calls['n'] += 1; return orig(*a, **k)
    LG._chart_template = wrap
    try:
        calls['n'] = 0
        VT_off, fx_off, used_off = LG.relocate_with_uniform_scale_search(
            V, VT, F, FT, scales=(0.96, 0.92), grid_res=128, pad_px=1, search_resolution=128,
            small_fix_tol=8, reuse_templates=False)
        n_off = calls['n']
        calls['n'] = 0
        VT_on, fx_on, used_on = LG.relocate_with_uniform_scale_search(
            V, VT, F, FT, scales=(0.96, 0.92), grid_res=128, pad_px=1, search_resolution=128,
            small_fix_tol=8, reuse_templates=True)
        n_on = calls['n']
    finally:
        LG._chart_template = orig
    assert used_off == used_on == 0.96 and fx_off == fx_on, (used_off, used_on, fx_off, fx_on)
    assert np.allclose(VT_off, VT_on)
    assert any(f['action'] == 'shrink' for f in fx_on), fx_on
    assert n_on < n_off, (n_on, n_off)  # 收尾 pass 未再栅格化全部 chart
    assert LG.whole_atlas_audit(V, VT_on, F, FT)['audit_legal']
    print('OK uniform_scale_search_reuses_templates_in_finishing_pass', n_off, '->', n_on)


def test_whole_atlas_audit_array_path_matches_record_reference():
    # 两块部分重叠的方块（跨 chart 重叠有正面积）
    V = []; VT = []; F = []; FT = []
    for (x0, y0) in ((0.1, 0.1), (0.25, 0.2)):
        b = len(V); bt = len(VT)
        for (dx, dy) in ((0, 0), (.3, 0), (.3, .3), (0, .3)):
            V.append([x0 + dx, y0 + dy, 0.0]); VT.append([x0 + dx, y0 + dy])
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]; FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    R = LG.whole_atlas_audit(V, VT, F, FT)
    tris = LG._tri_records(VT, F, FT, groups)
    pairs, parea, _by = inj.find_overlaps(tris)
    cross = sum(1 for a, b, _ar in pairs if tris[a]['gi'] != tris[b]['gi'])
    assert len(pairs) > 0 and cross == len(pairs)
    assert R['whole_pairs'] == len(pairs) and R['cross_chart_pairs'] == cross, R
    assert abs(R['whole_area'] - parea) < 1e-12 and R['triangles'] == len(tris)
    assert not R['audit_legal']
    print('OK whole_atlas_audit_array_path_matches_record_reference', len(pairs), round(R['whole_area'], 6))



def _square_mesh(squares):
    V = []; VT = []; F = []; FT = []
    for (x0, y0, sz) in squares:
        b = len(V); bt = len(VT)
        for (dx, dy) in ((0, 0), (sz, 0), (sz, sz), (0, sz)):
            V.append([x0 + dx, y0 + dy, 0.0]); VT.append([x0 + dx, y0 + dy])
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]; FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    return (np.array(V, float), np.array(VT, float), np.array(F, dtype=object), np.array(FT, dtype=object))


def test_charts_fast_legal_mask_never_false_positive():
    # 多 chart 网格：干净 + 扰动（翻 UV 绕向/压退化/图内重叠/整 chart 镜像）下，预检 True 必 audit_faces 合法
    V, VT, F, FT = _square_mesh([(0.05, 0.05, .2), (0.35, 0.05, .2), (0.65, 0.05, .2), (0.05, 0.45, .2), (0.35, 0.45, .2)])
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(groups) == 5
    m = LG._charts_fast_legal_mask(V, VT, F, FT, groups, check_overlaps=True)
    assert m.all(), m
    for ci, g in enumerate(groups):
        assert LG.exact_legal(inj.audit_faces(V, VT, F, FT, g, include_pairs=False)) == bool(m[ci])
    rng = np.random.RandomState(11)
    for trial in range(16):
        VT2 = VT.copy(); FT2 = FT.copy()
        for ci in range(len(groups)):
            if rng.rand() < 0.5:
                continue
            faces = groups[ci]; mode = (trial + ci) % 5
            fi = faces[rng.randint(len(faces))]
            if mode == 0:      # UV 绕向翻转
                FT2[fi] = list(FT2[fi])[::-1]
            elif mode == 1:    # 压成退化
                t = [int(x) for x in FT2[fi]]; VT2[t[1]] = VT2[t[0]]; VT2[t[2]] = VT2[t[0]]
            elif mode == 2:    # 图内重叠：一面移到另一面位置
                fj = faces[rng.randint(len(faces))]
                t = [int(x) for x in FT2[fi]]; s2 = [int(x) for x in FT2[fj]]
                for a, b in zip(t, s2): VT2[a] = VT2[b]
            elif mode == 3:    # 整 chart 镜像
                ids = sorted({int(t) for f2 in faces for t in FT2[f2]}); VT2[ids, 0] = 1.0 - VT2[ids, 0]
            else:              # 单面翻 UV（混合符号）
                t = [int(x) for x in FT2[fi]]; VT2[t[0]], VT2[t[1]] = VT2[t[1]].copy(), VT2[t[0]].copy()
        m = LG._charts_fast_legal_mask(V, VT2, F, FT2, groups, check_overlaps=True)
        for ci, g in enumerate(groups):
            leg = LG.exact_legal(inj.audit_faces(V, VT2, F, FT2, g, area_tol=1e-12, include_pairs=False))
            assert (not m[ci]) or leg, ('false positive', trial, ci)
    print('OK charts_fast_legal_mask_never_false_positive')


def test_whole_atlas_audit_fast_precheck_matches_full_audit():
    from unittest import mock
    # 含一个干净 chart + 一个翻转 chart + 两个跨 chart 重叠 chart；预检开/关结果必须完全一致
    V, VT, F, FT = _square_mesh([(0.05, 0.05, .2), (0.05, 0.45, .2), (0.4, 0.3, .2), (0.45, 0.35, .2)])
    FT2 = FT.copy()
    FT2[2] = list(FT2[2])[::-1]  # chart#1 翻面
    groups = inj.chart_groups_from_corners(F, FT2, list(range(len(F))))
    R_fast = LG.whole_atlas_audit(V, VT, F, FT2)
    with mock.patch.object(LG, '_charts_fast_legal_mask', side_effect=lambda *a, **k: np.zeros(len(a[4]), bool)):
        R_full = LG.whole_atlas_audit(V, VT, F, FT2)
    assert R_fast == R_full, (R_fast, R_full)
    assert not R_fast['audit_legal'] and R_fast['bad_charts'] >= 1 and R_fast['cross_chart_pairs'] >= 1, R_fast
    print('OK whole_atlas_audit_fast_precheck_matches_full_audit', R_fast['bad_charts'], R_fast['whole_pairs'])


def _tri_arrays_reference(VT, F, FT, groups):
    """旧逐面循环参考实现（r10 之前版本），用于对拍 _tri_arrays 的向量化快路径。"""
    v0 = []; v1 = []; v2 = []; gi = []; fa = []
    for ci, faces in enumerate(groups):
        for fi in faces:
            fi = int(fi)
            ft = [int(t) for t in FT[fi]]
            for k in range(1, len(ft) - 1):
                v0.append(ft[0]); v1.append(ft[k]); v2.append(ft[k + 1])
                gi.append(ci); fa.append(fi)
    if not v0:
        return np.zeros((0, 3, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
    idx = np.stack([np.asarray(v0, np.int64), np.asarray(v1, np.int64), np.asarray(v2, np.int64)], 1)
    A = np.asarray(VT, float)[idx]
    a2 = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1])
          - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0]))
    keep = np.abs(a2) > 2e-12
    return A[keep], np.asarray(gi, np.int64)[keep], np.asarray(fa, np.int64)[keep]


def test_tri_arrays_fast_path_matches_loop():
    rng = np.random.RandomState(21)
    VT = rng.rand(40, 2) * 2.0
    # 等长三角（含退化面积 0 应被过滤）+ 四边形混合行（走回退）
    F_tri = [[0, 1, 2], [2, 1, 3], [4, 4, 5], [6, 7, 8], [8, 7, 9]]
    FT_tri = [[0, 1, 2], [2, 1, 3], [4, 4, 5], [6, 7, 8], [8, 7, 9]]
    cases = [
        (np.asarray(F_tri, np.int64), np.asarray(FT_tri, np.int64), 'int2d'),
        (np.array(F_tri, dtype=object), np.array(FT_tri, dtype=object), 'obj'),
    ]
    for F, FT, tag in cases:
        groups = [[0, 1], [2], [3, 4]]
        A1, g1, f1 = LG._tri_arrays(VT, F, FT, groups)
        A0, g0, f0 = _tri_arrays_reference(VT, F, FT, groups)
        assert np.array_equal(A1, A0) and np.array_equal(g1, g0) and np.array_equal(f1, f0), tag
    casestri = cases[0]
    # 不等长多边形行：整表转换失败 → 回退旧循环，仍须逐元素一致
    Fq_rows = [[0, 1, 2, 3], [4, 5, 6]]
    FTq_rows = [[0, 1, 2, 3], [4, 5, 6]]
    Fq = np.empty(2, dtype=object); FTq = np.empty(2, dtype=object)
    for i in range(2):
        Fq[i] = list(Fq_rows[i]); FTq[i] = list(FTq_rows[i])
    groups = [[0], [1]]
    A1, g1, f1 = LG._tri_arrays(VT, Fq, FTq, groups)
    A0, g0, f0 = _tri_arrays_reference(VT, Fq, FTq, groups)
    assert np.array_equal(A1, A0) and np.array_equal(g1, g0) and np.array_equal(f1, f0)
    # 空 groups
    A1, g1, f1 = LG._tri_arrays(VT, cases[0][0], cases[0][1], [])
    assert A1.shape == (0, 3, 2) and len(g1) == 0 and len(f1) == 0
    print('OK tri_arrays_fast_path_matches_loop', A1.shape)


def test_pair_overlap_vectorized_matches_scalar_loop():
    rng = np.random.RandomState(22)

    def ref_pair(ta, tb, area_tol=1e-12, eps=1e-12):
        n = 0; s = 0.0
        for a in ta:
            amin, amax = a.min(0), a.max(0)
            for b in tb:
                if (b[:, 0].max() < amin[0] - eps or b[:, 0].min() > amax[0] + eps
                        or b[:, 1].max() < amin[1] - eps or b[:, 1].min() > amax[1] + eps):
                    continue
                ok, ar = inj.tri_positive_overlap(a, b, area_tol=area_tol, eps=eps)
                if ok:
                    n += 1; s += ar
        return n, s

    def rand_tris(k, cx, cy, rad=0.12):
        out = []
        for _ in range(k):
            ang = rng.rand(3) * 6.2831853; rr = 0.01 + rad * rng.rand(3)
            out.append(np.stack([cx + rr * np.cos(ang), cy + rr * np.sin(ang)], 1))
        return out

    for trial in range(6):
        cx, cy = rng.rand(2) * 0.5
        ta = rand_tris(7, cx, cy, 0.25); tb = rand_tris(9, cx + 0.07 * rng.rand(), cy + 0.07 * rng.rand(), 0.25)
        n1, s1 = LG._pair_overlap(ta, tb, area_tol=1e-12, eps=1e-12)
        n0, s0 = ref_pair(ta, tb)
        assert n1 == n0 and abs(s1 - s0) < 1e-12, (trial, n1, n0, s1, s0)
    # 纯接触（共边/共点）应为 0
    a = [np.array([[0, 0], [1, 0], [0, 1]], float)]
    b = [np.array([[1, 0], [1, 1], [0, 1]], float)]
    assert LG._pair_overlap(a, b) == (0, 0.0)
    assert LG._pair_overlap([], b) == (0, 0.0) and LG._pair_overlap(a, []) == (0, 0.0)
    print('OK pair_overlap_vectorized_matches_scalar_loop')


def test_occupancy_index_ids_cached_and_export_templates_reuse():
    from unittest import mock
    V = []; VT = []; F = []; FT = []
    for (x0, y0) in ((0.1, 0.1), (0.5, 0.3), (0.7, 0.7)):
        b = len(V); bt = len(VT)
        for dx, dy in ((0, 0), (.15, 0), (.15, .12), (0, .12)):
            V.append([x0 + dx, y0 + dy, 0.0]); VT.append([x0 + dx, y0 + dy])
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]; FT += [[bt, bt + 1, bt + 2], [bt, bt + 2, bt + 3]]
    V = np.array(V, float); VT = np.array(VT, float); F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    R = 128
    calls = []
    orig = LG._chart_uv_ids

    def counting(F2, FT2, faces):
        calls.append(tuple(int(x) for x in faces))
        return orig(F2, FT2, faces)

    with mock.patch.object(LG, '_chart_uv_ids', side_effect=counting):
        idx = LG._ChartOccupancyIndex(VT, F, FT, groups, R)
        assert len(calls) == len(groups), ('构造阶段 id 应每 chart 只算一次', len(calls), len(groups))
        calls.clear()
        cache = idx.export_templates(VT)
        assert len(calls) == 0, ('export_templates 不应重算 ids', len(calls))
        calls.clear()
        idx.rebuild(0, VT, F, FT, groups)
        assert len(calls) == 0, ('rebuild 应复用缓存 ids', len(calls))
        calls.clear()
        VTs = VT.copy(); VTs[:, 0] += 0.01
        idx_c = LG._ChartOccupancyIndex(VTs, F, FT, groups, R, cached_templates=cache)
        assert len(calls) == len(groups), ('缓存模板构造仍每 chart 一次 ids', len(calls), len(groups))
    # 缓存模板结果与全新构造一致
    idx_ref = LG._ChartOccupancyIndex(VTs, F, FT, groups, R)
    assert idx_c.anchors == idx_ref.anchors and np.array_equal(idx_c.counts, idx_ref.counts)
    print('OK occupancy_index_ids_cached_and_export_templates_reuse')


def test_canonicalize_whole_negative_charts_vectorized_matches_loop():
    V, VT, F, FT = _square_mesh([(0.05, 0.05, .2), (0.35, 0.05, .2), (0.65, 0.05, .2), (0.05, 0.45, .2)])
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = VT.copy()
    # 把 #1 整岛镜像成负、#2 单面翻负（整 chart 总面积仍可能为正），其余保持
    ids1 = sorted({int(t) for fi in groups[1] for t in FT[fi]})
    VT2[ids1, 0] = VT2[ids1, 0].min() + VT2[ids1, 0].max() - VT2[ids1, 0]

    def ref(VT0):
        VTc = np.array(VT0, float, copy=True); mir = []
        for ci, faces in enumerate(groups):
            if LG._chart_signed_uv_area(VTc, F, FT, faces) < 0.0:
                VTc = LG.mirror_chart_uv(VTc, F, FT, faces, axis=0); mir.append(ci)
        return VTc, mir

    VT_ref, mir_ref = ref(VT2)
    VT_got, mir_got = LG.canonicalize_whole_negative_charts(V, VT2, F, FT, groups=groups)
    assert mir_got == mir_ref and len(mir_got) >= 1, (mir_got, mir_ref)
    assert np.array_equal(VT_got, VT_ref), np.abs(VT_got - VT_ref).max()
    # groups=None 路径也一致
    VT_g2, mir_g2 = LG.canonicalize_whole_negative_charts(V, VT2, F, FT)
    assert mir_g2 == mir_ref and np.array_equal(VT_g2, VT_ref)
    print('OK canonicalize_whole_negative_charts_vectorized_matches_loop', mir_got)


def test_find_cross_chart_overlaps_uses_cross_mode_and_matches_reference():
    from unittest import mock
    # 5 chart 方形网格，把 #2 平移到 #0 上制造跨图重叠，再翻转 #1 制造图内重叠
    V, VT, F, FT = _square_mesh([(0.05, 0.05, .2), (0.35, 0.05, .2), (0.65, 0.05, .2), (0.05, 0.45, .2), (0.35, 0.45, .2)])
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    ids2 = sorted({int(t) for fi in groups[2] for t in FT[fi]})
    VT2 = VT.copy()
    d0 = VT[sorted({int(t) for fi in groups[0] for t in FT[fi]})].mean(0) - VT[ids2].mean(0)
    VT2[ids2] += np.array([d0[0] + 0.02, d0[1] + 0.01])
    FT2 = FT.copy(); FT2[3] = list(FT2[3])[::-1]  # 图内翻面
    groups2 = inj.chart_groups_from_corners(F, FT2, list(range(len(F))))
    A, gi, _fa = LG._tri_arrays(VT2, F, FT2, groups2)
    ref_pairs, _a, _b = inj.find_overlaps_arrays(A)
    exp = sorted((int(gi[a]), int(gi[b]), float(ar)) for a, b, ar in ref_pairs if int(gi[a]) != int(gi[b]))
    modes = []
    orig = inj.find_overlaps_arrays

    def spy(*args, **kwargs):
        modes.append(kwargs.get('pair_mode'))
        return orig(*args, **kwargs)

    with mock.patch.object(inj, 'find_overlaps_arrays', side_effect=spy):
        got = LG.find_cross_chart_overlaps(VT2, F, FT2, groups2)
    assert modes == ['cross'], modes
    assert sorted((int(a), int(b), float(ar)) for a, b, ar in got) == exp
    assert len(exp) >= 1, len(exp)
    print('OK find_cross_chart_overlaps_uses_cross_mode_and_matches_reference', len(exp))


def test_repair_fast_mask_requests_same_chart_overlap_mode():
    from unittest import mock
    V, VT, F, FT = _square_mesh([(0.05, 0.05, .2), (0.35, 0.05, .2)])
    modes = []
    orig = inj.find_overlaps_arrays

    def spy(*args, **kwargs):
        modes.append(kwargs.get('pair_mode', 'all'))
        return orig(*args, **kwargs)

    with mock.patch.object(inj, 'find_overlaps_arrays', side_effect=spy):
        LG._charts_fast_legal_mask(V, VT, F, FT, inj.chart_groups_from_corners(F, FT, [0, 1]), check_overlaps=True)
    assert modes == ['same'], modes
    # whole_atlas_audit 的全局扫描仍需两类，保持 all
    modes.clear()
    VT2 = VT.copy(); ids1 = sorted({int(t) for t in FT[1].tolist()})
    VT2[ids1] += 0.22
    with mock.patch.object(inj, 'find_overlaps_arrays', side_effect=spy):
        R = LG.whole_atlas_audit(V, VT2, F, FT)
    assert modes == ['all'], modes
    assert R['whole_pairs'] >= 1
    print('OK repair_fast_mask_requests_same_chart_overlap_mode', R['whole_pairs'])


def test_exact_tri_bbox_index_matches_old_index():
    rng = np.random.RandomState(21)
    # 均匀三角网格 + 极薄三角 + 退化三角（应被跳过）
    tris = []
    gx = np.linspace(0, 1, 9); gy = np.linspace(0, 1, 9)
    for iy in range(8):
        for ix in range(8):
            tris.append([[gx[ix], gy[iy]], [gx[ix + 1], gy[iy]], [gx[ix + 1], gy[iy + 1]]])
    tris.append([[0.95, 0.5000], [0.995, 0.5005], [0.95, 0.5010]])  # 薄片
    tris.append([[0.1, 0.9], [0.2, 0.9], [0.15, 0.9]])  # 退化
    VT = np.array([p for t in tris for p in t], float)
    n = len(tris)
    F = np.array([list(range(3 * i, 3 * i + 3)) for i in range(n)], dtype=object)
    FT = np.array([list(range(3 * i, 3 * i + 3)) for i in range(n)], dtype=object)
    old = LG._build_exact_tri_index(VT, F, FT, exclude={3})
    new = LG._ExactTriBBoxIndex(VT, F, FT, exclude={3})
    assert new.fallback is None and len(new.ids) == n - 2  # 排除 1 面 + 退化 1 面
    samples = [np.array([[0.50, 0.50], [0.52, 0.50], [0.50, 0.52]], float),
               np.array([[0.51, 0.51], [0.53, 0.51], [0.51, 0.53]], float),
               np.array([[0.97, 0.5003], [0.972, 0.5003], [0.971, 0.5007]], float),
               np.array([[0.80, 0.55], [0.81, 0.55], [0.80, 0.56]], float)]
    for _ in range(60):
        c = rng.rand(2) * 0.9; a = rng.rand(3) * 6.2831853; r = 0.002 + 0.05 * rng.rand(3)
        samples.append(np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)], 1))
    for p in samples:
        assert new.overlaps(p) == LG._tri_overlaps_index(p, old), p
    # 非均匀多边形（含四边形）→ 回退旧索引，判据一致
    Vm, VTm, Fm, FTm = _mesh([
        [(0, 0, 0.1, 0.1), (1, 0, 0.4, 0.1), (1, 1, 0.4, 0.4), (0, 1, 0.1, 0.4)],
        [(0, 0, 0.6, 0.6), (1, 0, 0.8, 0.6), (0, 1, 0.6, 0.8)],
    ])
    oldm = LG._build_exact_tri_index(VTm, Fm, FTm)
    newm = LG._ExactTriBBoxIndex(VTm, Fm, FTm)
    assert newm.fallback is not None
    hit = np.array([[0.2, 0.2], [0.25, 0.2], [0.2, 0.25]], float)
    miss = np.array([[0.45, 0.45], [0.47, 0.45], [0.45, 0.47]], float)
    for p in (hit, miss):
        assert newm.overlaps(p) == LG._tri_overlaps_index(p, oldm)
    assert newm.overlaps(hit) is True and newm.overlaps(miss) is False
    print('OK exact_tri_bbox_index_matches_old_index')


def test_occupancy_index_reuses_chart_ids():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]], float)
    F = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
    # 两个分离 chart
    VT = np.array([[0.05, 0.05], [0.15, 0.05], [0.05, 0.15],
                   [0.55, 0.55], [0.65, 0.55], [0.55, 0.65]], float)
    FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, [0, 1])
    ids = [LG._chart_uv_ids(F, FT, g) for g in groups]
    occ_ref = LG._ChartOccupancyIndex(VT, F, FT, groups, 64)
    occ = LG._ChartOccupancyIndex(VT, F, FT, groups, 64, chart_ids=ids)
    assert occ.ids is ids, 'chart_ids 应直接复用'
    assert len(occ.templates) == len(occ_ref.templates)
    for (a, b) in zip(occ.templates, occ_ref.templates):
        assert (a is None) == (b is None)
        if a is not None:
            assert np.array_equal(a[0], b[0]) and a[1] == b[1] and a[2] == b[2]
    assert np.array_equal(occ.counts, occ_ref.counts)
    print('OK occupancy_index_reuses_chart_ids')


def test_audit_is_legal_fast_matches_full_audit():
    gx = np.linspace(0.05, 0.85, 5); gy = np.linspace(0.05, 0.85, 5)
    pts = {}; VT = []
    for iy in range(5):
        for ix in range(5):
            pts[(ix, iy)] = len(VT); VT.append([gx[ix], gy[iy]])
    V = np.array([[x, y, 0.0] for (x, y) in VT], float)
    F = []; FT = []
    for iy in range(4):
        for ix in range(4):
            a, b, c, d = pts[(ix, iy)], pts[(ix + 1, iy)], pts[(ix + 1, iy + 1)], pts[(ix, iy + 1)]
            F.append([a, b, c]); FT.append([a, b, c])
            F.append([a, c, d]); FT.append([a, c, d])
    F = np.array(F, dtype=object); FT = np.array(FT, dtype=object)
    allf = list(range(len(F)))
    assert LG._audit_is_legal(V, VT, F, FT, allf, include_pairs=False) is True
    R = inj.audit_faces(V, VT, F, FT, allf, include_pairs=False)
    assert _chart_legal(V, VT, F, FT, allf) is True and R['overlap_pairs'] == 0
    # 翻转一面的 UV 绕序 → fast 不通过，交回完整审计判非法
    FT_bad = np.array([list(r) for r in FT], dtype=object)
    FT_bad[2] = [FT_bad[2][0], FT_bad[2][2], FT_bad[2][1]]
    assert LG._audit_is_legal(V, VT, F, FT_bad, allf, include_pairs=False) is False
    # 两个无共享边的合法三角在 UV 重叠：fast 条件 3 过，但第 4 条重叠拦截 → 必须判非法
    V2 = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    F2 = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    VT2 = np.array([[0.1, 0.1], [0.4, 0.1], [0.1, 0.4], [0.15, 0.15], [0.45, 0.15], [0.15, 0.45]], float)
    FT2 = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    assert inj.faces_fast_legal(V2, VT2, F2, FT2, [0, 1], min_faces=2) is False
    assert LG._audit_is_legal(V2, VT2, F2, FT2, [0, 1], include_pairs=False) is False
    print('OK audit_is_legal_fast_matches_full_audit')


CASES = [test_partition_fold_separates_legal, test_split_charts_to_seams_rebuilds_independent_charts,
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
         test_xatlas_pack_existing_preserves_aspect_and_reports_atlas,
         test_exact_tri_index_catches_thin_triangle_overlap,
         test_converge_atlas_legality_repairs_within_and_cross_overlap,
         test_final_audit_gate_raises_on_illegal_atlas,
         test_pipeline_strict_final_audit_gate_is_wired,
         test_occupancy_index_incremental_and_downsampled_search,
         test_repair_illegal_charts_honors_known_bad_ids_and_fast_path,
         test_topk_free_positions_matches_global_selection,
         test_free_shifts_crop_matches_full_inside_window,
         test_free_shifts_auto_escalates_and_matches_full_nearest,
         test_containment_pair_short_circuits_to_unresolved,
         test_relocate_carries_unresolved_pairs_without_rescan,
         test_branch_stats_report_actual_hits,
         test_shrink_area_limit_defers_big_charts_to_caller,
         test_uniform_scale_search_escalates_tier_until_clean,
         test_uniform_scale_search_stops_at_first_clean_tier,
         test_zero_area_triangles_vectorized_matches_profile_loop,
         test_whole_atlas_audit_reuses_groups_and_split_chart_count,
         test_occupancy_index_cached_templates_match_rebuild,
         test_uniform_scale_search_reuses_templates_in_finishing_pass,
         test_whole_atlas_audit_array_path_matches_record_reference,
         test_charts_fast_legal_mask_never_false_positive,
         test_whole_atlas_audit_fast_precheck_matches_full_audit,
         test_tri_arrays_fast_path_matches_loop, test_pair_overlap_vectorized_matches_scalar_loop,
         test_occupancy_index_ids_cached_and_export_templates_reuse,
         test_canonicalize_whole_negative_charts_vectorized_matches_loop,
         test_find_cross_chart_overlaps_uses_cross_mode_and_matches_reference,
         test_repair_fast_mask_requests_same_chart_overlap_mode,
         test_exact_tri_bbox_index_matches_old_index, test_occupancy_index_reuses_chart_ids,
         test_audit_is_legal_fast_matches_full_audit]
if __name__ == '__main__':
    for c in CASES:
        c()
    print('ALL PASS', len(CASES))
