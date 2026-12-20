import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_injectivity as inj
from tools.uv import uv_legalize as LG
from tools.uv import uv_merge_engine as ME


def _two_squares():
    # 两个共享 3D 边 (1,2) 的平面四边形（各 2 三角），UV 分别放在左下和右上
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2]], dtype=object)
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.4], [0.0, 0.4],
                   [0.6, 0.6], [1.0, 0.6], [1.0, 1.0], [0.6, 1.0]], float)
    # A: v0,v1,v2,v3 -> VT 0..3；B: v1,v4,v5,v2 -> VT 4..7
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    return V, VT, F, FT


def test_uv_bboxes_read_each_polygon_corner_once_without_changing_extrema():
    class CountedUV(list):
        reads = 0

        def __getitem__(self, i):
            self.reads += 1
            return super().__getitem__(i)

    uv = CountedUV([(-0.0, -3), (0.0, float("nan")), (2, 1), (4, 2), (5, 0),
                    (-9, 9)])
    faces = [[0, 1], [0, 1, 2, 3, 4]]
    corners = [[5, 5], [0, 1, 2, 3, 4, 5]]
    box = ME._faces_uv_bbox(uv, faces, corners, [0, 1])
    assert box == (-0.0, -3.0, 5.0, 2.0) and np.signbit(box[0]), box
    assert uv.reads == 5, uv.reads
    assert ME._faces_uv_bbox(uv, faces, corners, [0]) is None
    assert ME._bbox_of_tris([]) == (0.0, 0.0, 0.0, 0.0)
    pts = [uv[1], uv[3], uv[0]]
    box = ME._bbox_of_tris([{"pts": pts}])
    assert not np.signbit(box[0]) and np.isnan(box[1]) and np.isnan(box[3])
    assert not ME._bbox_overlap((0, 0, 1, 1), (1, 0, 2, 1))
    assert ME._bbox_overlap((0, 0, 1, 1), (0.9, 0, 2, 1))
    print("OK polygon bbox extrema, one visit per corner, and boundary contact")


def test_same_parent_pairs_counts_shared_edges_and_filters_parent():
    V, VT, F, FT = _two_squares()
    groups = [[0, 1], [2, 3]]
    pairs = ME.same_parent_pairs(F, FT, groups, parents=None)
    assert len(pairs) == 1 and pairs[0]['pair'] == (0, 1) and pairs[0]['shared_edges'] == 1, pairs
    assert ME.same_parent_pairs(F, FT, groups, parents=[0, 1]) == []
    print('OK same_parent_pairs_counts_shared_edges_and_filters_parent')


def test_merge_atlas_charts_merges_two_adjacent_charts_exact_legal():
    V, VT, F, FT = _two_squares()
    groups = [[0, 1], [2, 3]]
    VT2, FT2, groups2, log = ME.merge_atlas_charts(V, VT, F, FT, groups=groups, parents=[0, 0])
    assert log['merges'] == 1 and log['before_charts'] == 2 and log['after_charts'] == 1, log
    assert len(groups2) == 1 and sorted(groups2[0]) == [0, 1, 2, 3]
    ar = inj.audit_faces(V, VT2, F, FT2, groups2[0], include_pairs=False)
    assert LG.exact_legal(ar), ar
    assert len(log['accepted']) == 1 and abs(log['accepted'][0]['scale'] - 1.0) < 1e-6
    print('OK merge_atlas_charts_merges_two_adjacent_charts_exact_legal', log['accepted'][0])


def test_merge_atlas_charts_respects_parent_filter():
    V, VT, F, FT = _two_squares()
    VT2, FT2, groups2, log = ME.merge_atlas_charts(V, VT, F, FT, groups=[[0, 1], [2, 3]], parents=[0, 1])
    assert log['merges'] == 0 and len(groups2) == 2 and np.allclose(VT2, VT)
    print('OK merge_atlas_charts_respects_parent_filter')


