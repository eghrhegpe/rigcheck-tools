# -*- coding: utf-8 -*-
"""UV 图集合法化端到端编排：xatlas 原生重排料与 legalize_atlas_pipeline 阶段接线。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import collections
import numpy as np
from core.uv_legalize_compat import facade as _facade

from core import uv_injectivity as inj
from core import uv_params as _uv_params
from core.uv_atlas_io import (
    append_zero_area_triangles, fill_zero_uv_faces, fill_zero_uv_faces_free,
    find_zero_area_triangles, find_zero_uv_faces,
)
from core.uv_chart_partition import (
    align_vertices_by_vt, canonicalize_whole_negative_charts, split_charts_to_seams,
)
from core.uv_chart_repair import repair_illegal_charts
from core.uv_overlap_relocate import relocate_cross_uv_overlaps


def xatlas_pack_existing(V, VT, F, FT, padding=2, resolution=2048, brute_force=True,
                         rotate_charts=False, rotate_charts_to_axis=False):
    """用 xatlas 原生 packer 重排已有 UV（必须已是三角面、V/VT 按 chart 拆缝）。返回 packed dict。"""
    import xatlas  # 延迟导入：纯算法测试环境可不装 xatlas
    tris = np.array([[int(v) for v in f] for f in F], dtype=np.uint32)
    if tris.ndim != 2 or tris.shape[1] != 3:
        raise ValueError('xatlas_pack_existing 需要全三角面网格')
    uvs = np.asarray(VT, dtype=np.float32)
    atlas = xatlas.Atlas()
    atlas.add_mesh(np.asarray(V, dtype=np.float32), tris, uvs=uvs)
    co = xatlas.ChartOptions(); co.use_input_mesh_uvs = True
    po = xatlas.PackOptions(); po.bruteForce = bool(brute_force)
    po.rotate_charts = bool(rotate_charts); po.rotate_charts_to_axis = bool(rotate_charts_to_axis)
    po.padding = int(padding); po.resolution = int(resolution)
    atlas.generate(chart_options=co, pack_options=po)
    vm, idx, uv = atlas.get_mesh(0)
    Vp = np.asarray(V, float)[vm]
    Fp = np.array([[int(x) for x in row] for row in idx], dtype=object)
    return dict(V=Vp, VT=np.asarray(uv, float), F=Fp, FT=np.array([list(r) for r in Fp], dtype=object),
                meta=dict(utilization=float(atlas.utilization), xatlas_charts=int(atlas.chart_count)))


_LEGALIZE_ATLAS_DEFAULTS = {
    "ref_V": None, "ref_F": None, "padding": 2, "resolution": 2048,
    "brute_force": True, "rotate_charts": False, "rotate_charts_to_axis": False,
    "zero3_area_tol": 1e-14, "fill_grid_res": 2048, "fill_pad_px": 2,
    "tri_half": 0.0009, "tri_h": 0.0018, "max_iters": 30, "include_pairs": True,
    "repair_greedy_max_faces": 256, "merge_same_parent_charts": False,
    "merge_check_cross_overlap": False, "merge_thresholds": None,
    "merge_max_merges": None, "merge_verbose": False,
}


normalize_legalize_atlas_params = _uv_params.make_param_normalizer(
    _LEGALIZE_ATLAS_DEFAULTS, "legalize_atlas_pipeline")


def legalize_atlas_pipeline(V, VT, F, FT, params=None, **overrides):
    """端到端 UV 合法化/重排料编排（不绑定任何资产路径）。

    输入为已有 UV 候选图集（三角/多边形均可，内部需为三角化面；候选可由 G2/旧 xatlas/Blender 产出），
    可选 ref_V/ref_F 为原始白模，用于补回三维零面积三角面（受 zero3_area_tol 控制）。
    merge_same_parent_charts=True 时在修复与 xatlas 重排之间调用 uv_merge_engine，把同一原始 chart 拆出的
    相邻合法子片按质量门合并回去（merge_check_cross_overlap/merge_thresholds/merge_max_merges 透传）。
    params 可传配置映射，关键字覆盖项仍兼容旧调用（由 normalize_legalize_atlas_params 统一校验）。
    返回 dict(V, VT, F, FT, log)；log 字段兼容蛋糕店员报告结构，便于跨资产复用。
    """
    cfg = normalize_legalize_atlas_params(params, **overrides)
    (ref_V, ref_F, padding, resolution, brute_force, rotate_charts,
     rotate_charts_to_axis, zero3_area_tol, fill_grid_res, fill_pad_px,
     tri_half, tri_h, max_iters, include_pairs, repair_greedy_max_faces,
     merge_same_parent_charts, merge_check_cross_overlap, merge_thresholds,
     merge_max_merges, merge_verbose) = (cfg[k] for k in _LEGALIZE_ATLAS_DEFAULTS)
    base_F, base_V = len(F), len(V)
    zero3 = find_zero_area_triangles(ref_V, ref_F, area_tol=zero3_area_tol) if (ref_V is not None and ref_F is not None) else []
    log = dict(base=dict(F=base_F, V=base_V, zero3_faces_in_white=len(zero3)))

    # 0) 入口契约：裸 xatlas 等候选常把整 chart 在 bbox 内镜像（整岛 signed area 为负）。
    #    必须在 repair 前整体回正，否则逐面负面积会被当成单面非法拆成大量碎片。
    _pre_groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT, _pre_mirrored = canonicalize_whole_negative_charts(V, VT, F, FT, groups=_pre_groups)
    log['pre_canonicalize'] = dict(mirrored_charts=len(_pre_mirrored))

    # 1) exact audit + fast whole-atlas repair (spatial PCA split for large illegal charts,
    #    positive-area fix for negative/degenerate single faces); align V/VT for xatlas.
    if merge_same_parent_charts:
        VT_rep, FT_rep, rep, face_parent = repair_illegal_charts(
            V, VT, F, FT, greedy_max_faces=repair_greedy_max_faces, return_lineage=True)
    else:
        VT_rep, FT_rep, rep = repair_illegal_charts(V, VT, F, FT,
                                                    greedy_max_faces=repair_greedy_max_faces)
    log['repair'] = rep
    log['legalize'] = dict(charts_in=rep['charts_in'], good=rep['charts_in'] - rep['bad_in'],
                           bad_parents=rep['bad_in'], bad_faces=rep['bad_faces_in'],
                           subcharts=rep['subcharts'], charts_after_split=rep['charts_out'],
                           split=rep['split'])
    if merge_same_parent_charts:
        from core import uv_merge_engine as _merge_engine
        _groups = inj.chart_groups_from_corners(F, FT_rep, list(range(len(F))))
        _parents = _merge_engine.chart_parents_from_lineage(_groups, face_parent)
        VT_rep, FT_rep, _groups_m, _mlog = _merge_engine.merge_atlas_charts(
            V, VT_rep, F, FT_rep, groups=_groups, parents=_parents,
            thresholds=merge_thresholds, check_cross_overlap=merge_check_cross_overlap,
            max_merges=merge_max_merges, verbose=merge_verbose)
        log['merge'] = dict(merges=_mlog['merges'], attempts=_mlog['attempts'],
                            rejects=_mlog['rejects'], by_reject=_mlog['by_reject'],
                            before_charts=_mlog['before_charts'],
                            after_charts=_mlog['after_charts'],
                            elapsed_s=_mlog['elapsed_s'])
        log['legalize']['charts_after_merge'] = _mlog['after_charts']
    V, VT, F, FT = align_vertices_by_vt(V, VT_rep, F, FT_rep)

    # 2) seam-split V/VT so packer sees independent charts
    chart_faces = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    Vn, VTn, Fn, FTn, _fcid = split_charts_to_seams(V, VT, F, FT, chart_faces)
    log['prepack'] = dict(V=len(Vn), VT=len(VTn),
                          charts=len(inj.chart_groups_from_corners(Fn, FTn, list(range(len(Fn))))))

    # 3) xatlas native pack existing UVs (no re-unwrap)
    pk = xatlas_pack_existing(Vn, VTn, Fn, FTn, padding=padding, resolution=resolution,
                              brute_force=brute_force, rotate_charts=rotate_charts,
                              rotate_charts_to_axis=rotate_charts_to_axis)
    V2, VT2, F2, FT2 = pk['V'], pk['VT'], pk['F'], pk['FT']
    log['xatlas_pack'] = pk['meta']

    # 4) whole-negative charts mirrored by xatlas -> mirror back inside own bbox
    VT2, mirrored = canonicalize_whole_negative_charts(V2, VT2, F2, FT2)
    log['mirrored_charts'] = len(mirrored)

    # 5) residual cross-chart overlaps -> lossless relocate first, shrink only if needed
    VT2, fixes = relocate_cross_uv_overlaps(V2, VT2, F2, FT2, grid_res=resolution, pad_px=padding,
                                            max_iters=max_iters)
    log['cross_overlap_fixes'] = dict(n=len(fixes),
                                      actions=dict(collections.Counter(f.get('action', 'shrink') for f in fixes)),
                                      factors=dict(collections.Counter(str(round(f['factor'], 3)) for f in fixes)),
                                      detail=fixes)

    # 6) append missing 3D zero-area faces, then fill all zero-UV faces into free gaps / strip fallback
    if zero3:
        V2, VT2, F2, FT2 = append_zero_area_triangles(V2, VT2, F2, FT2, ref_V, zero3)
    dropped = find_zero_uv_faces(VT2, F2, FT2)
    try:
        VT2, FT2, fillmeta = fill_zero_uv_faces_free(
            VT2, F2, FT2, dropped, grid_res=fill_grid_res, pad_px=fill_pad_px,
            tri_half=tri_half, tri_h=tri_h)
    except Exception as e:
        log['fill_free_error'] = '%s: %s' % (type(e).__name__, e)
        VT2, FT2, fillmeta = fill_zero_uv_faces(VT2, F2, FT2, dropped, reserve_w=0.014, pad=0.0008,
                                                tri_half=tri_half, tri_h=tri_h)
    log['fill'] = dict(dropped_and_zero3=len(dropped), zero3_appended=len(zero3), **fillmeta)
    FT2 = np.array([list(map(int, row)) for row in FT2], dtype=object)

    # 7) final exact audit (whole atlas, cross-chart included)
    R = _facade().whole_atlas_audit(V2, VT2, F2, FT2, include_pairs=include_pairs)
    log['final_audit'] = R
    log['geometry'] = dict(F=len(F2), base_F=base_F, zero3_appended=len(zero3),
                           V=len(V2), VT=len(VT2))
    return dict(V=V2, VT=VT2, F=F2, FT=FT2, log=log)
