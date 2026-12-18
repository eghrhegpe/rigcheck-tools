# -*- coding: utf-8 -*-
"""uv_injectivity 精确合法性原语单测：局部翻面/整岛镜像/退化/相邻接触/非相邻重叠/亚像素重叠/FT缝节点/合法候选回退。"""
import os,sys
import numpy as np
HERE=os.path.dirname(os.path.abspath(__file__)); REPO=os.path.dirname(HERE); sys.path.insert(0,REPO)
from uv import uv_injectivity as inj

def _mesh(faces_uv):
    """faces_uv: list of list[(u,v)] → build minimal V/VT/F/FT (3D V arbitrary xy=uv,z=0)."""
    V=[];VT=[];F=[];FT=[]
    for f in faces_uv:
        fi=[];ti=[]
        for (u,v) in f:
            V.append([u,v,0.0]); fi.append(len(V)-1)
            VT.append([u,v]); ti.append(len(VT)-1)
        F.append(fi); FT.append(ti)
    return np.array(V,float),np.array(VT,float),np.array(F,int),np.array(FT,int)

def t_local_flip_and_degenerate():
    # tri1 positive, tri2 mirrored negative, quad mixed sign
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)],[(2,0),(2,1),(3,0)]])
    r=inj.audit_faces(V,VT,F,FT,[0,1],area_tol=1e-12)
    assert r['flipped_faces']==1 and r['flipped_triangles']==1 and r['degenerate_triangles']==0, r
    assert 1 in r['flipped_face_ids']
    # degenerate collinear
    V,VT,F,FT=_mesh([[(0,0),(0.5,0),(1,0)]])
    r=inj.audit_faces(V,VT,F,FT,[0]); assert r['degenerate_triangles']==1 and r['flipped_faces']==0, r
    # quad with two fan tris mixed sign: first +, second -
    V,VT,F,FT=_mesh([[(0,0),(1,0),(1,1),(0.5,0.2)]])
    r=inj.audit_faces(V,VT,F,FT,[0]); assert r['flipped_faces']==1 and r['mixed_sign_faces']==1, r
    print('OK local_flip_and_degenerate')

def t_whole_island_mirror():
    # all faces mirrored → whole island negative signed total, still local flips; flag whole_mirror
    V,VT,F,FT=_mesh([[(0,0),(0,1),(1,0)],[(2,0),(2,1),(3,0)]])
    r=inj.audit_faces(V,VT,F,FT,[0,1])
    assert r['flipped_faces']==2 and r['whole_island_mirrored'] is True and r['total_signed_area']<0, r
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)],[(2,0),(3,0),(2,1)]])
    r=inj.audit_faces(V,VT,F,FT,[0,1]); assert r['whole_island_mirrored'] is False and r['flipped_faces']==0, r
    print('OK whole_island_mirror')

def t_triangle_overlap_contact_and_overlap():
    T=lambda pts: tuple(c for p in pts for c in p)
    t1=T([(0,0),(1,0),(0,1)])
    # shared edge opposite side → area 0, not positive overlap
    t2=T([(0,0),(1,0),(1,-1)])
    ok,ar=inj.tri_positive_overlap(t1,t2,area_tol=1e-12); assert not ok and ar<1e-12, (ok,ar)
    # shared vertex only
    t3=T([(1,0),(2,0),(1,1)])
    ok,ar=inj.tri_positive_overlap(t1,t3,area_tol=1e-12); assert not ok, (ok,ar)
    # non-adjacent positive overlap: shift small triangle inside
    t4=T([(0.1,0.1),(0.4,0.1),(0.1,0.4)])
    ok,ar=inj.tri_positive_overlap(t1,t4,area_tol=1e-12); assert ok and abs(ar-0.5*0.3*0.3)<1e-9, (ok,ar)
    # subpixel tiny overlap (area ~1e-10)
    eps=1e-5
    t5=T([(1-eps,-eps),(1+eps,-eps),(1-eps,eps)])
    ok,ar=inj.tri_positive_overlap(t1,t5,area_tol=1e-14); assert ok and ar>0 and ar<1e-8, (ok,ar)
    print('OK triangle_overlap_contact_and_overlap')