def test_merge_atlas_charts_rejects_scale_candidate_and_falls_back_to_rigid():
    V, VT, F, FT = _two_squares()
    # 把 B 的 UV 缩小一半：相似候选尺度=2 超过 max_scale_dev=0.10；回退到纯刚体候选（scale=1）
    VT2 = VT.copy(); VT2[4:] = VT2[4:] * 0.5 + 0.05
    VT_r, FT_r, groups_r, log_r = ME.merge_atlas_charts(V, VT2, F, FT, groups=[[0, 1], [2, 3]], parents=[0, 0])
    assert log_r['by_reject'].get('scale_gate', 0) >= 1, log_r
    assert log_r['merges'] == 1 and abs(log_r['accepted'][0]['scale'] - 1.0) < 1e-9, log_r
    assert LG.exact_legal(inj.audit_faces(V, VT_r, F, FT_r, groups_r[0], include_pairs=False))
    # 放宽尺度门后，首个相似候选（scale=2）被接受
    _, _, groups_a, log_a = ME.merge_atlas_charts(V, VT2, F, FT, groups=[[0, 1], [2, 3]], parents=[0, 0],
                                                  thresholds=dict(max_scale_dev=10.0, uvarea_tol=10.0))
    assert log_a['merges'] == 1 and abs(log_a['accepted'][0]['scale'] - 2.0) < 1e-6, log_a
    print('OK merge_atlas_charts_rejects_scale_candidate_and_falls_back_to_rigid')


def test_merge_atlas_charts_quality_gate_rejects_bad_distortion():
    V, VT, F, FT = _two_squares()
    VT2 = VT.copy(); VT2[4:] = VT2[4:] * 0.5 + 0.05
    _, _, groups_q, log_q = ME.merge_atlas_charts(V, VT2, F, FT, groups=[[0, 1], [2, 3]], parents=[0, 0],
                                                  thresholds=dict(p95_ratio=1.0, p95_add=0.0,
                                                                  p99_ratio=1.0, p99_add=0.0))
    assert log_q['merges'] == 0 and len(groups_q) == 2, log_q
    assert log_q['by_reject'].get('quality_dist', 0) >= 1, log_q
    print('OK merge_atlas_charts_quality_gate_rejects_bad_distortion')


def test_merge_atlas_charts_cross_overlap_gate_can_be_disabled():
    V, VT, F, FT = _two_squares()
    # 第三个独立 chart（3D 不相邻），UV 正压在 B 被刚体贴合后的落点 [0.4,0.8]x[0,0.4] 内
    V = np.vstack([V, [[5, 0, 0], [6, 0, 0], [5, 1, 0]]])
    F = np.vstack([F, np.array([[6, 7, 8]], dtype=object)])
    VT = np.vstack([VT, [[0.45, 0.05], [0.75, 0.05], [0.45, 0.35]]])
    FT = np.vstack([FT, np.array([[8, 9, 10]], dtype=object)])
    groups = [[0, 1], [2, 3], [4]]
    _, _, groups_gated, log_gated = ME.merge_atlas_charts(V, VT, F, FT, groups=groups, parents=[0, 0, 2],
                                                         check_cross_overlap=True)
    assert log_gated['merges'] == 0 and len(groups_gated) == 3, log_gated
    _, _, groups_free, log_free = ME.merge_atlas_charts(V, VT, F, FT, groups=groups, parents=[0, 0, 2],
                                                       check_cross_overlap=False)
    assert log_free['merges'] == 1 and len(groups_free) == 2, log_free
    print('OK merge_atlas_charts_cross_overlap_gate_can_be_disabled')



