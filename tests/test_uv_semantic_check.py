# -*- coding: utf-8 -*-
"""test_uv_semantic_check.py — 语义质量检测器（uv_semantic_check）最小钉桩。

锁四件事：
  1. 干净合法图集 → PASS，休眠重叠/针状面/越界全 0，rescalable_max_scale 为 None；
  2. 合法但含灰区重叠 → WARN，rescalable_max_scale = sqrt(1/frac)（放大多少倍就翻非法），给出原因；
  3. 越界 / 硬重叠 → FAIL（分别报越界与硬重叠原因）；
  4. needle_stats 的 aspect 分级计数与 UV 面积占比口径。
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_check as SC


def _two_squares():
    V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    UV = [(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45),
          (0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)]
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=object)
    return np.asarray(V, float), np.asarray(UV, float), F, FT


def _needle_mesh():
    """三张独立 chart 的细长三角：aspect ≈ 150 / 1500 / 15000（底边 0.3，高 0.002/0.0002/0.00002）。"""
    VT = []
    F = []
    FT = []
    base_y = [0.1, 0.3, 0.5]
    hs = [0.002, 0.0002, 0.00002]
    for i, (y0, h) in enumerate(zip(base_y, hs)):
        t0 = len(VT)
        VT += [(0.1, y0), (0.4, y0), (0.25, y0 + h)]
        F.append([i, i, i])
        FT.append([t0, t0 + 1, t0 + 2])
    V = np.zeros((3, 3))
    return V, np.asarray(VT, float), np.asarray(F, dtype=object), np.asarray(FT, dtype=object)


def _dormant_pair_mesh(L=1.4e-6):
    A = [(0.0, -1.0), (0.0, 1.0), (-1.0, 0.0)]
    B = [(-L, 0.0), (L, 0.0), (0.0, L)]
    V = np.zeros((6, 3)); VT = np.array(A + B, float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    return V, VT, F, FT


def test_clean_atlas_passes():
    V, VT, F, FT = _two_squares()
    r = SC.semantic_audit(V, VT, F, FT, res=1024)
    assert r['semantic_verdict'] == 'PASS', r['reasons']
    assert r['audit_legal'] is True and r['legal_stable'] is True
    assert r['bad_charts'] == 0 and r['whole_pairs'] == 0 and r['cross_chart_pairs'] == 0
    assert r['dormant_pairs'] == 0 and r['dormant_flagged'] == 0 and r['dormant_truncated'] is False
    assert r['needle_faces_aspect_gt_100'] == 0 and r['needle_faces_aspect_gt_1000'] == 0
    assert r['needle_faces_aspect_gt_10000'] == 0
    assert r['out_of_canvas_faces'] == 0
    assert r['rescalable_max_scale'] is None
    assert r['reasons'] == []


def test_dormant_pair_is_warn_and_reports_flip_scale():
    V, VT, F, FT = _dormant_pair_mesh()
    r = SC.semantic_audit(V, VT, F, FT, res=1024, canvas=False)
    assert r['audit_legal'] is True and r['legal_stable'] is True
    assert r['dormant_pairs'] == 1 and r['dormant_flagged'] == 1
    assert r['semantic_verdict'] == 'WARN', r['reasons']
    assert 1.0 < r['rescalable_max_scale'] < 1.05, r['rescalable_max_scale']
    assert any('休眠' in s for s in r['reasons']), r['reasons']
    assert any('不可再变换' in s for s in r['reasons']), r['reasons']


def test_truncated_dormant_does_not_report_unsafe_rescale():
    V, VT, F, FT = _dormant_pair_mesh()
    r = SC.semantic_audit(V, VT, F, FT, res=1024, canvas=False, max_pairs=1)
    assert r['dormant_truncated'] is True and r['dormant_pairs'] == 1
    assert r['semantic_verdict'] == 'WARN', r['reasons']
    assert r['rescalable_max_scale'] is None
    assert any('枚举截断' in s for s in r['reasons']), r['reasons']
    assert any('无法给出安全倍率' in s for s in r['reasons']), r['reasons']


def test_out_of_canvas_is_fail():
    V, VT, F, FT = _two_squares()
    VT = VT + np.array([0.2, 0.0])
    r = SC.semantic_audit(V, VT, F, FT, res=1024)
    assert r['audit_legal'] is True
    assert r['out_of_canvas_faces'] > 0
    assert r['semantic_verdict'] == 'FAIL', r['reasons']
    assert any('越界' in s for s in r['reasons']), r['reasons']


def test_hard_overlap_is_fail():
    V, VT, F, FT = _two_squares()
    # 第二个方块平移到与第一个完全重合
    VT[4:] = VT[:4]
    r = SC.semantic_audit(V, VT, F, FT, res=1024, roundtrip=False)
    assert r['audit_legal'] is False and r['whole_pairs'] > 0
    assert r['semantic_verdict'] == 'FAIL', r['reasons']
    assert r['legal_stable'] is None
    assert any('硬重叠' in s or '非法' in s for s in r['reasons']), r['reasons']


def test_needle_stats_levels_and_area_share():
    V, VT, F, FT = _needle_mesh()
    n = SC.needle_stats(VT, F, FT, res=1024)
    assert n['faces'] == 3 and n['collapsed_faces'] == 0
    assert n['needle_faces_aspect_gt_100'] == 3, n
    assert n['needle_faces_aspect_gt_1000'] == 2, n
    assert n['needle_faces_aspect_gt_10000'] == 1, n
    assert 14000 < n['needle_max_aspect'] < 16000, n['needle_max_aspect']
    assert abs(n['needle_max_edge_px'] - 0.3 * 1024) < 0.5, n['needle_max_edge_px']
    assert n['needle_uv_area_frac'] == 1.0, n['needle_uv_area_frac']


def test_custom_aspect_levels_keeps_canonical_counts_and_warn():
    V, VT, F, FT = _needle_mesh()
    r = SC.semantic_audit(V, VT, F, FT, res=1024, canvas=False, roundtrip=False,
                          aspect_levels=(500.0, 5000.0, 50000.0))
    assert r['needle_faces_aspect_gt_100'] == 3, r
    assert r['needle_faces_aspect_gt_1000'] == 2, r
    assert r['needle_faces_aspect_gt_10000'] == 1, r
    assert r['semantic_verdict'] == 'WARN', r


def test_needle_atlas_is_warn():
    V, VT, F, FT = _needle_mesh()
    r = SC.semantic_audit(V, VT, F, FT, res=1024)
    assert r['semantic_verdict'] == 'WARN', r['reasons']
    assert r['needle_faces_aspect_gt_1000'] == 2
    assert any('针状' in s for s in r['reasons']), r['reasons']


def test_cli_exit_codes_and_json():
    import json
    import subprocess
    V, VT, F, FT = _two_squares()
    td = tempfile.mkdtemp()
    obj = os.path.join(td, 'clean.obj')
    # 借用 uv_semantic_core.write_obj_vt / uv_legalize.write_uv_obj 写 OBJ
    from tools.uv import uv_legalize as LG
    LG.write_uv_obj(obj, V, VT, F, FT)
    out = os.path.join(td, 'r.json')
    cp = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'uv', 'uv_semantic_check.py'),
                         obj, '--res', '1024', '--json', out],
                        capture_output=True, text=True)
    assert cp.returncode == 0, (cp.returncode, cp.stdout[-300:], cp.stderr[-300:])
    d = json.load(open(out, encoding='utf-8'))
    assert d['semantic_verdict'] == 'PASS'

def test_needle_stats_polygon_fallback_and_collapsed():
    # 非三角面走逐面回退：0.3×0.001 细长矩形 aspect=150 >100；共线“面”记 collapsed
    VT = np.array([(0.0, 0.0), (0.3, 0.0), (0.3, 0.001), (0.0, 0.001),
                   (0.5, 0.5), (0.6, 0.5), (0.7, 0.5), (0.8, 0.5)], float)
    F = np.array([[0, 1, 2, 3], [4, 5, 6, 7]], dtype=object)
    FT = np.array([[0, 1, 2, 3], [4, 5, 6, 7]], dtype=object)
    n = SC.needle_stats(VT, F, FT, res=1024)
    assert n['faces'] == 2 and n['collapsed_faces'] == 1, n
    assert n['needle_faces_aspect_gt_100'] == 1 and n['needle_faces_aspect_gt_1000'] == 0, n
    assert abs(n['needle_max_aspect'] - 150.0) < 1e-6, n
    assert n['needle_uv_area_frac'] == 1.0, n


def test_whole_atlas_and_roundtrip_accept_precomputed_groups():
    from tools.uv import uv_legalize as LG
    from tools.uv import uv_injectivity as inj
    V, VT, F, FT = _two_squares()
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    a = LG.whole_atlas_audit(V, VT, F, FT)
    b = LG.whole_atlas_audit(V, VT, F, FT, groups=groups)
    assert a == b, (a, b)
    ra = LG.roundtrip_audit(V, VT, F, FT, mem=a)
    rb = LG.roundtrip_audit(V, VT, F, FT, mem=b, groups=groups)
    assert ra == rb, (ra, rb)


def test_shared_scan_matches_separate_whole_and_subthreshold_audits():
    from tools.uv import uv_legalize as LG
    from tools.uv import uv_injectivity as inj
    # 硬重叠对（两个重叠三角）+ 休眠对（微米级浅重叠），验证一次 scan_tol 扫描拆分出的两套口径等价
    VT = np.array([(0.0, 0.0), (0.4, 0.0), (0.0, 0.4),
                   (0.1, 0.1), (0.3, 0.1), (0.1, 0.3),
                   (0.6, -1.0), (0.6, 1.0), (0.5, 0.0)], float)  # 休眠 A（L=1.4e-6 放大/平移到 0.5,0 附近）
    V = np.zeros((len(VT), 3))
    F = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]], dtype=object)
    FT = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]], dtype=object)
    # 第三张是退化大三角（面积为 0 不参与），再加两个构成休眠对的微三角
    VT = np.vstack([VT, np.array([(0.7, 0.7), (0.7, 0.7000001), (0.7000001, 0.7)])])
    V = np.zeros((len(VT), 3))
    F = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8], [9, 10, 11]], dtype=object)
    FT = F.copy()
    # 用真实 dormant mesh 的几何：A/B 绕原点 ±1e-6 级
    L = 1.4e-6
    Vd, VTd, Fd, FTd = _dormant_pair_mesh(L)
    off = len(VT)
    VT = np.vstack([VT, VTd + np.array([0.8, 0.5])])
    V = np.vstack([np.zeros((off, 3)), np.zeros_like(Vd)])
    F = np.array([list(r) for r in F] + [[off, off + 1, off + 2], [off + 3, off + 4, off + 5]], dtype=object)
    FT = np.array([list(r) for r in FT] + [[off, off + 1, off + 2], [off + 3, off + 4, off + 5]], dtype=object)
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    scan = LG._scan_pairs(VT, F, FT, groups, scan_tol=1e-18, eps=1e-12, max_pairs=200000)
    assert scan['truncated'] is False
    wa_plain = LG.whole_atlas_audit(V, VT, F, FT, groups=groups)
    wa_scan = LG.whole_atlas_audit(V, VT, F, FT, groups=groups, scan=scan)
    assert wa_plain == wa_scan, (wa_plain, wa_scan)
    dor_plain = LG.subthreshold_overlap_audit(VT, F, FT, groups=groups)
    dor_scan = LG.subthreshold_overlap_audit(VT, F, FT, groups=groups, scan=scan)
    assert dor_plain == dor_scan, (dor_plain, dor_scan)
    # 截断 scan 传给 whole 时必须忽略并走原回退，结果仍与不传一致
    scan_tr = LG._scan_pairs(VT, F, FT, groups, scan_tol=1e-18, eps=1e-12, max_pairs=1)
    assert scan_tr['truncated'] is True
    assert LG.whole_atlas_audit(V, VT, F, FT, groups=groups, scan=scan_tr) == wa_plain


def test_normalize_semantic_audit_params_and_call_modes_equivalence():
    V, VT, F, FT = _needle_mesh()
    base = SC.normalize_semantic_audit_params()
    assert base["res"] == 2048 and base["area_tol"] == 1e-12 and base["zero_tol"] == 1e-12
    assert base["eps"] == 1e-12 and base["flag_frac"] == 0.25 and base["max_pairs"] == 200000
    assert base["roundtrip"] is True and base["canvas"] is True and base["risky_charts_limit"] == 20
    kw = dict(res=1024, area_tol=1e-11, zero_tol=1e-11, eps=1e-11, flag_frac=1.0,
              aspect_levels=(500.0, 5000.0), roundtrip=False, canvas=True,
              max_pairs=50000, risky_charts_limit=3)
    rk = SC.semantic_audit(V, VT, F, FT, **kw)
    rp = SC.semantic_audit(V, VT, F, FT, params=kw)
    rl = SC.semantic_audit(V, VT, F, FT, *kw.values())
    assert rk == rp == rl, (rk, rp, rl)
    assert rk["res"] == 1024 and rk["area_tol"] == 1e-11 and rk["flag_frac"] == 1.0
    assert rk["needle_faces_aspect_gt_100"] == 3 and rk["semantic_verdict"] == "WARN"
    for fn in (SC.normalize_semantic_audit_params,):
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
    for call in (lambda: SC.semantic_audit(V, VT, F, FT, 1024, res=1024),
                 lambda: SC.semantic_audit(V, VT, F, FT, 1024, params={"res": 1024})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    try:
        SC.semantic_audit(V, VT, F, FT, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
        assert False, "too many positional config args must fail"
    except TypeError:
        pass


def test_normalize_needle_stats_params_and_call_modes_equivalence():
    V, VT, F, FT = _needle_mesh()
    base = SC.normalize_needle_stats_params()
    assert base["res"] == 2048
    assert base["aspect_levels"] == (100.0, 1000.0, 10000.0)
    assert base["_arrays"] is None
    opts = dict(res=512, aspect_levels=(50.0, 2000.0), _arrays=None)
    rk = SC.needle_stats(VT, F, FT, **opts)
    rp = SC.needle_stats(VT, F, FT, params=opts)
    rl = SC.needle_stats(VT, F, FT, 512, (50.0, 2000.0), None)
    assert rk == rp == rl
    def _fails(fn, error):
        try:
            fn()
        except error:
            return True
        return False

    assert _fails(lambda: SC.normalize_needle_stats_params({"not_a_param": 1}), ValueError)
    assert _fails(lambda: SC.normalize_needle_stats_params(not_a_param=1), TypeError)
    for call in (lambda: SC.needle_stats(VT, F, FT, 512, res=512),
                 lambda: SC.needle_stats(VT, F, FT, 512, params={"res": 512}),
                 lambda: SC.needle_stats(VT, F, FT, 512, (10.0,), None, 1)):
        assert _fails(call, TypeError)
