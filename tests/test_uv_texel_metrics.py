# -*- coding: utf-8 -*-
import os,sys,numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.uv import uv_texel_metrics as TM

def test_jacobian_anisotropic_roundtrip():
    # 3D 1m x 1m 方形，UV 比例 0.5:0.25（各向异性 2:1）；res=2000, unit_to_mm=1000 → J singular = 1.0, 0.5 px/mm
    V=np.array([[0,0,0],[1,0,0],[0,1,0]],float)
    VT=np.array([[0,0],[0.5,0],[0,0.25]],float)
    F=np.array([[0,1,2]],dtype=object); FT=np.array([[0,1,2]],dtype=object)
    st=TM.chart_texel_stats(V,VT,F,FT,[0],res=2000,unit_to_mm=1000)
    assert abs(st['rho_min_px_per_mm']['50']-0.5)<1e-9, st
    assert abs(st['rho_area_px_per_mm']['50']-np.sqrt(0.5*0.25)*2.0)<1e-9, st

def test_degenerate_triangle_counted():
    V=np.array([[0,0,0],[1,0,0],[0,1,0]],float)
    VT=np.array([[0,0],[0.5,0],[0.5,0]],float)
    F=np.array([[0,1,2]],dtype=object); FT=np.array([[0,1,2]],dtype=object)
    st=TM.chart_texel_stats(V,VT,F,FT,[0],res=2048)
    assert st['degenerate_triangles']==1
    assert st['rho_min_px_per_mm']['50'] is None

def test_min_altitude_is_face_proxy_not_chart_width():
    V=np.array([[0,0,0],[1,0,0],[0,1,0]],float)
    VT=np.array([[0,0],[0.5,0],[0,0.25]],float)
    F=np.array([[0,1,2]],dtype=object); FT=np.array([[0,1,2]],dtype=object)
    st=TM.chart_texel_stats(V,VT,F,FT,[0],res=1000,unit_to_mm=1000)
    # UV 三角形直角边 0.5/0.25，斜边~0.559；2*A/L 最小对应斜边 → 2*0.0625/0.559 = 0.2236
    exp=1000*2*0.0625/3.0/np.hypot(0.5,0.25)
    assert abs(st['min_altitude_px']['50']-exp)<1e-6, (st,exp)

def test_effective_interior_pixels_erodes_boundary():
    VT=np.array([[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]],float)
    F=np.array([[0,1,2,3]],dtype=object); FT=np.array([[0,1,2,3]],dtype=object)
    a=TM.effective_interior_pixels(VT,F,FT,[0],res=100,pad_px=0)
    b=TM.effective_interior_pixels(VT,F,FT,[0],res=100,pad_px=1)
    c=TM.effective_interior_pixels(VT,F,FT,[0],res=100,pad_px=2)
    assert a['interior_px']==a['filled_px']>6000
    assert b['interior_px']<a['interior_px'] and c['interior_px']<b['interior_px']
    assert 0.8 < b['interior_px']/a['interior_px'] < 1.0


def test_missing_uv_corners_rejected():
    V=np.array([[0,0,0],[1,0,0],[0,1,0]],float)
    VT=np.empty((0,2),float)
    F=np.array([[0,1,2]],dtype=object); FT=np.array([[-1,-1,-1]],dtype=object)
    for fn in [lambda: TM.chart_texel_stats(V,VT,F,FT,[0]), lambda: TM.effective_interior_pixels(VT,F,FT,[0])]:
        try:
            fn(); assert False, 'expected ValueError'
        except ValueError as e:
            assert 'UV' in str(e), str(e)


def test_mip_bleed_adjacent_charts_cross_boundary_and_far_charts_clean():
    # chart A 在 [0,0.25]^2，chart B 紧邻 [0.25,0.5]x[0,0.25]（共享一条边），chart C 远离
    VT = np.array([[0.0, 0.0], [0.25, 0.0], [0.25, 0.25], [0.0, 0.25],
                   [0.5, 0.0], [0.5, 0.25], [0.9, 0.9], [0.95, 0.9], [0.95, 0.95], [0.9, 0.95]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2], [6, 7, 8], [6, 8, 9]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2], [6, 7, 8], [6, 8, 9]], dtype=object)
    groups = [[0, 1], [2, 3], [4, 5]]
    r = TM.mip_bleed_stats(VT, F, FT, groups=groups, res=64, radii=(1, 2))
    assert r['charts'] == 3 and 0.0 < r['coverage'] < 1.0, r
    assert r['mip_bleed']['1']['bleed_pixel_pairs'] > 0, r
    # A/B 共享边界，C 远离，r=1 只可能出现 A-B 一对 chart 串色
    assert r['mip_bleed']['1']['bleed_unique_chart_pairs'] == 1, r
    assert 0.0 < r['mip_bleed']['1']['bleed_rate'] < 1.0, r
    # r=2 跨距离更远，A-B 仍有串色；不会连到 C
    assert r['mip_bleed']['2']['bleed_unique_chart_pairs'] == 1, r
    print('OK mip_bleed_adjacent_charts_cross_boundary_and_far_charts_clean', r)