def test_evaluate_pair_cached_group_bboxes_matches_uncached():
    # 第三 chart 压在 B 贴合落点内：缓存 bbox 路径与现场计算路径给出一致的跨岛拒绝
    V, VT, F, FT = _two_squares()
    V = np.vstack([V, [[5, 0, 0], [6, 0, 0], [5, 1, 0]]])
    F = np.vstack([F, np.array([[6, 7, 8]], dtype=object)])
    VT = np.vstack([VT, [[0.45, 0.05], [0.75, 0.05], [0.45, 0.35]]])
    FT = np.vstack([FT, np.array([[8, 9, 10]], dtype=object)])
    groups = [[0, 1], [2, 3], [4]]
    boxes = [ME._faces_uv_bbox(VT, F, FT, gr) for gr in groups]
    tris = [inj.triangle_faces(VT, F, FT, gr) for gr in groups]
    gtris = [(tr, ME._tris_boxes(tr)) for tr in tris]
    r_raw = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], groups=groups,
                             pair_indices=(0, 1), check_cross_overlap=True)
    r_box = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], groups=groups,
                             pair_indices=(0, 1), check_cross_overlap=True, groups_bboxes=boxes)
    r_tri = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], groups=groups,
                             pair_indices=(0, 1), check_cross_overlap=True, groups_bboxes=boxes,
                             groups_tris=gtris)
    assert not r_raw['ok'] and not r_box['ok'] and not r_tri['ok'], (r_raw, r_box, r_tri)
    assert r_raw['reasons'] == r_box['reasons'] == r_tri['reasons'], (r_raw, r_box, r_tri)
    assert r_tri['reasons'].get('cross_overlap', 0) >= 1, r_tri
    print('OK evaluate_pair_cached_group_bboxes_matches_uncached', r_tri['reasons'])

def test_chart_parents_from_lineage_and_lineage_end_to_end_merge():
    # 一个折叠 chart（2 面）+ 一个独立合法 chart；repair lineage 后同父子片可被引擎合并回一片
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [3, 0, 0], [4, 0, 0], [3, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]], dtype=object)
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.4], [0.0, 0.4],
                   [0.6, 0.6], [1.0, 0.6], [0.6, 1.0]], float)
    # 折叠：第二面 UV 与第一面镜像重叠
    FT = np.array([[0, 1, 2], [0, 3, 2], [4, 5, 6]], dtype=object)
    VTn, FTn, st, face_parent = LG.repair_illegal_charts(V, VT, F, FT, return_lineage=True)
    groups = inj.chart_groups_from_corners(F, FTn, list(range(len(F))))
    parents = ME.chart_parents_from_lineage(groups, face_parent)
    assert set(parents) <= {0, 1} and face_parent[0] == face_parent[1], (face_parent, groups, parents)
    VTm, FTm, gm, log = ME.merge_atlas_charts(V, VTn, F, FTn, groups=groups, parents=parents,
                                              check_cross_overlap=False)
    assert log['before_charts'] == len(groups) and log['after_charts'] == len(gm)
    assert log['merges'] >= 0
    for gr in gm:
        assert LG.exact_legal(inj.audit_faces(V, VTm, F, FTm, gr, include_pairs=False))
    print('OK chart_parents_from_lineage_and_lineage_end_to_end_merge', len(groups), '->', len(gm))


def test_pipeline_merge_same_parent_charts_optional_stage():
    # 折叠 chart 经修复拆成 2 片后，可选 merge 阶段把同父子片合并；pipeline 仍保持全项合法
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [3, 0, 0], [4, 0, 0], [3, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]], dtype=object)
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.4], [0.0, 0.4],
                   [0.6, 0.6], [1.0, 0.6], [0.6, 1.0]], float)
    FT = np.array([[0, 1, 2], [0, 3, 2], [4, 5, 6]], dtype=object)
    r = LG.legalize_atlas_pipeline(V, VT, F, FT, padding=1, resolution=128, brute_force=False,
                                  merge_same_parent_charts=True, merge_check_cross_overlap=False)
    assert 'merge' in r['log'], r['log'].keys()
    assert r['log']['merge']['before_charts'] >= r['log']['merge']['after_charts']
    R = r['log']['final_audit']
    assert bool(R['audit_legal']) is True, R
    print('OK pipeline_merge_same_parent_charts_optional_stage', r['log']['merge'])




