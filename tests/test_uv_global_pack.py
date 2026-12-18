# -*- coding: utf-8 -*-
"""uv_global_pack 单测：零缩放全局刚体重排（平移/90°旋转、碰撞掩膜、目标引导、失败/缩放回退）。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from uv import uv_global_pack as GP
from uv import uv_injectivity as inj
from uv import uv_legalize as LG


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


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()