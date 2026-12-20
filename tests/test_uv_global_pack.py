# -*- coding: utf-8 -*-
"""uv_global_pack 单测：零缩放全局刚体重排（平移/90°旋转、碰撞掩膜、目标引导、失败/缩放回退）。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_global_pack as GP
from tools.uv import uv_injectivity as inj
from tools.uv import uv_legalize as LG


def _two_squares():
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2]], dtype=object)
    VT = np.array([[0.05, 0.05], [0.15, 0.05], [0.15, 0.15], [0.05, 0.15],
                   [0.70, 0.70], [0.90, 0.70], [0.90, 0.90], [0.70, 0.90]], float)
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    return V, VT, F, FT


def test_pack_charts_global_zero_scale_is_rigid_exact_and_deterministic():
    V, VT, F, FT = _two_squares()
    r = GP.pack_charts_global(VT, F, FT, resolution=128, padding=1, margin=1)
    assert r['stats']['charts'] == 2 and r['stats']['shrink_count'] == 0, r['stats']
    assert r['stats']['scale_all'] == 1.0, r['stats']
    assert len(r['groups']) == 2 and len(r['FT']) == len(F)
    VT2 = np.asarray(r['VT'], float)
    assert VT2.min() >= -1e-12 and VT2.max() <= 1.0 + 1e-12, (VT2.min(), VT2.max())
    for gr in r['groups']:
        assert LG.exact_legal(inj.audit_faces(V, VT2, F, np.asarray(r['FT'], dtype=object), gr, include_pairs=False))
    whole = inj.audit_faces(V, VT2, F, np.asarray(r['FT'], dtype=object), list(range(len(F))), include_pairs=False)
    assert LG.exact_legal(whole), whole
    # 每 chart UV 面积守恒（刚体 90° 旋转只可能符号不变）
    g0 = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    for a, b in zip(g0, r['groups']):
        a0 = sum(0.5 * abs((VT[int(FT[fi][1])][0] - VT[int(FT[fi][0])][0]) * (VT[int(FT[fi][2])][1] - VT[int(FT[fi][0])][1])
                           - (VT[int(FT[fi][1])][1] - VT[int(FT[fi][0])][1]) * (VT[int(FT[fi][2])][0] - VT[int(FT[fi][0])][0]))
                 for fi in a)
        a1 = sum(0.5 * abs((VT2[int(r['FT'][fi][1])][0] - VT2[int(r['FT'][fi][0])][0]) * (VT2[int(r['FT'][fi][2])][1] - VT2[int(r['FT'][fi][0])][1])
                           - (VT2[int(r['FT'][fi][1])][1] - VT2[int(r['FT'][fi][0])][1]) * (VT2[int(r['FT'][fi][2])][0] - VT2[int(r['FT'][fi][0])][0]))
                 for fi in b)
        assert abs(a0 - a1) < 1e-12, (a0, a1)
    r2 = GP.pack_charts_global(VT, F, FT, resolution=128, padding=1, margin=1)
    assert np.allclose(r['VT'], r2['VT']) and r['placements'] == r2['placements']
    # padding 必须真正向外扩展占据掩膜（不是只在 bbox 内膨胀）
    rp0 = GP.pack_charts_global(VT, F, FT, resolution=128, padding=0, margin=1)
    rp2 = GP.pack_charts_global(VT, F, FT, resolution=128, padding=2, margin=1)
    assert rp0['stats']['occupied_cells'] < r['stats']['occupied_cells'] < rp2['stats']['occupied_cells'], (rp0['stats'], r['stats'], rp2['stats'])
    print('OK pack_charts_global_zero_scale_is_rigid_exact_and_deterministic', r['stats'])


def test_pack_charts_global_rotation_flags_and_targets():
    V, VT, F, FT = _two_squares()
    r = GP.pack_charts_global(VT, F, FT, resolution=128, padding=1, margin=1,
                              rotate_flags=[False, False], targets=[(0.25, 0.25), (0.75, 0.75)])
    assert all(pl['angle_deg'] == 0 for pl in r['placements']), r['placements']
    # 目标引导：两个小图各自靠近目标质心（像素量化误差内）
    for pl, tgt in zip(r['placements'], [(0.25, 0.25), (0.75, 0.75)]):
        cx, cy = pl['centroid']
        assert abs(cx - tgt[0]) < 0.03 and abs(cy - tgt[1]) < 0.03, (pl, tgt)
    # 默认允许 90° 旋转时角度在四档内且仍精确合法
    r2 = GP.pack_charts_global(VT, F, FT, resolution=128, padding=1, margin=1)
    assert all(pl['angle_deg'] in (0, 90, 180, 270) for pl in r2['placements'])
    print('OK pack_charts_global_rotation_flags_and_targets', [pl['angle_deg'] for pl in r['placements']])


def test_pack_charts_global_fails_cleanly_when_too_large_and_shrinks_if_allowed():
    # 0.96 宽三角在 32 分辨率 + padding1 + margin1 下 scale=1 放不下；allow_shrink=True 用 0.97^n 回退
    VT = np.array([[0.02, 0.02], [0.98, 0.02], [0.02, 0.50]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = np.array([[0, 1, 2]], dtype=object)
    try:
        GP.pack_charts_global(VT, F, FT, resolution=32, padding=1, margin=1, allow_shrink=False)
        assert False, 'expected RuntimeError'
    except RuntimeError as e:
        assert 'pack' in str(e).lower() or 'fail' in str(e).lower(), str(e)
    r = GP.pack_charts_global(VT, F, FT, resolution=32, padding=1, margin=1, allow_shrink=True,
                              shrink_trials=12)
    assert r['stats']['shrink_count'] == 1 and r['stats']['scale_all'] < 1.0, r['stats']
    pl = r['placements'][0]
    assert 0.5 < pl['scale'] < 1.0, pl
    VT2 = np.asarray(r['VT'], float)
    assert VT2.min() >= -1e-12 and VT2.max() <= 1.0 + 1e-12, (VT2.min(), VT2.max())
    assert LG.exact_legal(inj.audit_faces(None, VT2, F, np.asarray(r['FT'], dtype=object), r['groups'][0], include_pairs=False))
    # 面积按 scale^2 缩放
    a0 = 0.5 * 0.96 * 0.48
    a1 = 0.5 * abs((VT2[int(r['FT'][0][1])][0] - VT2[int(r['FT'][0][0])][0]) * (VT2[int(r['FT'][0][2])][1] - VT2[int(r['FT'][0][0])][1])
                   - (VT2[int(r['FT'][0][1])][1] - VT2[int(r['FT'][0][0])][1]) * (VT2[int(r['FT'][0][2])][0] - VT2[int(r['FT'][0][0])][0]))
    assert abs(a1 / a0 - pl['scale'] ** 2) < 1e-9, (a0, a1, pl['scale'])
    print('OK pack_charts_global_fails_cleanly_when_too_large_and_shrinks_if_allowed', pl['scale'], pl['angle_deg'])


def _two_different_density_squares():
    # 两块 3D 面积相同的正方形 chart（边长 1），UV 边长分别为 0.1 与 0.2（密度差 4 倍）
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                  [2, 0, 0], [3, 0, 0], [3, 1, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    VT = np.array([[0.05, 0.05], [0.15, 0.05], [0.15, 0.15], [0.05, 0.15],
                   [0.60, 0.60], [0.80, 0.60], [0.80, 0.80], [0.60, 0.80]], float)
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    return V, VT, F, FT


def test_calibrate_chart_density_equalizes_and_preserves_area_by_default():
    V, VT, F, FT = _two_different_density_squares()
    r = GP.calibrate_chart_density(V, VT, F, FT)
    assert len(r['groups']) == 2 and r['degenerate_charts'] == [], r
    assert abs(r['uvarea_after'] - r['uvarea_before']) < 1e-12, (r['uvarea_after'], r['uvarea_before'])
    assert abs(r['target_density'] - 40.0) < 1e-9, r['target_density']
    assert abs(r['scales'][0] / r['scales'][1] - 2.0) < 1e-9, r['scales']
    for ci in range(2):
        assert abs(r['densities_before'][ci] - r['densities_after'][ci]) > 1e-9
        assert abs(r['densities_after'][ci] - r['target_density']) < 1e-9, (ci, r['densities_after'][ci])
    VT2 = np.asarray(r['VT'], float); FT2 = np.asarray(r['FT'], dtype=object)
    assert LG.exact_legal(inj.audit_faces(V, VT2, F, FT2, list(range(len(F))), include_pairs=False))
    print('OK calibrate_chart_density_equalizes_and_preserves_area_by_default', r['scales'])


def test_calibrate_chart_density_target_area_and_pack_integration():
    V, VT, F, FT = _two_different_density_squares()
    r = GP.calibrate_chart_density(V, VT, F, FT, target_uvarea=0.32)
    assert abs(r['uvarea_after'] - 0.32) < 1e-12, r['uvarea_after']
    assert abs(r['target_density'] - 6.25) < 1e-9, r['target_density']
    assert abs(r['scales'][0] - 4.0) < 1e-9 and abs(r['scales'][1] - 2.0) < 1e-9, r['scales']
    # 标定后直接零缩放排料：总 UV 面积 0.32，256 分辨率下可放下且零收缩
    p = GP.pack_charts_global(r['VT'], F, r['FT'], groups=r['groups'], resolution=256,
                              padding=1, margin=1, allow_shrink=False,
                              targets=[(0.25, 0.5), (0.75, 0.5)])
    assert p['stats']['shrink_count'] == 0 and p['stats']['scale_all'] == 1.0, p['stats']
    VTp = np.asarray(p['VT'], float); FTp = np.asarray(p['FT'], dtype=object)
    assert LG.exact_legal(inj.audit_faces(V, VTp, F, FTp, list(range(len(F))), include_pairs=False))
    assert VTp.min() >= -1e-12 and VTp.max() <= 1.0 + 1e-12
    print('OK calibrate_chart_density_target_area_and_pack_integration', r['scales'], p['stats']['occupancy_dilated'])


def test_calibrate_chart_density_validates_partition_and_target():
    V, VT, F, FT = _two_different_density_squares()
    for kw in (dict(groups=[[0, 1, 2]]), dict(target_uvarea=0.0), dict(target_uvarea=-1.0)):
        try:
            GP.calibrate_chart_density(V, VT, F, FT, **kw)
            assert False, ('expected ValueError', kw)
        except ValueError:
            pass
    print('OK calibrate_chart_density_validates_partition_and_target')


def test_valid_offsets_cv2_matches_scipy_and_bruteforce():
    rng = np.random.default_rng(7)
    free = rng.random((64, 64)) < 0.82
    mask = rng.random((4, 6)) < 0.45
    mask[0, 0] = True; mask[-1, -1] = True
    ref = GP._valid_offsets(free, mask, backend='scipy')
    H, W = mask.shape
    brute = np.zeros_like(ref)
    for y in range(ref.shape[0]):
        for x in range(ref.shape[1]):
            brute[y, x] = bool(np.all(free[y:y + H, x:x + W] | (~mask)))
    assert np.array_equal(ref, brute), (int(ref.sum()), int(brute.sum()))
    try:
        import cv2  # noqa: F401
    except Exception:
        print('SKIP cv2 backend (opencv not installed)')
        return
    cv = GP._valid_offsets(free, mask, backend='cv2')
    assert np.array_equal(cv, ref), (int(cv.sum()), int(ref.sum()))
    assert int(ref.sum()) > 0 and int(ref.sum()) < ref.size
    print('OK valid_offsets_cv2_matches_scipy_and_bruteforce', int(ref.sum()))


def test_pack_charts_global_match_backends_identical():
    V, VT, F, FT = _two_squares()
    try:
        import cv2  # noqa: F401
    except Exception:
        print('SKIP cv2 backend (opencv not installed)')
        return
    kw = dict(resolution=128, padding=1, margin=1)
    a = GP.pack_charts_global(VT, F, FT, match_backend='scipy', **kw)
    b = GP.pack_charts_global(VT, F, FT, match_backend='cv2', **kw)
    assert np.allclose(a['VT'], b['VT']) and a['placements'] == b['placements'], (a['placements'], b['placements'])
    sa = dict(a['stats']); sb = dict(b['stats']); sa.pop('elapsed_s'); sb.pop('elapsed_s')
    assert sa == sb, (sa, sb)
    print('OK pack_charts_global_match_backends_identical', sa['occupancy_dilated'])


def test_calibrate_chart_density_weights_priority_budget_and_validation():
    V, VT, F, FT = _two_different_density_squares()
    # 初始两块 chart 面积密度已是 4:1；weights=[4,1] 应保持原尺度不变并保持总 UV 面积
    r0 = GP.calibrate_chart_density(V, VT, F, FT, density_weights=[4.0, 1.0])
    assert abs(r0['uvarea_after'] - r0['uvarea_before']) < 1e-12
    assert abs(r0['scales'][0] - 1.0) < 1e-9 and abs(r0['scales'][1] - 1.0) < 1e-9, r0['scales']
    assert abs(r0['target_density'] - 25.0) < 1e-9, r0['target_density']
    assert np.allclose(r0['target_densities'], [100.0, 25.0])
    assert np.allclose(r0['densities_after'], [100.0, 25.0])
    # 指定总 UV 面积 0.32：加权预算 Σ(a3_i/w_i)/target_uvarea = 1.25/0.32 = 3.90625
    r = GP.calibrate_chart_density(V, VT, F, FT, target_uvarea=0.32, density_weights=[4.0, 1.0])
    assert abs(r['uvarea_after'] - 0.32) < 1e-12, r['uvarea_after']
    assert abs(r['target_density'] - 3.90625) < 1e-9, r['target_density']
    assert np.allclose(r['target_densities'], [15.625, 3.90625])
    assert np.allclose(r['densities_after'], r['target_densities'])
    assert abs(r['scales'][0] - r['scales'][1]) < 1e-9
    assert abs(r['scales'][0] - 2.5298221281347035) < 1e-9, r['scales']
    VT2 = np.asarray(r['VT'], float); FT2 = np.asarray(r['FT'], dtype=object)
    assert LG.exact_legal(inj.audit_faces(V, VT2, F, FT2, list(range(len(F))), include_pairs=False))
    # 默认 None 与全 1 权重逐项等价
    d = GP.calibrate_chart_density(V, VT, F, FT, target_uvarea=0.32)
    u = GP.calibrate_chart_density(V, VT, F, FT, target_uvarea=0.32, density_weights=[1.0, 1.0])
    assert d['density_weights'] == u['density_weights'] == [1.0, 1.0]
    assert np.allclose(d['VT'], u['VT']) and np.allclose(d['scales'], u['scales'])
    for bad in ([1.0], [0.0, 1.0], [-1.0, 1.0], [float('nan'), 1.0], [float('inf'), 1.0]):
        try:
            GP.calibrate_chart_density(V, VT, F, FT, density_weights=bad)
            assert False, ('expected ValueError', bad)
        except ValueError:
            pass
    print('OK calibrate_chart_density_weights_priority_budget_and_validation', r['scales'], r['target_densities'])


def test_search_pack_target_uvarea_candidates_binary_and_errors():
    V, VT, F, FT = _two_different_density_squares()
    pk = dict(resolution=256, padding=1, margin=1, rotate_flags=[False, False],
              targets=[(0.25, 0.5), (0.75, 0.5)])
    r = GP.search_pack_target_uvarea(V, VT, F, FT, candidates=[0.30, 0.08, 2.0], pack_kwargs=pk)
    assert abs(r['target_uvarea'] - 0.30) < 1e-12, r['target_uvarea']
    assert [a['ok'] for a in r['attempts']] == [True, True, False], r['attempts']
    assert r['attempts'][-1]['reason'] == 'pack_failed', r['attempts'][-1]
    assert r['audit'] is not None and r['audit']['audit_legal'] is True, r['audit']
    assert all(pl['angle_deg'] == 0 for pl in r['packed']['placements']), r['packed']['placements']
    VT2 = np.asarray(r['packed']['VT'], float); FT2 = np.asarray(r['packed']['FT'], dtype=object)
    assert LG.exact_legal(inj.audit_faces(V, VT2, F, FT2, list(range(len(F))), include_pairs=False))
    # 二分模式：high=2.0 失败，low=0.08 成功，返回区间内最大成功项且全图合法
    rb = GP.search_pack_target_uvarea(V, VT, F, FT, low=0.08, high=2.0, steps=3, pack_kwargs=pk)
    assert 0.08 - 1e-12 <= rb['target_uvarea'] < 2.0, rb['target_uvarea']
    assert rb['audit']['audit_legal'] is True, rb['audit']
    assert len(rb['attempts']) >= 3 and rb['attempts'][0]['target_uvarea'] == 2.0, rb['attempts']
    # high 本身可排时直接返回 high
    rh = GP.search_pack_target_uvarea(V, VT, F, FT, low=0.08, high=0.10, steps=3, pack_kwargs=pk)
    assert abs(rh['target_uvarea'] - 0.10) < 1e-12 and len(rh['attempts']) == 1, rh
    for kw in (dict(), dict(low=0.0, high=1.0), dict(low=1.0, high=0.5),
               dict(candidates=[]), dict(candidates=[0.0])):
        try:
            GP.search_pack_target_uvarea(V, VT, F, FT, **kw)
            assert False, ('expected ValueError', kw)
        except ValueError:
            pass
    print('OK search_pack_target_uvarea_candidates_binary_and_errors', r['target_uvarea'], rb['target_uvarea'])



def test_normalize_search_pack_params_defaults_overrides_and_unknown():
    base = GP.normalize_search_pack_params()
    assert base["steps"] == 4 and base["audit"] is True and base["auto_range"] is False
    cfg = GP.normalize_search_pack_params({"low": 0.1, "high": 0.5, "steps": 2},
                                          low=0.08, audit=False)
    assert cfg["low"] == 0.08 and cfg["high"] == 0.5 and cfg["steps"] == 2 and cfg["audit"] is False
    assert base["low"] is None and base["audit"] is True
    for bad in ({"not_a_param": 1},):
        try:
            GP.normalize_search_pack_params(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("unknown mapping key must fail")
    try:
        GP.normalize_search_pack_params(not_a_param=1)
    except TypeError:
        pass
    else:
        raise AssertionError("unknown keyword must fail")
    V, VT, F, FT = _two_different_density_squares()
    pk = dict(resolution=256, padding=1, margin=1, rotate_flags=[False, False],
              targets=[(0.25, 0.5), (0.75, 0.5)])
    r = GP.search_pack_target_uvarea(V, VT, F, FT, params={"candidates": [0.08], "pack_kwargs": pk})
    assert abs(r["target_uvarea"] - 0.08) < 1e-12 and r["attempts"][0]["ok"] is True, r
    print("OK normalize_search_pack_params_defaults_overrides_and_unknown")


def test_estimate_pack_target_range_and_auto_search():
    V, VT, F, FT = _two_different_density_squares()
    est = GP.estimate_pack_target_range(V, VT, F, FT, resolution=256, padding=1, margin=1)
    assert 0 < est['low'] < est['high'] < 1, est
    assert est['details']['charts'] == 2 and est['details']['bbox_density'] > 0, est
    assert est['target_fill'] > 0.5 and est['low_fill'] < est['target_fill'], est
    # 自动估计 → 逐步下探 → 二分精修；输出必须经过全图精确审计
    pk = dict(resolution=256, padding=1, margin=1, rotate_flags=[False, False],
              targets=[(0.25, 0.5), (0.75, 0.5)])
    r = GP.search_pack_target_uvarea(V, VT, F, FT, auto_range=True, steps=2, pack_kwargs=pk)
    assert r['auto_range'] is not None and r['auto_range']['low'] < r['auto_range']['high'], r
    assert 0 < r['target_uvarea'] < 1 and r['audit']['audit_legal'] is True, r
    assert any(a['ok'] for a in r['attempts']), r['attempts']
    VT2 = np.asarray(r['packed']['VT'], float); FT2 = np.asarray(r['packed']['FT'], dtype=object)
    assert LG.exact_legal(inj.audit_faces(V, VT2, F, FT2, list(range(len(F))), include_pairs=False))
    # 极端单三角即使低目标也放不下时必须明确失败，不能静默产出非法图集
    Vt = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    Ft = np.array([[0, 1, 2]], dtype=object)
    VTt = np.array([[0.02, 0.02], [0.98, 0.02], [0.02, 0.50]], float)
    FTt = np.array([[0, 1, 2]], dtype=object)
    try:
        GP.search_pack_target_uvarea(Vt, VTt, Ft, FTt, auto_range=True, steps=1,
                                     pack_kwargs=dict(resolution=16, padding=1, margin=1,
                                                      rotate_flags=[False]))
        assert False, 'expected RuntimeError'
    except RuntimeError as e:
        assert 'attempts' in str(e) and 'target_uvarea' in str(e), str(e)
    print('OK estimate_pack_target_range_and_auto_search', est['low'], est['high'], r['target_uvarea'])


def test_normalize_estimate_pack_params_defaults_overrides_and_unknown():
    base = GP.normalize_estimate_pack_params()
    assert base["resolution"] == 1024 and base["padding"] == 1 and base["margin"] == 1
    assert base["target_fill"] == 0.88 and base["low_fill"] == 0.30
    assert base["min_target"] == 0.02 and base["max_target"] == 0.92
    cfg = GP.normalize_estimate_pack_params({"resolution": 256, "padding": 2}, margin=3)
    assert cfg["resolution"] == 256 and cfg["padding"] == 2 and cfg["margin"] == 3
    assert base["resolution"] == 1024 and base["padding"] == 1
    V, VT, F, FT = _two_different_density_squares()
    a = GP.estimate_pack_target_range(V, VT, F, FT, resolution=256, padding=1, margin=1)
    b = GP.estimate_pack_target_range(V, VT, F, FT,
                                      params={"resolution": 256, "padding": 1, "margin": 1})
    assert a == b, (a, b)
    try:
        GP.normalize_estimate_pack_params({"not_a_param": 1})
    except ValueError:
        pass
    else:
        raise AssertionError("unknown mapping key must fail")
    try:
        GP.normalize_estimate_pack_params(not_a_param=1)
    except TypeError:
        pass
    else:
        raise AssertionError("unknown keyword must fail")
    print("OK normalize_estimate_pack_params_defaults_overrides_and_unknown")


def test_density_weights_from_regions_and_select_faces_in_bbox():
    V, VT, F, FT = _two_different_density_squares()
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    # 面区域优先 + 顶点区域：不同 chart 命中不同权重
    r = GP.density_weights_from_regions(
        F, groups=groups,
        regions=[dict(name='face', faces=[0, 1], weight=4.0),
                 dict(name='hand', vertices=[4, 5], weight=2.0)])
    assert np.allclose(r['weights'], [4.0, 2.0]), r
    assert r['region_hits']['face'] == 2 and r['region_hits']['hand'] == 2, r
    assert r['charts'] == 2 and r['aggregate'] == 'max', r
    # 布尔面 mask 与显式 face_weights 字典；同一面多区域取 max，不叠加
    r2 = GP.density_weights_from_regions(
        F, groups=groups, default_weight=1.0,
        regions=[dict(name='print', faces=[False, True, True, True], weight=3.0),
                 dict(name='detail', face_weights={2: 5.0}, weight=1.0)])
    assert np.allclose(r2['face_weights'], [1.0, 3.0, 5.0, 3.0]), r2['face_weights']
    assert np.allclose(r2['weights'], [3.0, 5.0]), r2['weights']
    # mean 聚合：chart 内面权重均值
    r3 = GP.density_weights_from_regions(
        F, groups=groups, default_weight=1.0, aggregate='mean',
        regions=[dict(name='p', faces=[0], weight=3.0)])
    assert np.allclose(r3['weights'], [2.0, 1.0]), r3['weights']
    # 与 convert_density 标定衔接：权重传给 calibrate 后目标密度比值保持
    cal = GP.calibrate_chart_density(V, VT, F, FT, groups=groups,
                                     target_uvarea=0.32, density_weights=r['weights'])
    assert abs(cal['target_densities'][0] / cal['target_densities'][1] - 2.0) < 1e-9, cal['target_densities']
    assert abs(cal['uvarea_after'] - 0.32) < 1e-12
    # 3D 包围盒区域选择（脸/手/印花等区域掩膜可由通用 bbox 或调用方自定义面集合得到）
    sel = GP.select_faces_in_bbox(V, F, [0.0, 0.0, 0.0], [1.0, 1.0, 0.0])
    sel2 = GP.select_faces_in_bbox(V, F, [2.0, 0.0, 0.0], [3.0, 1.0, 0.0])
    assert sel == [0, 1] and sel2 == [2, 3], (sel, sel2)
    assert GP.select_faces_in_bbox(V, F, None, [0.5, 0.5, 0.0]) == []
    for kw in (dict(regions=[dict(name='x', faces=[0], weight=0.0)]),
               dict(regions=[dict(name='x', faces=[True])]),
               dict(regions=[dict(name='x', faces=[999], weight=2.0)]),
               dict(regions=[dict(name='x', vertices=[99], weight=2.0)]),
               dict(regions=[dict(name='x', face_weights=[1.0], weight=2.0)]),
               dict(regions=[dict(name='x', faces=[0])]),
               dict(default_weight=0.0),
               dict(aggregate='bad')):
        try:
            GP.density_weights_from_regions(F, groups=groups, **kw)
            assert False, ('expected ValueError', kw)
        except ValueError:
            pass
    print('OK density_weights_from_regions_and_select_faces_in_bbox', r['weights'], r2['weights'], r3['weights'])

def _chart_with_tolerance_pinned_sliver():
    """单 chart：正常三角 area2=0.2 + 一个 area2=1.2e-12 的细条三角（刚好在 1e-12 阈之上）。"""
    VT = np.array([[0.0, 0.0], [0.5, 0.0], [0.5, 0.4], [0.5 + 6e-12, 0.4], [0.5, 0.6]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    return V, VT, F, FT


def test_calibrate_guard_keeps_chart_legal_under_uniform_shrink():
    V, VT, F, FT = _chart_with_tolerance_pinned_sliver()
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    assert len(groups) == 1, groups
    tol = 1e-12
    raw = GP.calibrate_chart_density(V, VT, F, FT, groups=groups, target_uvarea=0.009)
    assert raw['scales'][0] < 0.4, raw['scales']          # 单 chart：s = sqrt(tgt/tot) = 0.3
    assert not LG.exact_legal(inj.audit_faces(V, raw['VT'], F, raw['FT'], groups[0], include_pairs=False)), 'baseline 应该复现退化'
    g = GP.calibrate_chart_density(V, VT, F, FT, groups=groups, target_uvarea=0.009,
                                   guard_legal=True, area_tol=tol, guard_safety=1.05)
    assert g['scales'][0] > raw['scales'][0], (g['scales'], raw['scales'])
    assert g['clamped_charts'] == [0] and g['clamp_reasons'][0] == 'tolerance_floor', g['clamp_reasons']
    r = inj.audit_faces(V, g['VT'], F, g['FT'], groups[0], include_pairs=False)
    assert LG.exact_legal(r), r
    # 守卫只抬不压：s 不应超过“按目标密度算出的 s”以外的值
    assert g['scales'][0] <= 1.0
    # 关闭守卫时行为与基线完全一致
    off = GP.calibrate_chart_density(V, VT, F, FT, groups=groups, target_uvarea=0.009, guard_legal=False)
    assert np.allclose(off['VT'], raw['VT']) and off['scales'] == raw['scales']
    print('OK calibrate_guard_keeps_chart_legal_under_uniform_shrink', g['scales'], raw['scales'])


def test_calibrate_guard_caps_canvas_oversize_chart():
    # 单 chart bbox 0.6 宽，目标要求放大 ~2 倍 -> 守卫应钳到 0.95/0.6
    VT = np.array([[0.0, 0.0], [0.6, 0.0], [0.6, 0.1], [0.0, 0.1]], float)
    V = np.c_[VT * 0.5, np.zeros(4)]
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    raw = GP.calibrate_chart_density(V, VT, F, FT, groups=groups, target_uvarea=0.5)
    assert raw['scales'][0] > 1.5, raw['scales']
    bounded = GP.calibrate_chart_density(V, VT, F, FT, groups=groups, target_uvarea=0.5,
                                        guard_canvas=True, canvas_limit=0.95)
    assert abs(bounded['scales'][0] - 0.95 / 0.6) < 1e-9, bounded['scales']
    assert bounded['clamp_reasons'][0] == 'canvas_cap'
    pts = np.asarray(bounded['VT'], float)
    assert np.ptp(pts[:, 0]) <= 0.95 + 1e-9
    print('OK calibrate_guard_caps_canvas_oversize_chart', bounded['scales'], raw['scales'])


def test_render_chart_mask_keeps_subpixel_sliver_footprint():
    # 亚像素细条：真实几何在 P 像素空间里长约 1px、宽远小于 1px，描边后掩膜必须覆盖两端
    pts = np.array([[0.0, 0.0], [1.0 / 1024, 0.0], [1.0 / 1024, 0.0002]], float)
    mask, W, H, bmin = GP._render_chart_mask(pts, [[0, 1, 2]], 1024)
    assert mask.sum() >= 2, mask.sum()
    ys, xs = np.nonzero(mask)
    assert wall_ok(W, xs) and wall_ok(H, ys), (W, H, xs, ys)
    print('OK render_chart_mask_keeps_subpixel_sliver_footprint', int(mask.sum()), W, H)


def wall_ok(size, idx):
    return int(idx.max()) <= size - 1 and int(idx.min()) >= 0



def test_normalize_pack_and_calibrate_params_call_modes_equivalence():
    V, VT, F, FT = _two_different_density_squares()
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    # calibrate: 默认值、params / 关键字 / 旧位置参数三种调用完全等价
    cbase = GP.normalize_calibrate_chart_density_params()
    assert cbase["groups"] is None and cbase["target_uvarea"] is None
    assert cbase["guard_legal"] is False and cbase["area_tol"] == 1e-12 and cbase["guard_safety"] == 1.05
    ckw = dict(groups=groups, target_uvarea=0.32, density_weights=[4.0, 1.0], guard_legal=True,
               guard_canvas=True, area_tol=1e-12, canvas_limit=0.95, guard_safety=1.05)
    ck = GP.calibrate_chart_density(V, VT, F, FT, **ckw)
    cp = GP.calibrate_chart_density(V, VT, F, FT, params=ckw)
    cl = GP.calibrate_chart_density(V, VT, F, FT, *ckw.values())
    assert np.array_equal(ck["VT"], cp["VT"]) and np.array_equal(ck["VT"], cl["VT"])
    assert ck["FT"] == cp["FT"] == cl["FT"] and ck["scales"] == cp["scales"] == cl["scales"]
    assert ck["clamped_charts"] == cp["clamped_charts"] == cl["clamped_charts"]
    # pack: 11 个可选参数三种调用完全等价
    pbase = GP.normalize_pack_charts_global_params()
    assert pbase["resolution"] == 1024 and pbase["shrink_trials"] == 24
    assert pbase["max_candidates"] == 20000 and pbase["match_backend"] == "auto"
    pkw = dict(groups=groups, resolution=128, padding=1, margin=1,
               targets=[(0.25, 0.25), (0.75, 0.75)], rotate_flags=[False, False],
               allow_shrink=False, shrink_trials=3, max_candidates=500,
               verbose=False, match_backend='scipy')
    pk = GP.pack_charts_global(VT, F, FT, **pkw)
    pp = GP.pack_charts_global(VT, F, FT, params=pkw)
    pl = GP.pack_charts_global(VT, F, FT, *pkw.values())
    assert np.array_equal(pk["VT"], pp["VT"]) and np.array_equal(pk["VT"], pl["VT"])
    assert pk["FT"] == pp["FT"] == pl["FT"] and pk["placements"] == pp["placements"] == pl["placements"]
    for r in (pk,):
        assert all(p["angle_deg"] == 0 for p in r["placements"])
    # 未知键、重复给值、位置参数超额都必须显式失败
    for fn in (GP.normalize_calibrate_chart_density_params, GP.normalize_pack_charts_global_params):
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
    for fn in (lambda: GP.calibrate_chart_density(V, VT, F, FT, groups, groups=groups),
               lambda: GP.calibrate_chart_density(V, VT, F, FT, groups, params={"groups": groups}),
               lambda: GP.pack_charts_global(VT, F, FT, groups, groups=groups),
               lambda: GP.pack_charts_global(VT, F, FT, groups, params={"groups": groups})):
        try:
            fn()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    try:
        GP.calibrate_chart_density(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7, 8, 9)
        assert False, "too many positional config args must fail"
    except TypeError:
        pass
    try:
        GP.pack_charts_global(VT, F, FT, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
        assert False, "too many positional config args must fail"
    except TypeError:
        pass
    print("OK normalize_pack_and_calibrate_params_call_modes_equivalence")

if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
