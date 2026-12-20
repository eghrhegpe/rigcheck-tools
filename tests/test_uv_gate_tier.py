# -*- coding: utf-8 -*-
"""test_uv_gate_tier.py — uv_gate_tier() 四层闸门最小样本矩阵（TDD 先红后绿）。

七类合成样本，逐类断言：原始测量值 / 缺陷类别 / 分层判词，重点钉死两对不许混为一谈：
  · 整岛镜像（whole_island_mirror，整 chart 同向负号、共用边一致，几何可采样）
    ≠ 岛内局部翻折（local_fold，同 chart 内混合符号/局部反向）；
  · 合法堆叠复用（legal_reuse，两 chart UV 全等叠放、3D 面面积匹配）
    ≠ 非法重叠（unexpected_overlap，非全等正面积交叠）。

口径：V/VT/F/FT 均为 0-based；F/FT 为逐面角列表（与 uv_semantic_core.load_obj 同形）。
"""
import os
import sys
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_gate_tier as GT  # noqa: E402


def _mesh(faces, vts=None, z=0.0):
    """faces: list[list[(u,v)]]；每面独立 3D 顶点（z 可给壳高度区分不连通件）。

    vts: 可选全局 VT 列表（复用角点时传入）；默认每面角点独立建 VT。
    返回 (V, VT, F, FT)，0-based。
    """
    V, VT, F, FT = [], [], [], []
    if vts is not None:
        VT = [list(x) for x in vts]
    for fi, face in enumerate(faces):
        fi_idx, ti_idx = [], []
        for (u, v) in face:
            V.append([u, v, z])
            fi_idx.append(len(V) - 1)
            if vts is None:
                VT.append([u, v])
            ti_idx.append(len(VT) - 1 if vts is None else _vt_index(VT, (u, v)))
        F.append(fi_idx)
        FT.append(ti_idx)
    return (np.asarray(V, float), np.asarray(VT, float),
            np.asarray(F, dtype=object), np.asarray(FT, dtype=object))


def _vt_index(VT, uv):
    for i, p in enumerate(VT):
        if abs(p[0] - uv[0]) < 1e-12 and abs(p[1] - uv[1]) < 1e-12:
            return i
    VT.append([uv[0], uv[1]])
    return len(VT) - 1


def _cats(r):
    return [d['category'] for d in r['defects']]