def t_audit_spatial_overlap_and_adjacent_contact():
    # two adjacent triangles sharing edge: legal contact no overlap
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)],[(1,0),(0,0),(0,-1)]])  # opposite side of shared edge, both positive winding
    r=inj.audit_faces(V,VT,F,FT,[0,1],area_tol=1e-12)
    assert r['overlap_pairs']==0 and r['overlap_faces']==0, r
    # three triangles: non-adjacent overlap between face0 and face2 (duplicated inside)
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)],[(2,0),(3,0),(2,1)],[(0.1,0.1),(0.4,0.1),(0.1,0.4)]])
    r=inj.audit_faces(V,VT,F,FT,[0,1,2],area_tol=1e-12)
    assert r['overlap_pairs']==1 and set(r['overlap_face_ids'])=={0,2}, r
    # adjacent fold-over: two triangles on same side of shared edge overlap positively
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)],[(0,0),(1,0),(0.5,0.8)]])
    r=inj.audit_faces(V,VT,F,FT,[0,1],area_tol=1e-12)
    assert r['overlap_pairs']==1, r
    print('OK audit_spatial_overlap_and_adjacent_contact')

def t_ft_seams_and_chart_groups():
    # 两个面共享 3D 边但使用不同 FT(vt) 节点、坐标重合：同 3D 顶点不同 UV 角点应分为两个 chart 组；几何接触合法
    V=np.array([[0,0,0],[1,0,0],[0,1,0],[1,-1,0]],float)
    VT=np.array([[0,0],[1,0],[0,1],[0,0],[1,0],[1,-1]],float)
    F=np.array([[0,1,2],[1,0,3]],int)
    FT=np.array([[0,1,2],[4,3,5]],int)
    r=inj.audit_faces(V,VT,F,FT,[0,1],area_tol=1e-12)
    assert r['overlap_pairs']==0 and r['flipped_faces']==0, r
    groups=inj.chart_groups_from_corners(F,FT,list(range(2)))
    assert len(groups)==2, groups
    # 若共享相同 vt 角点（同一 UV chart），归为 1 组
    VT2=np.array([[0,0],[1,0],[0,1],[1,-1]],float)
    FT2=np.array([[0,1,2],[1,0,3]],int)
    r2=inj.audit_faces(V,VT2,F,FT2,[0,1],area_tol=1e-12)
    assert r2['overlap_pairs']==0 and r2['flipped_faces']==0, r2
    groups2=inj.chart_groups_from_corners(F,FT2,list(range(2)))
    assert len(groups2)==1, groups2
    print('OK ft_seams_and_chart_groups',len(groups),len(groups2))

def t_winding_anomaly_vs_true_fold():
    # 3D 面绕序不一致：face1 与 face0 共享边同向；UV 几何连续（face1 原始有向面积为负），但按规范绕序无翻面
    V=np.array([[0,0,0],[1,0,0],[0,1,0],[1,-1,0]],float)
    F=np.array([[0,1,2],[0,1,3]],int)  # shared edge 0->1 same direction in both faces
    VT=np.array([[0,0],[1,0],[0,1],[1,-1]],float)
    FT=np.array([[0,1,2],[0,1,3]],int)
    r=inj.audit_faces(V,VT,F,FT,[0,1],area_tol=1e-12)
    assert r['flipped_faces']==1, r  # raw legacy count flags face1
    assert r['winding_bad_edges']==1 and r['winding_reversed_faces']==1, r
    assert r['canonical_flipped_faces']==0 and r['canonical_whole_island_mirrored'] is False, r
    # 真正局部折返：3D 绕序一致（共享边反向），但 UV 放到同侧产生正面积重叠且 raw/canonical 均翻面
    F2=np.array([[0,1,2],[1,0,3]],int)
    VT2=np.array([[0,0],[1,0],[0,1],[0.5,0.8]],float)  # face1 (1,0)->(0,0)->(0.5,0.8) orientation negative
    FT2=np.array([[0,1,2],[1,0,3]],int)
    r2=inj.audit_faces(V,VT2,F2,FT2,[0,1],area_tol=1e-12)
    assert r2['winding_bad_edges']==0 and r2['flipped_faces']==1 and r2['canonical_flipped_faces']==1, r2
    assert r2['overlap_pairs']==1, r2
    print('OK winding_anomaly_vs_true_fold')