def test_evaluate_pair_structured_failure_and_gate_attempts():
    V, VT, F, FT = _two_squares()
    # 无共享边：face 0 与 face 2 不相邻（chart [0,1] vs 单面 2 也不共享 3D 边）
    r0 = ME.evaluate_pair(V, VT, F, FT, [0], [2], groups=[[0], [2]])
    assert not r0['ok'] and r0['reason'] == 'stitch_failed', r0
    assert r0['stitch_failure']['causes'].get('no_shared_edges', 0) >= 1, r0
    assert r0['attempts'][0]['reason'] == 'no_shared_edges', r0['attempts']
    # 相邻但缩放超门：应返回 gate 级 attempts，含 scale_gate 与 stitch_diags
    VT2 = VT.copy(); VT2[4:] = VT2[4:] * 0.5 + 0.05
    r1 = ME.evaluate_pair(V, VT2, F, FT, [0, 1], [2, 3], groups=[[0, 1], [2, 3]],
                          pair_indices=(0, 1), check_cross_overlap=False)
    # 相似候选（scale=2）被 scale_gate 拒后，刚体候选仍可通过（旧行为保留），但 attempts 必须留下门记录
    assert r1['ok'], r1
    assert any(a.get('reason') == 'scale_gate' for a in r1['attempts']), r1['attempts']
    assert r1['candidate_reasons'].get('scale_gate', 0) >= 1, r1
    assert len(r1['stitch_diags']) >= 2 and r1['stitch_diags'][0]['reason'] == 'ok', r1['stitch_diags']
    # 两个候选都被 gate 拒：reason=all_failed + failure_stage=gate + attempts 列出每次拒绝原因
    r2 = ME.evaluate_pair(V, VT2, F, FT, [0, 1], [2, 3], groups=[[0, 1], [2, 3]],
                          pair_indices=(0, 1), check_cross_overlap=False,
                          thresholds=dict(bounds=(0.0, 0.0, 0.1, 0.1)))
    assert not r2['ok'] and r2['reason'] == 'all_failed' and r2['failure_stage'] == 'gate', r2
    assert r2['candidate_reasons'].get('canvas_bounds', 0) >= 1, r2
    assert all(a.get('stage') == 'gate' and a.get('reason') for a in r2['attempts']), r2['attempts']
    print('OK evaluate_pair_structured_failure_and_gate_attempts', r1['candidate_reasons'], r2['candidate_reasons'])



