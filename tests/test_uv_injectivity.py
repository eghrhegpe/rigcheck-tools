# -*- coding: utf-8 -*-
"""uv_injectivity 精确合法性原语单测：局部翻面/整岛镜像/退化/相邻接触/非相邻重叠/亚像素重叠/FT缝节点/合法候选回退。"""
import os,sys
import numpy as np
HERE=os.path.dirname(os.path.abspath(__file__)); REPO=os.path.dirname(HERE); sys.path.insert(0,REPO)
from tools.uv import uv_injectivity as inj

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


def t_audit_zero_tol_rel_is_scale_invariant():
    """zero_tol_rel 给定时退化判定随 chart 面积同比缩放，缩放不改变合法性结论。"""
    VT = np.array([[0.0, 0.0], [0.5, 0.0], [0.5, 0.4], [0.5 + 6e-12, 0.4], [0.5, 0.6]], float)
    V = np.c_[VT, np.zeros(len(VT))]
    F = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    FT = np.array([[0, 1, 2], [2, 3, 4]], dtype=object)
    faces = [0, 1]
    abs_small = inj.audit_faces(V, VT * 0.3, F, FT, faces, zero_tol=1e-12, include_pairs=False)
    assert abs_small['degenerate_triangles'] == 1, abs_small['degenerate_triangles']
    rel = 1e-12 / 0.1
    big = inj.audit_faces(V, VT, F, FT, faces, zero_tol=1e-12, zero_tol_rel=rel, include_pairs=False)
    small = inj.audit_faces(V, VT * 0.3, F, FT, faces, zero_tol=1e-12, zero_tol_rel=rel, include_pairs=False)
    assert big['degenerate_triangles'] == 0 and small['degenerate_triangles'] == 0, (big['degenerate_triangles'], small['degenerate_triangles'])
    assert abs(big['zero_tol_eff'] - 1e-12) < 2e-13 and abs(small['zero_tol_eff'] - 9e-14) < 2e-14, (big['zero_tol_eff'], small['zero_tol_eff'])
    assert inj.audit_faces(V, VT, F, FT, faces, include_pairs=False)['degenerate_triangles'] == 0
    print('OK audit_zero_tol_rel_is_scale_invariant', big['zero_tol_eff'], small['zero_tol_eff'])


def t_micro_triangle_shallow_overlap_not_culled_by_sat_eps():
    # 微米级三角：SAT 投影按单位法向西栅压，否则 L·d ~ 1e-13 会被 eps=1e-12 判分离
    s = 1e-6
    A = np.array([[0.0, 0.0], [s, 0.0], [0.0, s]], float)
    B = A + np.array([1e-7, 0.0])
    ok, ar = inj.tri_positive_overlap(A, B, eps=1e-12, area_tol=1e-18)
    assert ok and 3.5e-13 < ar < 4.5e-13, (ok, ar)
    print('OK micro_triangle_shallow_overlap_not_culled_by_sat_eps', ar)


def t_find_overlaps_matches_bruteforce_tri_positive_overlap():
    # find_overlaps 预计算 SAT 的快速路径必须与逐个 tri_positive_overlap 全对扫描同集合同面积
    rng = np.random.default_rng(7)
    tris = []
    for k in range(24):
        c = rng.random(2) * 0.9
        r = rng.uniform(0.02, 0.25, size=(3, 2))
        pts = c + r * rng.uniform(-1, 1, size=(3, 2))
        tris.append(dict(face=k, pts=pts))
    # 再塞一个微米级浅重叠对（0.1×tol 量级）与一个负绕序三角
    s = 1e-6
    A = np.array([[0.0, 0.0], [s, 0.0], [0.0, s]], float)
    B = A + np.array([1e-7, 0.0])
    tris.append(dict(face=24, pts=A)); tris.append(dict(face=25, pts=B))
    tris.append(dict(face=26, pts=np.array([[0.5, 0.5], [0.6, 0.5], [0.5, 0.7]], float)[::-1]))
    area_tol = 1e-18
    pairs, ssum, byface = inj.find_overlaps(tris, area_tol=area_tol, eps=1e-12, max_pairs=100000)
    fast = {(min(a, b), max(a, b)): ar for a, b, ar in pairs}
    brute = {}
    for i in range(len(tris)):
        for j in range(i + 1, len(tris)):
            ok, ar = inj.tri_positive_overlap(tris[i]['pts'], tris[j]['pts'], area_tol=area_tol, eps=1e-12)
            if ok:
                brute[(i, j)] = ar
    assert set(fast) == set(brute), (sorted(set(fast) ^ set(brute)))
    for k in brute:
        assert abs(fast[k] - brute[k]) <= 1e-18 + 1e-9 * brute[k], (k, fast[k], brute[k])
    assert abs(ssum - sum(brute.values())) <= 1e-15
    assert sum(byface.values()) == 2 * len(brute)
    print('OK find_overlaps_matches_bruteforce_tri_positive_overlap', len(fast))


