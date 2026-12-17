# -*- coding: utf-8 -*-
import os,sys,numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from uv import uv_chart_merge as CM, uv_injectivity as IJ

def test_similarity_rotation_scale_translation():
    src=np.array([[0,0],[1,0],[0,1]],float)
    th=np.radians(90); R=np.array([[np.cos(th),-np.sin(th)],[np.sin(th),np.cos(th)]])
    dst=2.5*(src@R.T)+np.array([3,-1])
    sim=CM.similarity_from_pairs(src,dst)
    assert abs(sim['scale']-2.5)<1e-9
    assert abs(sim['angle_deg']-90)<1e-6
    assert sim['residual_rms']<1e-9
    assert np.allclose(sim['R']@np.array([1,0]), [0,1])
    assert np.linalg.det(sim['R'])>0.999

def test_harmonic_deform_matches_linear_boundary():
    # 2x2 quad grid -> 9 vt nodes；边界按 shear x'=x+0.2*y 固定，中心应线性插值得到 (0.6,0.5)
    VT=[]; idx={}
    for y in range(3):
        for x in range(3):
            idx[(x,y)]=len(VT); VT.append([x/2.0,y/2.0])
    VT=np.array(VT,float)
    F=[]; FT=[]
    for y in range(2):
        for x in range(2):
            q=[idx[(x,y)],idx[(x+1,y)],idx[(x+1,y+1)],idx[(x,y+1)]]
            F.append([0,0,0,0]); FT.append(q)
    F=np.array(F,dtype=object); FT=np.array(FT,dtype=object)
    fixed={}
    for (x,y),i in idx.items():
        if x in (0,2) or y in (0,2):
            u,v=VT[i]; fixed[i]=[u+0.2*v,v]
    out=CM.harmonic_deform(VT,F,FT,list(range(4)),fixed)
    assert np.allclose(out[idx[(1,1)]],[0.6,0.5],atol=1e-9), out[idx[(1,1)]]

def test_stitch_two_adjacent_quads_single_legal_chart():
    # 两个共面单位方格共享 3D 边 x=1；UV 中是分离的两块，B 略微错位/缩放
    V=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[2,0,0],[2,1,0]],float)
    F=np.array([[0,1,2,3],[1,4,5,2]],dtype=object)
    VT=np.array([[0.1,0.1],[0.4,0.1],[0.4,0.4],[0.1,0.4],
                 [0.7,0.12],[1.0,0.12],[1.0,0.42],[0.7,0.42]],float)
    FT=np.array([[0,1,2,3],[4,5,6,7]],dtype=object)
    g0=IJ.chart_groups_from_corners(F,FT,[0,1]); assert len(g0)==2
    cand=CM.stitch_pair(V,VT,F,FT,[0],[1])
    assert cand is not None
    g1=IJ.chart_groups_from_corners(F,cand['FT'],[0,1])
    assert len(g1)==1, g1
    r=IJ.audit_faces(V,cand['VT'],F,cand['FT'],[0,1])
    assert r['canonical_flipped_faces']==0
    assert r['degenerate_triangles']==0
    assert r['overlap_pairs']==0, r
    # 共享边 UV 应完全重合
    assert np.allclose(cand['VT'][cand['FT'][0][1]], cand['VT'][cand['FT'][1][0]])
    assert np.allclose(cand['VT'][cand['FT'][0][2]], cand['VT'][cand['FT'][1][3]])

if __name__=='__main__':
    ts=[v for k,v in sorted(globals().items()) if k.startswith('test_')]
    for t in ts: t(); print('OK',t.__name__)
    print('ALL PASS',len(ts))