def test_mip_bleed_far_charts_zero_and_default_groups():
    VT = np.array([[0.05, 0.05], [0.15, 0.05], [0.15, 0.15], [0.05, 0.15],
                   [0.75, 0.75], [0.85, 0.75], [0.85, 0.85], [0.75, 0.85]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    r = TM.mip_bleed_stats(VT, F, FT, groups=None, res=64, radii=(1, 4))
    assert r['charts'] == 2, r
    for k in ('1', '4'):
        assert r['mip_bleed'][k]['bleed_pixel_pairs'] == 0, r
        assert r['mip_bleed'][k]['bleed_rate'] == 0.0, r
    print('OK mip_bleed_far_charts_zero_and_default_groups', r)


def test_atlas_texel_stats_ignores_uv_degenerate_triangles():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    VT = np.array([[0.1, 0.1], [0.2, 0.1], [0.3, 0.1]], float)  # 三点共线：UV 面积 0
    F = np.array([[0, 1, 2]], dtype=object); FT = F.copy()
    st = TM.chart_texel_stats(V, VT, F, FT, [0], res=1024)
    at = TM.atlas_texel_stats(V, VT, F, FT, [[0]], res=1024)
    assert st['rho_min_px_per_mm']['50'] is None, st
    assert at['rho_min_px_per_mm']['50'] is None, at
    assert at['fraction_rho_min_below_1'] is None, at


def test_mip_bleed_unique_chart_pairs_are_per_radius_not_cumulative():
    # 两块竖条相隔约 2px：r=2 时 A-B 串色 1 对；r=7 偏移已越过 B（0 对）。
    # 旧实现把各半径的 chart 对累计在同一个 set 里，r=7 会错报 1 对。
    def box(x0, x1, y0=2, y1=20):
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float) / 64.0
    VT, F, FT, groups = [], [], [], []
    for gi, (x0, x1) in enumerate([(5, 7), (9, 11)]):
        base = len(VT)
        VT.extend(box(x0, x1).tolist())
        tri = [[base, base + 1, base + 2], [base, base + 2, base + 3]]
        F.extend(tri); FT.extend(tri); groups.append([2 * gi, 2 * gi + 1])
    r = TM.mip_bleed_stats(np.array(VT), np.array(F, dtype=object),
                           np.array(FT, dtype=object), groups=groups,
                           res=64, radii=(2, 7))
    assert r['mip_bleed']['2']['bleed_pixel_pairs'] > 0, r
    assert r['mip_bleed']['2']['bleed_unique_chart_pairs'] == 1, r
    assert r['mip_bleed']['7']['bleed_pixel_pairs'] == 0, r
    assert r['mip_bleed']['7']['bleed_unique_chart_pairs'] == 0, r


def test_effective_interior_pixels_empty_faces_keeps_schema():
    VT = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = F.copy()
    r = TM.effective_interior_pixels(VT, F, FT, [], res=64, pad_px=2)
    for k in ('interior_px', 'filled_px', 'interior_uv_area', 'filled_uv_area',
              'interior_ratio', 'erosion_px', 'bbox_px'):
        assert k in r, (k, r)
    assert r['interior_ratio'] == 0.0 and r['erosion_px'] == 2, r


if __name__=='__main__':
    tests=[v for k,v in sorted(globals().items()) if k.startswith('test_')]
    for t in tests:
        t(); print('OK',t.__name__)
    print('ALL PASS',len(tests))


def test_options_reject_unknown_keywords():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    VT = np.array([[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = F.copy()
    calls = [
        lambda: TM.chart_texel_stats(V, VT, F, FT, [0], bogus=1),
        lambda: TM.effective_interior_pixels(VT, F, FT, [0], bogus=1),
        lambda: TM.atlas_texel_stats(V, VT, F, FT, [[0]], bogus=1),
        lambda: TM.mip_bleed_stats(VT, F, FT, [[0]], res=32, bogus=1),
    ]
    for fn in calls:
        try:
            fn()
            assert False, 'unknown keyword must fail'
        except TypeError as e:
            assert 'bogus' in str(e), str(e)