def t_find_overlaps_grid_widephase_matches_bruteforce():
    # 触发二维均匀网格宽相（m>=64 且无跨 >64 格大三角），与逐对 tri_positive_overlap 同集合同面积；
    # 再塞一个跨全图的大三角强制回退 sweep-line，同样对拍。
    rng = np.random.default_rng(11)
    tris = []
    for k in range(160):
        c = rng.random(2) * 0.98
        r = rng.uniform(0.005, 0.03, size=(3, 2))
        pts = c + r * rng.uniform(-1, 1, size=(3, 2))
        tris.append(dict(face=k, pts=pts))

    def check(ts, tag):
        pairs, ssum, byface = inj.find_overlaps(ts, area_tol=1e-16, eps=1e-12, max_pairs=100000)
        fast = {(min(a, b), max(a, b)): ar for a, b, ar in pairs}
        brute = {}
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                ok, ar = inj.tri_positive_overlap(ts[i]['pts'], ts[j]['pts'], area_tol=1e-16, eps=1e-12)
                if ok:
                    brute[(i, j)] = ar
        assert set(fast) == set(brute), (tag, sorted(set(fast) ^ set(brute))[:10], len(fast), len(brute))
        for k in brute:
            assert abs(fast[k] - brute[k]) <= 1e-14 + 1e-6 * brute[k], (tag, k, fast[k], brute[k])
        assert abs(ssum - sum(brute.values())) <= 1e-14 + 1e-6 * abs(sum(brute.values()))
        assert sum(byface.values()) == 2 * len(brute)
        print('OK find_overlaps_grid_widephase_matches_bruteforce', tag, len(fast))

    check(tris, 'grid')
    huge = np.array([[-5.0, -5.0], [5.0, -5.0], [0.0, 5.0]], float)
    tris.append(dict(face=160, pts=huge))
    check(tris, 'fallback-sweep')
    # 高密度团簇：前 500 个三角平均格内候选 >64，触发探针回退 sweep，同样对拍
    dense = []
    for k in range(200):
        c = rng.random(2) * 0.01
        pts = c + rng.uniform(-0.002, 0.002, size=(3, 2))
        dense.append(dict(face=k, pts=pts))
    check(dense, 'dense-fallback')

def t_clip_area_pre_matches_clip_area():
    # clip_prep/clip_area_pre 与 clip_area 必须逐值相同（供 find_overlaps 复用同一 t2 预计算）
    from tools.uv.uv_overlap import clip_area, clip_prep, clip_area_pre
    rng = np.random.default_rng(23)
    def flat(t):
        return tuple(float(x) for x in t.reshape(-1))
    for _ in range(300):
        a = rng.uniform(-1, 1, size=(3, 2))
        b = rng.uniform(-1, 1, size=(3, 2))
        if rng.random() < 0.3:
            b = a + rng.uniform(-0.2, 0.2, size=(3, 2))
        fa, fb = flat(a), flat(b)
        assert clip_area(fa, fb) == clip_area_pre(fa, clip_prep(fb)), (fa, fb)
    # 退化边（side==0）与非有限小面积也走同一路径
    for a, b in [((0., 0., 1., 0., 0., 1.), (0., 0., 1., 0., 0., 1.)),
                 ((0., 0., 1., 0., 0., 1.), (0., 0., 2., 0., 0., 2.)),
                 ((0., 0., 1., 0., 0., 1.), (0.5, 0., 1.5, 0., 0.5, 1.))]:
        assert clip_area(a, b) == clip_area_pre(a, clip_prep(b))
    print('OK clip_area_pre_matches_clip_area')

