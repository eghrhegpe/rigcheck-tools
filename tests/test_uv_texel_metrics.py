# -*- coding: utf-8 -*-
import os,sys,numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from uv import uv_texel_metrics as TM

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

if __name__=='__main__':
    tests=[v for k,v in sorted(globals().items()) if k.startswith('test_')]
    for t in tests:
        t(); print('OK',t.__name__)
    print('ALL PASS',len(tests))