def t_legal_candidate_fallback():
    cands=[dict(name='bad',legal=False,area=0.0,dist=1.0),dict(name='good_hi',legal=True,area=0.2,dist=3.0),dict(name='good_lo',legal=True,area=0.1,dist=2.0)]
    c=inj.pick_legal_candidate(cands,prefer='least_distortion'); assert c['name']=='good_lo', c
    c=inj.pick_legal_candidate([cands[0]],prefer='least_distortion'); assert c is None
    print('OK legal_candidate_fallback')

def t_missing_uv_corners_raise_clear_error():
    F=np.array([[0,1,2]],dtype=object)
    FT=np.array([[-1,-1,-1]],dtype=object)  # zero-UV OBJ load_obj 占位
    assert inj.missing_uv_corners(FT)==3
    for fn in [lambda: inj.chart_groups_from_corners(F,FT,[0]), lambda: inj.audit_faces(None,None,F,FT,[0])]:
        try:
            fn(); assert False, 'expected ValueError'
        except ValueError as e:
            assert 'UV' in str(e) and '-1' in str(e), str(e)
    print('OK missing_uv_corners_raise_clear_error')

def t_find_overlaps_grid_matches_bruteforce():
    # 大样本路径（空间网格）必须与全量两两精确检验得到完全相同的重叠对集合与面积和
    rng = np.random.default_rng(20261218)
    n = 300
    centers = rng.random((n, 2)).astype(float)
    radii = rng.uniform(0.01, 0.04, size=(n, 4, 1))
    angles = np.array([0.0, 1.57, 3.14, 4.71])[None, :, None] + rng.uniform(-0.3, 0.3, size=(n, 4, 1))
    pts = centers[:, None, :] + radii * np.concatenate([np.cos(angles), np.sin(angles)], axis=2)
    tris = []
    for i in range(n):
        # 用前三个点组成三角形
        tris.append(dict(face=i, gi=0, pts=pts[i, :3, :].copy()))
    pairs, area_sum, byface = inj.find_overlaps(tris, area_tol=1e-12, eps=1e-12, max_pairs=200000)
    new_set = set()
    new_area = 0.0
    for a, b, ar in pairs:
        new_set.add((a, b) if a < b else (b, a)); new_area += ar
    ref_set = set(); ref_area = 0.0; ref_by = {}
    for i in range(n):
        for j in range(i + 1, n):
            bi = inj._aabb(tris[i]['pts']); bj = inj._aabb(tris[j]['pts'])
            if bj[1] < bi[0] - 1e-12 or bi[1] < bj[0] - 1e-12 or bj[3] < bi[2] - 1e-12 or bi[3] < bj[2] - 1e-12:
                continue
            ok, ar = inj.tri_positive_overlap(tris[i]['pts'], tris[j]['pts'], area_tol=1e-12, eps=1e-12)
            if ok:
                ref_set.add((i, j)); ref_area += ar
                ref_by[i] = ref_by.get(i, 0) + 1; ref_by[j] = ref_by.get(j, 0) + 1
    assert new_set == ref_set, (len(new_set), len(ref_set), list(new_set ^ ref_set)[:5])
    assert abs(new_area - ref_area) < 1e-9, (new_area, ref_area)
    assert sum(byface.values()) == 2 * len(ref_set), (byface, len(ref_set))
    assert len(ref_set) > 10, len(ref_set)
    print('OK find_overlaps_grid_matches_bruteforce', len(ref_set), round(ref_area, 6))


CASES=[t_local_flip_and_degenerate,t_missing_uv_corners_raise_clear_error,t_whole_island_mirror,t_triangle_overlap_contact_and_overlap,t_audit_spatial_overlap_and_adjacent_contact,t_ft_seams_and_chart_groups,t_winding_anomaly_vs_true_fold,t_legal_candidate_fallback,t_find_overlaps_grid_matches_bruteforce]
if __name__=='__main__':
    for c in CASES: c()
    print('ALL PASS',len(CASES))