def t_overlap_budget_caps_each_ordered_prefix():
    def tri(face, x, size):
        return dict(face=face + 100, pts=np.array([[x, 0], [x + size, 0], [x, size]]))

    # A dense low-tolerance group fills its budget before the first strict hit.
    tris = [tri(i, 0, .1) for i in range(3)]
    tris += [tri(3 + i, 1 + i // 2, .4) for i in range(4)]
    for padding in (0, 64):  # both sweep and uniform-grid broad phases
        records = tris + [tri(7 + i, 4 + i, .4) for i in range(padding)]
        legacy = inj.find_overlaps(records, max_pairs=1)
        assert len(legacy[0]) > 1  # Repair callers retain the historical row-wise sampling.
        for cap in (1, 2, 5):
            dual = inj.find_overlaps(records, max_pairs=cap, second_tol=.05, hard_cap=True)
            assert len(dual) == 6
            for j, tol in enumerate((1e-12, .05)):
                full = inj.find_overlaps(records, area_tol=tol)
                assert len(full) == 3 and len(full[0]) == (5 if j == 0 else 2)
                prefix = full[0][:cap]
                counts = {}
                area_sum = 0.0
                for a, b, area in prefix:
                    area_sum += area
                    for face in (records[a]['face'], records[b]['face']):
                        counts[face] = counts.get(face, 0) + 1
                expected = (prefix, area_sum, counts)
                assert inj.find_overlaps(records, area_tol=tol, max_pairs=cap, hard_cap=True) == expected
                assert dual[3*j:3*j+3] == expected


def t_overlap_budget_rejects_empty_limit():
    for cap in (0, -1):
        try:
            inj.find_overlaps([], max_pairs=cap, hard_cap=True)
        except ValueError as exc:
            assert 'max_pairs' in str(exc)
        else:
            raise AssertionError('nonpositive overlap budget must not look like a clean scan')


def t_audit_faces_params_mapping():
    V,VT,F,FT=_mesh([[(0,0),(1,0),(0,1)]])
    a=inj.audit_faces(V,VT,F,FT,[0],params={"area_tol":1e-12,"include_pairs":False})
    b=inj.audit_faces(V,VT,F,FT,[0],area_tol=1e-12,include_pairs=False)
    assert a==b
    try:
        inj.audit_faces(V,VT,F,FT,[0],params={"not_a_param":1})
    except ValueError as exc:
        assert "not_a_param" in str(exc), exc
    else:
        raise AssertionError("unknown audit_faces params key must fail")
    print('OK audit_faces_params_mapping')


CASES=[t_overlap_budget_caps_each_ordered_prefix,t_audit_faces_params_mapping,t_overlap_budget_rejects_empty_limit,t_local_flip_and_degenerate,t_missing_uv_corners_raise_clear_error,t_whole_island_mirror,t_triangle_overlap_contact_and_overlap,t_audit_spatial_overlap_and_adjacent_contact,t_ft_seams_and_chart_groups,t_winding_anomaly_vs_true_fold,t_legal_candidate_fallback,t_audit_zero_tol_rel_is_scale_invariant,t_micro_triangle_shallow_overlap_not_culled_by_sat_eps,t_find_overlaps_matches_bruteforce_tri_positive_overlap,t_find_overlaps_grid_widephase_matches_bruteforce,t_clip_area_pre_matches_clip_area]
if __name__=='__main__':
    for c in CASES: c()
    print('ALL PASS',len(CASES))