def test_normalize_merge_params_and_call_modes_equivalence():
    def plain(x):
        if isinstance(x, np.ndarray):
            return ('nd', str(x.dtype), x.shape, x.tolist())
        if isinstance(x, np.generic):
            return x.item()
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items() if k != "elapsed_s"}
        if isinstance(x, list):
            return [plain(v) for v in x]
        if isinstance(x, tuple):
            return tuple(plain(v) for v in x)
        return x

    V, VT, F, FT = _two_squares()
    groups = [[0, 1], [2, 3]]
    # _cross_overlap_pairs
    VTov = VT.copy(); VTov[4:] = VTov[:4] * 0.8 + 0.1
    xb = ME.normalize_cross_overlap_pairs_params()
    assert xb["area_tol"] == 1e-12 and xb["eps"] == 1e-12 and xb["max_report"] == 8
    assert xb["other_bboxes"] is None and xb["other_tris"] is None
    ob = [ME._faces_uv_bbox(VTov, F, FT, [2, 3])]
    tr = inj.triangle_faces(VTov, F, FT, [2, 3])
    gt = [(tr, ME._tris_boxes(tr))]
    xkw = dict(area_tol=1e-6, eps=1e-12, max_report=1, other_bboxes=ob, other_tris=gt)
    xa = ME._cross_overlap_pairs(VTov, F, FT, [0, 1], [[2, 3]], **xkw)
    xp = ME._cross_overlap_pairs(VTov, F, FT, [0, 1], [[2, 3]], params=xkw)
    xl = ME._cross_overlap_pairs(VTov, F, FT, [0, 1], [[2, 3]], *xkw.values())
    assert xa == xp == xl and len(xa) >= 1
    # evaluate_pair
    eb = ME.normalize_evaluate_pair_params()
    assert eb["groups"] is None and eb["pair_indices"] is None and eb["thresholds"] is None
    assert eb["check_cross_overlap"] is True and eb["area_tol"] == 1e-12
    assert eb["groups_bboxes"] is None and eb["groups_tris"] is None
    boxes = [ME._faces_uv_bbox(VT, F, FT, gr) for gr in groups]
    gtris = [(inj.triangle_faces(VT, F, FT, gr), ME._tris_boxes(inj.triangle_faces(VT, F, FT, gr)))
             for gr in groups]
    ekw = dict(groups=groups, pair_indices=(0, 1), thresholds=dict(max_scale_dev=0.2),
               check_cross_overlap=True, area_tol=1e-12, groups_bboxes=boxes, groups_tris=gtris)
    ea = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], **ekw)
    ep = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], params=ekw)
    el = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], *ekw.values())
    assert plain(ea) == plain(ep) == plain(el) and ea["ok"]
    # _merge_loop
    mb = ME.normalize_merge_loop_params()
    assert mb["parents"] is None and mb["thresholds"] is None
    assert mb["check_cross_overlap"] is True and mb["max_merges"] is None
    assert mb["verbose"] is False and mb["t0"] is None
    mkw = dict(parents=[0, 0], thresholds=None, check_cross_overlap=True,
               max_merges=None, verbose=False, t0=0.0)
    ma = ME._merge_loop(V, VT, F, FT, groups, **mkw)
    mp = ME._merge_loop(V, VT, F, FT, groups, params=mkw)
    ml = ME._merge_loop(V, VT, F, FT, groups, *mkw.values())
    assert plain(ma) == plain(mp) == plain(ml) and ma[3]["merges"] == 1
    # merge_atlas_charts
    ab = ME.normalize_merge_atlas_charts_params()
    assert ab["groups"] is None and ab["parents"] is None and ab["thresholds"] is None
    assert ab["check_cross_overlap"] is True and ab["max_merges"] is None and ab["verbose"] is False
    akw = dict(groups=groups, parents=[0, 0], thresholds=None,
               check_cross_overlap=True, max_merges=None, verbose=False)
    aa = ME.merge_atlas_charts(V, VT, F, FT, **akw)
    ap = ME.merge_atlas_charts(V, VT, F, FT, params=akw)
    al = ME.merge_atlas_charts(V, VT, F, FT, *akw.values())
    assert plain(aa) == plain(ap) == plain(al) and aa[3]["merges"] == 1
    for fn in (ME.normalize_cross_overlap_pairs_params, ME.normalize_evaluate_pair_params,
               ME.normalize_merge_loop_params, ME.normalize_merge_atlas_charts_params):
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
    for call in (lambda: ME._cross_overlap_pairs(VT, F, FT, [0], [], 1e-12, area_tol=1e-12),
                 lambda: ME._cross_overlap_pairs(VT, F, FT, [0], [], 1e-12, params={"area_tol": 1e-12}),
                 lambda: ME.evaluate_pair(V, VT, F, FT, [0, 1], [2, 3], groups, groups=groups),
                 lambda: ME.evaluate_pair(V, VT, F, FT, [0, 1], [2, 3], groups, params={"groups": groups}),
                 lambda: ME._merge_loop(V, VT, F, FT, groups, [0, 0], parents=[0, 0]),
                 lambda: ME._merge_loop(V, VT, F, FT, groups, [0, 0], params={"parents": [0, 0]}),
                 lambda: ME.merge_atlas_charts(V, VT, F, FT, groups, groups=groups),
                 lambda: ME.merge_atlas_charts(V, VT, F, FT, groups, params={"groups": groups})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    for call in (lambda: ME._cross_overlap_pairs(VT, F, FT, [0], [], 1, 2, 3, 4, 5, 6),
                 lambda: ME.evaluate_pair(V, VT, F, FT, [0, 1], [2, 3], 1, 2, 3, 4, 5, 6, 7, 8),
                 lambda: ME._merge_loop(V, VT, F, FT, groups, 1, 2, 3, 4, 5, 6, 7),
                 lambda: ME.merge_atlas_charts(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7)):
        try:
            call()
            assert False, "too many positional config args must fail"
        except TypeError:
            pass
    print("OK normalize_merge_params_and_call_modes_equivalence")

if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