# ---------------------------------------------------------------- 样本 (a) 干净 UV
def t_clean_uv():
    # 共享边的两个三角组成一个 chart（3D 顶点与 UV 角点都复用）
    V = [(0.05, 0.05, 0), (0.45, 0.05, 0), (0.45, 0.45, 0), (0.05, 0.45, 0)]
    VT = [(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45)]
    F = [[0, 1, 3], [1, 2, 3]]
    FT = [[0, 1, 3], [1, 2, 3]]
    r = GT.gate_tier(np.asarray(V, float), np.asarray(VT, float),
                     np.asarray(F, dtype=object), np.asarray(FT, dtype=object), res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert r['verdict']['tiers']['L1'] == 'PASS', r
    assert GT.has_category(r, 'local_fold') is False
    assert GT.has_category(r, 'whole_island_mirror') is False
    assert GT.has_category(r, 'unexpected_overlap') is False
    assert GT.has_category(r, 'degenerate') is False
    # 原始测量必须落地：面数 / chart 数 / 有向面积 / 绝对面积
    raw = r['raw']
    assert raw['faces'] == 2 and raw['charts'] == 1
    assert raw['total_signed_area'] > 0 and raw['total_abs_area'] > 0
    print('OK clean_uv')


# ------------------------------------------------- 样本 (b) 整岛镜像（整 chart 负号）
def t_whole_island_mirror():
    # 两个三角都反向（负有向面积），共用边一致；整岛镜像，不是局部翻折
    V, VT, F, FT = _mesh([
        [(0.05, 0.05), (0.05, 0.45), (0.45, 0.05)],
        [(0.55, 0.05), (0.55, 0.45), (0.95, 0.05)],
    ])
    r = GT.gate_tier(V, VT, F, FT, res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert GT.has_category(r, 'whole_island_mirror') is True, _cats(r)
    assert GT.has_category(r, 'local_fold') is False, _cats(r)
    # 整岛镜像单列归类；按现行口径它不进 L1 硬非法（纹理朝向镜像，映射本身可采样/可烘焙）
    mirror = GT.category(r, 'whole_island_mirror')
    assert mirror['chart_ids'] and mirror['face_ids']
    assert r['raw']['total_signed_area'] < 0
    print('OK whole_island_mirror')


# ------------------------------------------- 样本 (c) 岛内局部翻折（混合符号）
def t_local_fold():
    # 扇形四边形两个 fan 三角一正一负 → mixed sign；局部翻折，硬非法
    V, VT, F, FT = _mesh([
        [(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.2, 0.12)],
    ])
    r = GT.gate_tier(V, VT, F, FT, res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert GT.has_category(r, 'local_fold') is True, _cats(r)
    assert GT.has_category(r, 'whole_island_mirror') is False, _cats(r)
    assert r['verdict']['tiers']['L1'] == 'FAIL', r
    assert r['verdict']['overall'] == 'FAIL'
    fold = GT.category(r, 'local_fold')
    assert fold['face_ids'] and fold['chart_ids']
    print('OK local_fold')


# ------------------------------ 样本 (d) 合法堆叠 / 复用（全等 chart 叠在同一 UV）
def t_legal_stack_reuse():
    # 两个不连通 3D 壳，UV 完全相同（对称复用/表情卡场景）；全等叠放不算非法重叠
    vt = [(0.1, 0.1), (0.4, 0.1), (0.1, 0.4)]
    V = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
         [0.0, 0.0, 1.0], [1.0, 0.0, 1.0], [0.0, 1.0, 1.0]]
    VT = [list(x) for x in vt]
    F = [[0, 1, 2], [3, 4, 5]]
    FT = [[0, 1, 2], [0, 1, 2]]
    r = GT.gate_tier(np.asarray(V, float), np.asarray(VT, float),
                     np.asarray(F, dtype=object), np.asarray(FT, dtype=object), res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert GT.has_category(r, 'legal_reuse') is True, _cats(r)
    assert GT.has_category(r, 'unexpected_overlap') is False, _cats(r)
    assert r['verdict']['tiers']['L1'] != 'FAIL', r
    reuse = GT.category(r, 'legal_reuse')
    assert reuse['face_ids'] and reuse['evidence']['reuse_candidate'] is True
    print('OK legal_stack_reuse')


# ------------------------------------------- 样本 (e) 非法重叠（非全等正面积交叠）
def t_l1_measures_only_triangles_participating_in_repeated_overlaps():
    tri = [(0.1, 0.1), (0.4, 0.1), (0.1, 0.4)]
    away = [(0.6, 0.6), (0.9, 0.6), (0.6, 0.9)]
    V, VT, F, FT = _mesh([tri]*12 + [away])
    with patch.object(GT, "_face_3d_area", wraps=GT._face_3d_area) as area:
        result = GT.gate_tier(V, VT, F, FT, res=64)
    assert area.call_count == 12, area.call_count
    reuse = GT.category(result, "legal_reuse")["evidence"]
    assert reuse["pair_count"] == 66 and len(reuse["pairs"]) == 50, reuse
    assert all(p["geo_area_ratio"] == 1.0 for p in reuse["pairs"])
    assert not GT.has_category(result, "unexpected_overlap")
    no_3d = GT.gate_tier(None, VT, F, FT, res=64)
    pairs = GT.category(no_3d, "legal_reuse")["evidence"]["pairs"]
    assert all(p["geo_area_ratio"] is None for p in pairs)


def t_l1_fan_triangles_do_not_share_a_face_level_cache_entry():
    quad = [(0.1, 0.1), (0.8, 0.1), (0.8, 0.35), (0.1, 0.7)]
    V, VT, F, FT = _mesh([quad, quad[:3], [quad[i] for i in (0, 2, 3)]])
    V[7:, 1] *= 2
    result = GT.gate_tier(V, VT, F, FT, res=64)
    matched = GT.category(result, "legal_reuse")["evidence"]["pairs"]
    rejected = GT.category(result, "unexpected_overlap")["evidence"]["pairs"]
    assert len(matched) == len(rejected) == 1, result
    assert {matched[0]["face_a"], matched[0]["face_b"]} == {0, 1}
    assert {rejected[0]["face_a"], rejected[0]["face_b"]} == {0, 2}
    assert matched[0]["geo_area_ratio"] == 1.0
    assert np.isclose(rejected[0]["geo_area_ratio"], 0.5)


def t_unique_coverage_does_not_double_count_legal_stack():
    a = [(0.1, 0.2), (0.9, 0.2), (0.1, 0.7)]
    for faces, analytical in (([a], 0.2), ([a, a], 0.4)):
        V, VT, F, FT = _mesh(faces)
        if len(faces) == 2:
            V[3:, 2] = 1
        baseline = GT.gate_tier(V, VT, F, FT, res=1024)
        assert 'coverage_diagnostic' not in baseline, baseline
        assert np.isclose(baseline['raw']['coverage_analytical'], analytical), baseline
        if len(faces) == 2:
            assert GT.has_category(baseline, 'legal_reuse'), baseline

        measured = GT.gate_tier(V, VT, F, FT, res=1024, coverage_grid=128)
        diagnostic = measured.pop('coverage_diagnostic')
        assert measured == baseline, (measured, baseline)
        assert 'analytic_bounds' not in diagnostic, diagnostic
        assert diagnostic['grid'] == 128, diagnostic
        assert diagnostic['sampling'] == 'cell_center', diagnostic
        assert diagnostic['clipped_to_unit_square'] is True, diagnostic
        assert abs(diagnostic['unique_raster'] - 0.2) <= 1 / 128, diagnostic
        if len(faces) == 1:
            single_raster = diagnostic['unique_raster']
        else:
            assert diagnostic['unique_raster'] == single_raster, diagnostic
    print('OK unique_coverage_does_not_double_count_legal_stack')


def t_unique_coverage_only_reports_on_valid_l0():
    args = _mesh([[(0.1, 0.1), (0.4, 0.1), (0.1, 0.4)]])
    args[1][0, 0] = np.nan
    baseline = GT.gate_tier(*args)
    opt_in = GT.gate_tier(*args, coverage_grid=128)
    assert baseline['verdict']['tiers']['L0'] == 'FAIL', baseline
    assert 'coverage_diagnostic' not in opt_in, opt_in
    assert opt_in == baseline, (opt_in, baseline)
    assert GT.gate_tier(*args, coverage_bounds=True) == baseline, baseline
    print('OK unique_coverage_only_reports_on_valid_l0')


def _coverage_rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _coverage_analytic_bounds(faces, actual, grid=128):
    args = _mesh(faces)
    baseline = GT.gate_tier(*args, res=128)
    result = GT.gate_tier(*args, res=128, coverage_grid=grid, coverage_bounds=True)
    diagnostics = result.pop('coverage_diagnostic')
    assert result == baseline, (result, baseline)
    bounds = diagnostics['analytic_bounds']
    low, high = bounds['lower'], bounds['upper']
    assert 0 <= low <= high <= 1, bounds
    assert low - 1e-12 <= actual <= high + 1e-12, (actual, bounds)

    rules = result['thresholds']['rules']
    fail, warn = rules['L2_coverage_fail'], rules['L2_coverage_warn']

    def coverage_tier(value):
        return 'FAIL' if value < fail else 'WARN' if value < warn else 'PASS'

    expected = coverage_tier(low)
    if expected != coverage_tier(high):
        expected = 'UNVERIFIED'
    assert bounds['coverage_only_tier'] == expected, bounds
    return diagnostics


def t_coverage_bounds_clip_empty_and_partial_canvas():
    outside = _coverage_rect(1.25, 0.25, 1.75, 0.75)
    partial = _coverage_rect(-0.25, 0.25, 0.25, 0.75)
    for faces, actual in (([outside], 0), ([partial], 0.125), ([outside, partial], 0.125)):
        diag = _coverage_analytic_bounds(faces, actual)
        assert diag['analytic_bounds']['coverage_only_tier'] == 'FAIL', diag
        if actual == 0:
            assert diag['analytic_bounds']['lower'] == diag['analytic_bounds']['upper'] == 0, diag
    print('OK coverage_bounds_clip_empty_and_partial_canvas')


def t_coverage_bounds_can_run_without_raster():
    face = [(0.0, 0.0), (0.5, 0.0), (0.0, 0.5)]
    args = _mesh([face, face])
    before = GT.gate_tier(*args)
    after = GT.gate_tier(*args, coverage_bounds=True)
    diagnostics = after.pop('coverage_diagnostic')
    assert after == before, (after, before)
    assert 'unique_raster' not in diagnostics, diagnostics
    bounds = diagnostics['analytic_bounds']
    assert bounds['lower'] == bounds['upper'] == 0.125, bounds
    assert bounds['coverage_only_tier'] == 'FAIL', bounds
    print('OK coverage_bounds_can_run_without_raster')


def t_coverage_bounds_enclose_area_missed_by_thin_comb_grid():
    # Every strip starts just right of a grid line and ends before its grid center.
    faces = [_coverage_rect(j / 128 + 0.0002, 0.1, j / 128 + 0.0012, 0.9)
             for j in (8, 16, 24, 32)]
    diag = _coverage_analytic_bounds(faces, 4 * 0.001 * 0.8)
    assert diag['unique_raster'] == 0, diag
    assert diag['analytic_bounds']['lower'] > 0, diag
    assert diag['analytic_bounds']['coverage_only_tier'] == 'FAIL', diag
    print('OK coverage_bounds_enclose_area_missed_by_thin_comb_grid')


def t_coverage_bounds_distinguish_exact_truth_from_verdict_evidence():
    first = _coverage_rect(0.0, 0.0, 0.7, 0.52)
    second = _coverage_rect(0.3, 0.0, 1.0, 0.52)
    diag = _coverage_analytic_bounds([first, second], 0.52)
    # Any conservative lower bound that has not crossed 0.50 does not
    # certify a coverage-only PASS, even when the exact fixture truth is PASS.
    bounds = diag['analytic_bounds']
    assert bounds['coverage_only_tier'] in ('UNVERIFIED', 'PASS'), diag
    assert (bounds['coverage_only_tier'] == 'PASS') == (bounds['lower'] >= 0.5), diag
    print('OK coverage_bounds_distinguish_exact_truth_from_verdict_evidence')


def t_equal_area_and_centroid_are_not_proof_of_stacked_reuse():
    # A and B have the same centroid and area; B is A rotated 180°.
    # The central intersection is 0.12 / 0.18 = 2/3 of either triangle.
    a = [(0.1, 0.2), (0.9, 0.2), (0.5, 0.65)]
    b = [(0.9, 0.5), (0.1, 0.5), (0.5, 0.05)]
    V, VT, F, FT = _mesh([a, b])
    V[3:, 2] = 1.0
    r = GT.gate_tier(V, VT, F, FT, res=128)
    assert r['verdict']['tiers']['L1'] == 'FAIL', r
    assert not GT.has_category(r, 'legal_reuse'), _cats(r)
    assert np.isclose(r['raw']['unexpected_overlap_area'], 0.12), r['raw']
    evidence = GT.category(r, 'unexpected_overlap')['evidence']['pairs'][0]
    assert np.isclose(evidence['uv_overlap_coverage_min'], 2.0 / 3.0), evidence
    print('OK equal_area_and_centroid_are_not_proof_of_stacked_reuse')


def t_nearly_coincident_stack_remains_a_reuse_candidate():
    a = np.array([(0.1, 0.2), (0.9, 0.2), (0.5, 0.65)])
    V, VT, F, FT = _mesh([a, a + (0.001, 0.0)])
    V[3:, 2] = 1.0
    r = GT.gate_tier(V, VT, F, FT, res=128)
    assert r['verdict']['tiers']['L1'] == 'WARN', r
    assert not GT.has_category(r, 'unexpected_overlap'), _cats(r)
    evidence = GT.category(r, 'legal_reuse')['evidence']['pairs'][0]
    assert 0.95 < evidence['uv_overlap_coverage_min'] < 1.0, evidence
    print('OK nearly_coincident_stack_remains_a_reuse_candidate')


def t_unexpected_overlap():
    vt = [(0.05, 0.05), (0.75, 0.05), (0.05, 0.75),
          (0.25, 0.2), (0.65, 0.35), (0.25, 0.55)]
    V = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
         [0.0, 0.0, 1.0], [1.0, 0.0, 1.0], [0.0, 1.0, 1.0]]
    F = [[0, 1, 2], [3, 4, 5]]
    FT = [[0, 1, 2], [3, 4, 5]]
    r = GT.gate_tier(np.asarray(V, float), np.asarray(vt, float),
                     np.asarray(F, dtype=object), np.asarray(FT, dtype=object), res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert GT.has_category(r, 'unexpected_overlap') is True, _cats(r)
    assert r['verdict']['tiers']['L1'] == 'FAIL', r
    assert r['verdict']['overall'] == 'FAIL'
    ov = GT.category(r, 'unexpected_overlap')
    assert ov['face_ids'] and ov['evidence']['pair_count'] > 0
    print('OK unexpected_overlap')


# ------------------------------------------- 样本 (f) L0 数据非法（NaN / 缺角点 / 越界索引）
def t_l0_nonfinite_uv():
    V, VT, F, FT = _mesh([[(0.1, 0.1), (0.4, 0.1), (0.1, 0.4)]])
    VT[0] = [np.nan, 0.2]
    r = GT.gate_tier(V, VT, F, FT, res=1024)
    assert r['verdict']['tiers']['L0'] == 'FAIL', r
    assert r['verdict']['overall'] == 'FAIL'
    assert GT.has_category(r, 'nonfinite_uv') is True, _cats(r)
    print('OK l0_nonfinite_uv')


def t_l0_missing_corner():
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    VT = [[0.1, 0.1], [0.4, 0.1], [0.1, 0.4]]
    F = [[0, 1, 2]]
    FT = [[-1, 1, 2]]   # 缺角点（OBJ 无 vt 时的 -1 占位）
    r = GT.gate_tier(np.asarray(V, float), np.asarray(VT, float),
                     np.asarray(F, dtype=object), np.asarray(FT, dtype=object), res=1024)
    assert r['verdict']['tiers']['L0'] == 'FAIL', r
    assert GT.has_category(r, 'missing_corner') is True, _cats(r)
    print('OK l0_missing_corner')


def t_l0_illegal_index():
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    VT = [[0.1, 0.1], [0.4, 0.1]]
    F = [[0, 1, 2]]
    FT = [[0, 1, 99]]   # 越界索引
    r = GT.gate_tier(np.asarray(V, float), np.asarray(VT, float),
                     np.asarray(F, dtype=object), np.asarray(FT, dtype=object), res=1024)
    assert r['verdict']['tiers']['L0'] == 'FAIL', r
    assert GT.has_category(r, 'illegal_index') is True, _cats(r)
    print('OK l0_illegal_index')


def _assert_bad_face_data(F, FT):
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    VT = np.array([[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]], float)
    r = GT.gate_tier(V, VT, F, FT, res=128)
    assert r['schema'] == 'uv_gate_tier/v1', r
    assert r['verdict']['tiers']['L0'] == 'FAIL', r
    assert r['verdict']['overall'] == 'FAIL', r
    assert r['verdict']['not_evaluated_tiers'] == ['L1', 'L2', 'L3'], r
    assert r['verdict']['reasons'] and any(d['severity'] == 'hard' for d in r['defects']), r
    return r


def t_l0_missing_ft_row():
    _assert_bad_face_data([[0, 1, 2], [0, 2, 3]], [[0, 1, 2]])


def t_l0_excess_ft_row():
    _assert_bad_face_data([[0, 1, 2]], [[0, 1, 2], [0, 2, 3]])


def t_l0_short_ft_face():
    _assert_bad_face_data([[0, 1, 2, 3]], [[0, 1, 2]])


def t_l0_long_ft_face():
    _assert_bad_face_data([[0, 1, 2]], [[0, 1, 2, 3]])


def t_l0_negative_f_index():
    _assert_bad_face_data([[0, 1, -1]], [[0, 1, 2]])


def t_l0_out_of_range_f_index():
    _assert_bad_face_data([[0, 1, 4]], [[0, 1, 2]])


def t_l0_fractional_f_index():
    _assert_bad_face_data([[0, 1, 2.5]], [[0, 1, 2]])


def t_l0_malformed_uv_and_missing_geometry_are_distinct():
    V, VT, F, FT = _mesh([[(0.1, 0.1), (0.7, 0.1), (0.1, 0.7)]])
    invalid = GT.gate_tier(V, VT[:, 0], F, FT, res=128)
    assert invalid['verdict']['tiers']['L0'] == 'FAIL', invalid
    assert invalid['verdict']['not_evaluated_tiers'] == ['L1', 'L2', 'L3'], invalid
    uv_only = GT.gate_tier(None, VT, F, FT, res=128)
    assert uv_only['verdict']['tiers']['L0'] == 'PASS', uv_only
    assert uv_only['raw']['coverage_analytical'] > 0, uv_only
    assert uv_only['raw']['density_p5_ratio'] is None, uv_only
    assert 'not_evaluated_tiers' not in uv_only['verdict'], uv_only


# ------------------------------------------------- 样本 (g) 退化零面积面
def t_degenerate_zero_area():
    # 三点共线 → UV 零面积退化面
    V, VT, F, FT = _mesh([[(0.1, 0.1), (0.4, 0.1), (0.7, 0.1)]])
    r = GT.gate_tier(V, VT, F, FT, res=1024)
    assert r['verdict']['tiers']['L0'] == 'PASS', r
    assert GT.has_category(r, 'degenerate') is True, _cats(r)
    deg = GT.category(r, 'degenerate')
    assert deg['face_ids']
    print('OK degenerate_zero_area')


# ------------------------------------------------- 返回结构契约
def t_return_contract():
    V, VT, F, FT = _mesh([
        [(0.05, 0.05), (0.45, 0.05), (0.05, 0.45)],
        [(0.45, 0.05), (0.45, 0.45), (0.05, 0.45)],
    ])
    r = GT.gate_tier(V, VT, F, FT, res=1024)
    assert set(r.keys()) == {'schema', 'raw', 'defects', 'verdict', 'thresholds'}, r.keys()
    assert r['schema'] == 'uv_gate_tier/v1'
    assert set(r['verdict']['tiers'].keys()) == {'L0', 'L1', 'L2', 'L3'}
    for d in r['defects']:
        assert {'category', 'severity', 'face_ids', 'chart_ids', 'bbox', 'area', 'evidence'} <= set(d), d
    # L3 只做读数，不产出硬闸门档
    assert r['verdict']['tiers']['L3'] == 'READONLY'
    print('OK return_contract')

def t_certificate_opt_in_preserves_formal_gate():
    tri = [(0., 0.), (1., 0.), (0., 1.)]
    mesh = _mesh([tri])
    original = GT.gate_tier(*mesh, coverage_bounds=True)
    combined = GT.gate_tier(*mesh, coverage_bounds=True, coverage_grid=64)
    bounds = combined.pop("coverage_diagnostic")["analytic_bounds"]
    assert 0. < bounds["certified_cell_lower"] < .5
    original_bounds = original.pop("coverage_diagnostic")["analytic_bounds"]
    assert "certified_cell_lower" not in original_bounds
    assert combined == original and bounds["coverage_only_tier"] == "PASS"
    fewer = GT.gate_tier(*mesh, coverage_bounds=True, coverage_grid=63)
    assert "certified_cell_lower" not in fewer["coverage_diagnostic"]["analytic_bounds"]


def t_identical_coverage_is_not_proof_of_reuse():
    uv = [(.1, .2), (.9, .2), (.5, .65)] * 2
    f = [[0, 1, 2], [3, 4, 5]]
    vertices = np.array([(0., 0., 0.), (1., 0., 0.), (0., 1., 0.),
                         (0., 0., 1.), (1., 0., 1.), (0., 1., 1.)])
    legal = GT.gate_tier(vertices, uv, f, f, coverage_grid=128, coverage_bounds=True)
    vertices[5, 1] = 2.
    mismatch = GT.gate_tier(vertices, uv, f, f, coverage_grid=128, coverage_bounds=True)
    assert legal["coverage_diagnostic"] == mismatch["coverage_diagnostic"]
    assert GT.has_category(legal, "legal_reuse") and legal["verdict"]["tiers"]["L1"] == "WARN"
    assert GT.has_category(mismatch, "unexpected_overlap")
    assert mismatch["verdict"]["tiers"]["L1"] == "FAIL"




def t_gate_tier_param_modes_and_bind_legacy():
    d = GT.normalize_gate_tier_params()
    assert d == {"res": 2048, "whitelist_reuse": None,
                 "coverage_grid": None, "coverage_bounds": False}
    data = _mesh([[(0.1, 0.1), (0.4, 0.1), (0.4, 0.4)],
                  [(0.1, 0.1), (0.4, 0.4), (0.1, 0.4)]])
    V, VT, F, FT = data
    opts = dict(res=128, whitelist_reuse=None, coverage_grid=64, coverage_bounds=True)
    a = GT.gate_tier(V, VT, F, FT, **opts)
    b = GT.gate_tier(V, VT, F, FT, params=opts)
    c = GT.gate_tier(V, VT, F, FT, *opts.values())
    assert a == b == c
    assert GT.gate_tier(V, VT, F, FT) == GT.gate_tier(V, VT, F, FT, res=2048)
    try:
        GT.normalize_gate_tier_params({"not_a_param": 1})
        assert False, "unknown mapping key must fail"
    except ValueError:
        pass
    try:
        GT.normalize_gate_tier_params(not_a_param=1)
        assert False, "unknown keyword must fail"
    except TypeError:
        pass
    for call in (lambda: GT.gate_tier(V, VT, F, FT, 128, res=128),
                 lambda: GT.gate_tier(V, VT, F, FT, 128, params={"res": 128}),
                 lambda: GT.gate_tier(V, VT, F, FT, 1, 2, 3, 4, 5)):
        try:
            call()
            assert False, "duplicate/extra config args must fail"
        except TypeError:
            pass
    print("OK gate_tier_param_modes_and_bind_legacy")

CASES = [t_clean_uv, t_whole_island_mirror, t_local_fold, t_legal_stack_reuse,
         t_l1_measures_only_triangles_participating_in_repeated_overlaps,
         t_l1_fan_triangles_do_not_share_a_face_level_cache_entry,
         t_unique_coverage_does_not_double_count_legal_stack,
         t_unique_coverage_only_reports_on_valid_l0,
         t_certificate_opt_in_preserves_formal_gate,
         t_identical_coverage_is_not_proof_of_reuse,
         t_coverage_bounds_clip_empty_and_partial_canvas,
         t_coverage_bounds_can_run_without_raster,
         t_coverage_bounds_enclose_area_missed_by_thin_comb_grid,
         t_coverage_bounds_distinguish_exact_truth_from_verdict_evidence,
         t_equal_area_and_centroid_are_not_proof_of_stacked_reuse,
         t_nearly_coincident_stack_remains_a_reuse_candidate,
         t_unexpected_overlap, t_l0_nonfinite_uv, t_l0_missing_corner,
         t_l0_illegal_index, t_l0_missing_ft_row, t_l0_excess_ft_row,
         t_l0_short_ft_face, t_l0_long_ft_face, t_l0_negative_f_index,
         t_l0_out_of_range_f_index, t_l0_fractional_f_index,
         t_l0_malformed_uv_and_missing_geometry_are_distinct, t_degenerate_zero_area, t_return_contract,
         t_gate_tier_param_modes_and_bind_legacy]

if __name__ == '__main__':
    for c in CASES:
        c()
    print('ALL PASS', len(CASES))
