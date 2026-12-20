# -*- coding: utf-8 -*-
"""test_uv_seam_metrics.py — 缝/UV 读数的最小钉桩（纯 numpy，不依赖 Blender/外部资产）

三根桩：
  1) UV 等比连续 → 1 片、0 缝、畸变 1.00；
  2) 共享边两侧用不同 vt → 2 片、1 条 10mm 内部缝；
  3) xatlas 式复制顶点（几何重合、拓扑断开）→ 焊回位置后仍要量到那条 10mm 缝。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_seam_metrics as m  # 几何：两个并排正方形（各两三角），共享中间一条边（长度 10mm）
P6 = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 1, 0], [1, 1, 0], [2, 1, 0]], float) * 10
F6 = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4]], int)


def t_no_seam_single_chart():
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1]], float)
    res, _root, _d = m.measure(P6, F6, UVp, F6.copy())
    assert res["charts"] == 1, "UV 连续应读 1 片，实读 %d" % res["charts"]
    assert res["seam_len_mm"] == 0.0, "没有缝，缝长应为 0，实读 %.3f" % res["seam_len_mm"]
    assert abs(res["dist_p95"] - 1.0) < 1e-6, "等比摊平畸变应为 1.00"


def t_split_uv_makes_seam():
    # 左半用 vt 0/1/4/3，右半用 vt 6/7/8/9（坐标整体右移 1）→ 中间边两侧 UV 不等
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _root, _d = m.measure(P6, F6, UVp, UV)
    assert res["charts"] == 2, "UV 断开应读 2 片，实读 %d" % res["charts"]
    assert abs(res["seam_len_mm"] - 10.0) < 1e-6, "缝长应是共享边 10mm，实读 %.3f" % res["seam_len_mm"]


def t_duplicate_vertices_are_welded():
    # 右半边换成复制顶点 6/7/8（与 1/2/5 同位置），中间那条边的两端仍分开
    P = np.vstack([P6, P6[1], P6[2], P6[5]])
    F = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 4]], int)
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _root, _d = m.measure(P, F, UVp, UV)
    assert res["charts"] == 2, "复制顶点后仍应读 2 片，实读 %d" % res["charts"]
    assert abs(res["seam_len_mm"] - 10.0) < 1e-6, "缝长应焊回 10mm，实读 %.3f" % res["seam_len_mm"]


def t_visible_faces_zbuffer():
    """一块大三角的后面藏一块小三角：小三角必须被判不可见；把它挪到前面就可见。

    这是「可见缝」判据的地基——法线朝观众不等于露在外面（头发/披风会挡）。
    """
    far = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0]], float)
    small = np.array([[1, 1, 0], [3, 1, 0], [1, 3, 0]], float)
    P = np.vstack([far, small])
    F = np.array([[0, 1, 2], [3, 4, 5]], int)
    vis, _a = m.visible_faces(P, F, res=256)
    assert vis[0] and not vis[1], "小三角被完全挡住，却判成可见：%s" % vis

    P2 = P.copy()
    P2[3:, 2] = 0.5                                  # 小三角提到前面
    vis2, _ = m.visible_faces(P2, F, res=256)
    assert vis2[0] and vis2[1], "小三角挪到前面仍判不可见：%s" % vis2


def t_seam_vis_counts_only_hidden():
    """同一个 10mm 缝：横过来朝观众时算「可见缝」，立起来（正对边线）就不该按面积占比放大"""
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _r, _d = m.measure(P6, F6, UVp, UV)
    assert res["seam_vis_mm"] == 10.0, "平放的缝应读到 10mm 可见，实读 %.1f" % res["seam_vis_mm"]
    assert abs(res["seam_vis_frac"] - 1.0) < 1e-6, "唯一一条缝全可见，占比应为 1.0"


def t_uv_gap_second_caliber_on_split():
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _root, _d = m.measure(P6, F6, UVp, UV)
    assert res["charts"] == 2 and res["seam_edges"] == 1
    assert abs(res["uv_gap_len_mm"] - 10.0) < 1e-6, "真实 UV 跳变应读到 10mm，实读 %.3f" % res["uv_gap_len_mm"]
    assert res["uv_gap_edges"] == 1


def t_same_island_internal_gap_counted():
    """扇面 5 三角同岛，但一条共享径向边两端 UV 跳变：契约缝为 0，第二口径必须量到。"""
    ring = [(1, 0, 0), (0.309, 0.951, 0), (-0.809, 0.588, 0), (-0.809, -0.588, 0), (0.309, -0.951, 0)]
    P = np.array([[0, 0, 0]] + ring, float)
    F = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 5], [0, 5, 1]], int)
    UVp, UV = [], []
    for fi, f in enumerate(F):
        ids = []
        for v in f:
            uv = [P[v, 0], P[v, 1]]
            if fi == 0 and v == 1:
                uv[0] += 0.2
            ids.append(len(UVp)); UVp.append(uv)
        UV.append(ids)
    res, _root, _d = m.measure(P, F, np.array(UVp, float), np.array(UV, int))
    assert res["charts"] == 1 and res["seam_len_mm"] == 0.0
    assert abs(res["uv_gap_len_mm"] - 1.0) < 1e-6, "同岛切口应被第二口径计入，实读 %.3f" % res["uv_gap_len_mm"]
    assert res["uv_gap_edges"] == 1


def t_all_degenerate_faces_measure_returns_zero_dist_not_crash():
    P = np.zeros((3, 3), float)
    F = np.array([[0, 1, 2]], int)
    UVp = np.zeros((3, 2), float)
    res, _root, _d = m.measure(P, F, UVp, F.copy())
    assert res["area_mm2"] == 0.0, res
    for k in ("dist_p50", "dist_p95", "dist_p99", "dist_max"):
        assert res[k] == 0.0, (k, res[k])


def t_measure_params_mapping():
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1]], float)
    kw = m.measure(P6, F6, UVp, F6.copy(), crease_deg=40.0, label="p", front_deg=60.0, return_masks=False)[0]
    mp = m.measure(P6, F6, UVp, F6.copy(), params={"crease_deg": 40.0, "label": "p", "front_deg": 60.0, "return_masks": False})[0]
    assert kw == mp
    try:
        m.measure(P6, F6, UVp, F6.copy(), params={"not_a_param": 1})
    except ValueError as exc:
        assert "not_a_param" in str(exc), exc
    else:
        raise AssertionError("unknown measure params key must fail")


def t_reference_matching():
    p = P6[F6[::-1]].reshape(-1, 3) * .5
    g = np.arange(12).reshape(-1, 3)[:, ::-1]
    match, proof = m.matched_faces(P6, F6, p, g)
    assert match.tolist() == [3, 2, 1, 0] and proof['reference_scale'] == 2
    duplicate = np.vstack([F6, F6[0]])
    match, proof = m.matched_faces(P6, F6, P6, duplicate)
    assert match.tolist() == [-1, 1, 2, 3] and proof['excluded_reference'] == 2
    changed = P6.copy()
    changed[0, 2] += .01
    with np.testing.assert_raises(ValueError):
        m.matched_faces(P6, F6, changed, F6)



def t_pair_metrics_do_not_import_uv_solver():
    import builtins
    from pathlib import Path
    from unittest.mock import patch

    source = Path(HERE) / 'fixtures' / 'uv' / 'weld_reference' / 'ref.obj'
    original_import = builtins.__import__
    blocked = {'uv_island_coarsen', 'uv_island_retry', 'uv_auto_plan', 'uv_strand_cut',
               'uv_semantic_panels', 'uv_regen', 'uv_chart_merge', 'bpy'}

    def import_guard(name, globals=None, locals=None, fromlist=(), level=0):
        names = {name.rsplit('.', 1)[-1], *(fromlist or ())}
        assert not names & blocked, f'paired metrics imported a solver: {names & blocked}'
        return original_import(name, globals, locals, fromlist, level)

    with patch.object(builtins, '__import__', side_effect=import_guard):
        report = m.compare_regions(source, source, 40.)
    assert report['correspondence']['matched'] == 2233
    assert report['common_mm']['total']['local'] == report['common_mm']['total']['reference']
    assert report['common_mm']['total']['local'] > 0


def main():
    for fn in (t_no_seam_single_chart, t_split_uv_makes_seam, t_duplicate_vertices_are_welded,
               t_visible_faces_zbuffer, t_seam_vis_counts_only_hidden,
               t_uv_gap_second_caliber_on_split, t_same_island_internal_gap_counted,
               t_all_degenerate_faces_measure_returns_zero_dist_not_crash, t_measure_params_mapping, t_reference_matching,
               t_pair_metrics_do_not_import_uv_solver):
        fn()
        print("PASS %s" % fn.__name__)
    print("11/11 PASS")


if __name__ == "__main__":
    main()
    sys.exit(0)
