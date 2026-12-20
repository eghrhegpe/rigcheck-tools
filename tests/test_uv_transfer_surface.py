# -*- coding: utf-8 -*-
"""test_uv_transfer_surface.py — 高模表面 → 低模角点 UV 迁移的最小钉桩（纯 numpy + trimesh）。

三根桩：
  1) 平面高模 + 同顶点粗低模：迁移后低模角点 UV 应复现平面 UV（xy），误差 < 1e-5；
  2) 跨 chart 面：低模面三个角点落到高模两个不同 chart 上，应被标记为跨缝面；
  3) 越界 / 远离表面的角点：最近距离超阈值应标记 uncovered，不臆造 UV。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_transfer_surface as ts


def _raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def _plane_high():
    # 2x2 网格，z=0；顶点坐标 (x, y)，平面 UV = (x, y)
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0],
                  [0, 2, 0], [1, 2, 0], [2, 2, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                  [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7]], int)
    UVv = V[:, :2].copy()  # 顶点平面 UV = xy
    UV = UVv[F]            # 逐角点 UV (nf, 3, 2)
    return V, F, UV, UVv


def t_transfer_recovers_planar_uv():
    V, F, UV, UVv = _plane_high()
    # 同拓扑平面：面级对应应逐面复现高模角点 UV
    Fl = F
    out = ts.transfer_surface(V, F, UV, V, Fl, max_dist=1e-3)
    low_uv = out["low_uvc"]
    expect = UVv[Fl]
    got = low_uv[np.arange(len(Fl))]
    err = float(np.abs(got - expect).max())
    assert err < 1e-5, "迁移 UV 与平面 UV 最大误差 %.2e" % err
    assert not out["uncovered"].any(), "本件低模顶点都在高模表面，不应有 uncovered"


def t_cross_chart_face_flagged():
    # 高模：两个分开的三角，UV 分属两个不相交区间（chart A ∈ [0,0.3]，chart B ∈ [0.7,1]）
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], int)
    UVv = np.array([[0.0, 0.0], [0.3, 0.0], [0.0, 0.3],
                    [0.7, 0.7], [1.0, 0.7], [0.7, 1.0]], float)
    UV = UVv[F]  # 逐角点 UV (nf, 3, 2)
    # 低模一个三角跨在两高模三角之间（顶点取两三角邻近位置）
    Vl = np.array([[0.5, 0.2, 0.0], [2.5, 0.2, 0.0], [1.0, 0.8, 0.0]], float)
    Fl = np.array([[0, 1, 2]], int)
    # 默认档保留 Round3c 验收基线：跨岛冲突只记录（preserve），保留 seed 三角投影不丢角点
    out = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0)
    assert out["cross_chart_faces"].tolist() == [True], "跨两 chart 的面应标记跨缝"
    assert out["island_action"] == "preserve"
    assert out["island_conflict"].any(), "默认档应独立记录跨岛冲突"
    assert not out["island_conflict_qualified"].any(), "precision=0 不应产生可丢弃冲突"
    assert not out["uncovered"].any(), "默认档不应把跨 chart 角点整片丢空"
    assert np.isfinite(out["low_uvc"]).all()
    # 严格档：drop 策略把远离种子的异岛角点标 uncovered
    strict = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, strict_island=True)
    assert strict["cross_chart_faces"].tolist() == [True], "跨两 chart 的面应标记跨缝"
    assert strict["island_action"] == "drop"
    assert strict["uncovered"].any(), "严格档应把远离种子的异岛角点标 uncovered"
    assert np.isnan(strict["low_uvc"][strict["uncovered"]]).all()
    valid = strict["low_uvc"][~strict["uncovered"]]
    assert len(valid) and np.all((valid >= 0) & (valid <= 1))
    # 检测与处置分离：显式 preserve + precision=1 只标冲突，不丢角点/不写 NaN
    preserved = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0,
                                    island_precision=1.0, island_action="preserve")
    assert preserved["island_action"] == "preserve"
    assert preserved["island_conflict"].any() and preserved["island_conflict_qualified"].any()
    assert not preserved["uncovered"].any() and np.isfinite(preserved["low_uvc"]).all()
    # 显式 drop 且未给 precision 时按严格档 1.0 处理
    dropped = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_action="drop")
    assert dropped["island_action"] == "drop" and dropped["island_precision"] == 1.0
    assert dropped["uncovered"].any()
    # 连续精度：该面 seed 岛支持占比 2/3；0.5 足够触发，0.2 仍放行
    graded = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=0.5)
    assert abs(graded["island_precision"] - 0.5) < 1e-12
    assert abs(float(graded["island_support"][0]) - 2.0 / 3.0) < 1e-12
    assert graded["uncovered"].any(), "precision=0.5 应按支持占比触发跨岛过滤"
    loose = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=0.2)
    assert not loose["uncovered"].any(), "precision=0.2 应容忍少数跨岛角点"
    assert _raises_value_error(lambda: ts.transfer_surface(
        V, F, UV, Vl, Fl, max_dist=1.0, island_precision=1.2)), "超出 [0,1] 应抛 ValueError"
    assert _raises_value_error(lambda: ts.transfer_surface(
        V, F, UV, Vl, Fl, max_dist=1.0, island_action="bogus")), "非法 island_action 应抛 ValueError"


def t_uncovered_flagged_when_off_surface():
    V, F, UV, _ = _plane_high()
    # 退化三角：角点 0 远离表面，角点 1 在表面上
    Vl = np.array([[10.0, 10.0, 10.0], [1.0, 1.0, 0.0]], float)
    Fl = np.array([[0, 1, 1]], int)
    out = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1e-3)
    assert out["uncovered"][0, 0], "远离表面的角点应标记 uncovered"
    assert np.isnan(out["low_uvc"][0, 0]).all(), "uncovered 角点 UV 应为 NaN，不得臆造"



def t_weld_merges_same_chart_corners():
    # 两个共享边(1-2)的三角，同 chart；共享顶点 UV 初值不一致 → 咬合后应相等
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [1, 0], [0, 1]]
    UVc[1] = [[1.2, 0.2], [1, 1], [0.2, 1.2]]  # 顶点1/2 与面0不一致
    out = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7]), cluster_tol=None)
    uv = out["uv"]
    # 共享顶点 1：面0角1 与 面1角0 相等；顶点 2：面0角2 与 面1角2 相等
    assert np.allclose(uv[0, 1], uv[1, 0], atol=1e-12)
    assert np.allclose(uv[0, 2], uv[1, 2], atol=1e-12)
    assert out["changed_corners"] >= 2
    # 非共享角点(0,0)与(3,3)不动
    assert np.allclose(uv[0, 0], [0, 0]) and np.allclose(uv[1, 1], [1, 1])


def t_weld_keeps_cross_chart_separate():
    # 同一对三角但种子 chart 不同（跨源缝）→ 共享顶点 UV 不合并
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0.2, 0], [0, 0.2]]
    UVc[1] = [[0.8, 0.8], [1, 1], [0.8, 1]]
    out = ts.weld_corner_uvs(V, F, UVc, np.array([1, 2]))
    uv = out["uv"]
    assert np.allclose(uv, UVc), "跨 chart 共享顶点不得被焊接"
    assert out["changed_corners"] == 0


def t_weld_area_weighted_and_uncovered_untouched():
    # 面0 面积 1、面1 面积 1；共享顶点1 的 UV 均值 = (0.5,0.5)
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0, 0], [0, 1]]
    UVc[1] = [[1, 1], [1, 1], [0, 1]]
    unc = np.zeros((2, 3), bool)
    unc[1, 0] = True  # 面1角0 uncovered，不参与合并也不回写
    out = ts.weld_corner_uvs(V, F, UVc, np.array([3, 3]), uncovered=unc, cluster_tol=None)
    uv = out["uv"]
    assert np.isclose(uv[0, 1, 0], 0.0) and np.isclose(uv[0, 1, 1], 0.0)
    assert np.allclose(uv[1, 0], [1, 1]), "uncovered 角点不应被改写"




def t_weld_cluster_tol_splits_far_uv():
    # 同一顶点同一 chart 的两个角点 UV 相距 0.5（疑似错配/跨缝）：cluster_tol=0.05 应拆开不焊
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0, 0], [0, 1]]
    UVc[1] = [[0.5, 0.5], [1, 1], [0.5, 1]]
    out = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7]), cluster_tol=0.05)
    uv = out["uv"]
    assert np.allclose(uv, UVc), "超出 cluster_tol 的角点不得被平均"
    assert out["changed_corners"] == 0
    assert out["clusters"] > out["groups"], "应有组被 UV 距离拆成多簇"
    # 阈值放宽到 1.0 时恢复合并
    out2 = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7]), cluster_tol=1.0)
    assert np.allclose(out2["uv"][0, 1], out2["uv"][1, 0], atol=1e-12)
    assert out2["clusters"] == out2["groups"]


def t_weld_cluster_tol_merges_near_uv_only():
    # 三面共享顶点1、同 chart：两个近(距0.01)、一个远(距0.5)。近者合并，远者保持独立
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [0, -1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2], [0, 1, 4]], int)
    UVc = np.zeros((3, 3, 2))
    UVc[0] = [[0, 0], [0.2, 0.2], [0, 1]]
    UVc[1] = [[0.201, 0.2], [1, 1], [1, 0]]
    UVc[2] = [[0, 0], [0.7, 0.7], [0, -1]]
    out = ts.weld_corner_uvs(V, F, UVc, np.array([2, 2, 2]), cluster_tol=0.05)
    uv = out["uv"]
    assert np.allclose(uv[0, 1], uv[1, 0], atol=1e-12), "近邻角点应合并"
    assert np.allclose(uv[2, 1], [0.7, 0.7]), "远角点应保持独立"
    assert out["clusters"] > out["groups"]
    assert out["max_uv_shift"] <= 0.05




def t_transfer_normal_filter_avoids_backface_seed():
    # 薄片双层：正面 z=0 法线 +z、UV 在左侧；背面 z=0.001 反向绕序法线 -z、UV 在右侧。
    # 低模面在 z=0.0009（离背面更近）且法线 +z，应选同向正面而不是更近的背面。
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [0, 0, 0.001], [0, 1, 0.001], [1, 0, 0.001]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], int)  # 面1绕序反向 -> 法线 -z
    UVv = np.array([[0.0, 0.0], [0.3, 0.0], [0.0, 0.3],
                    [0.7, 0.7], [0.7, 1.0], [1.0, 0.7]], float)
    UV = UVv[F]
    Vl = np.array([[0, 0, 0.0009], [1, 0, 0.0009], [0, 1, 0.0009]], float)
    Fl = np.array([[0, 1, 2]], int)
    out = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0)
    got = out["low_uvc"][0]
    assert float(got[:, 0].max()) < 0.5, "法线同向过滤后应取正面 UV（左半图），实际 %s" % got
    # 关闭法线过滤时旧的最近中心会选背面 UV（右半图）
    out_old = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, normal_filter=False)
    assert float(out_old["low_uvc"][0][:, 0].min()) > 0.5




def t_weld_preserve_orientation_rejects_flipping_cluster():
    # 面0 顶点1 UV(0.1,0) 是一块很薄的三角；面1 同顶点 UV(-0.2,0)。合并后顶点1变 -0.05 -> 面0 翻面。
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0.1, 0], [0, 1]]
    UVc[1] = [[-0.2, 0], [1, 1], [0, 1]]
    out_bad = ts.weld_corner_uvs(V, F, UVc, np.array([5, 5]), cluster_tol=0.4)
    assert out_bad["uv"][0, 1, 0] < 0, "不保护时合并会让面0翻转（测试前提）"
    out = ts.weld_corner_uvs(V, F, UVc, np.array([5, 5]), cluster_tol=0.4,
                             preserve_orientation=True)
    # 均值 -0.05 会翻面 -> 回退到簇成员原 UV（先试权重最大的面0角点 0.1），合并且不翻面
    assert np.allclose(out["uv"][0, 1], out["uv"][1, 0], atol=1e-12), "回退目标仍应完成合并"
    assert abs(out["uv"][0, 1, 0] - 0.1) < 1e-12
    for fi in range(2):
        uv = out["uv"][fi]
        area = 0.5 * ((uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) -
                      (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0]))
        assert area > 0, "回退后不得产生翻面"
    assert out["fallback_clusters"] >= 1


def t_weld_edge_connected_only_merges_via_shared_edges():
    # 面0/面1 共享边(1,2)；面2 只在顶点1 与它们相邻（不共享边）。三者 UV 都接近。
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [1, -1, 0], [2, -1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2], [1, 4, 5]], int)
    UVc = np.zeros((3, 3, 2))
    UVc[0] = [[0, 0], [0.20, 0.20], [0, 1]]
    UVc[1] = [[0.21, 0.20], [1, 1], [0, 1]]
    UVc[2] = [[0.22, 0.20], [1, 0], [1, -1]]
    out = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7, 7]), cluster_tol=0.1,
                             edge_connected=True)
    uv = out["uv"]
    assert np.allclose(uv[0, 1], uv[1, 0], atol=1e-12), "共享边的近邻角点应合并"
    assert np.allclose(uv[2, 0], [0.22, 0.20]), "仅共享顶点、不共享边的角点不应被合并"
    out_uv = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7, 7]), cluster_tol=0.1,
                                edge_connected=False)
    assert np.allclose(out_uv["uv"][0, 1], out_uv["uv"][2, 0], atol=1e-12), "纯 UV 距离模式会合并三者"



def t_transfer_and_weld_param_modes_match_legacy():
    def plain(x):
        if isinstance(x, np.ndarray):
            return ('nd', str(x.dtype), x.shape,
                    np.where(np.isnan(x) if x.dtype.kind == 'f' else False, 999.0, x).tolist())
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return tuple(plain(v) for v in x)
        if isinstance(x, np.generic):
            return plain(x.item())
        return x

    d = ts.normalize_transfer_surface_params()
    assert d["max_dist"] is None and d["bbox_diag"] is None and d["normal_filter"] is True
    assert d["candidate_k"] is None and d["chart_atol"] == 1e-6 and d["strict_island"] is False
    assert d["island_precision"] is None and d["island_action"] == "auto"
    V, F, UV, _ = _plane_high()
    Vc = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    Fc = np.array([[0, 1, 2], [3, 4, 5]], int)
    UVc = np.array([[0., 0.], [.3, 0.], [0., .3], [.7, .7], [1., .7], [.7, 1.]], float)[Fc]
    Vlc = np.array([[.5, .2, 0], [2.5, .2, 0], [1., .8, 0]], float)
    Flc = np.array([[0, 1, 2]], int)
    kw = dict(max_dist=.5, bbox_diag=3., normal_filter=False, candidate_k=4,
              chart_atol=1e-4, strict_island=False, island_precision=.5,
              island_action="preserve")
    a = ts.transfer_surface(Vc, Fc, UVc, Vlc, Flc, **kw)
    p = ts.transfer_surface(Vc, Fc, UVc, Vlc, Flc, params=kw)
    l = ts.transfer_surface(Vc, Fc, UVc, Vlc, Flc, *kw.values())
    assert plain(a) == plain(p) == plain(l)
    # legacy default position still behaves like keyword
    a2 = ts.transfer_surface(Vc, Fc, UVc, Vlc, Flc, max_dist=1., strict_island=True)
    l2 = ts.transfer_surface(Vc, Fc, UVc, Vlc, Flc, 1., None, True, None, 1e-6, True, None, "auto")
    assert plain(a2) == plain(l2)

    wd = ts.normalize_weld_corner_uvs_params()
    assert wd["uncovered"] is None and wd["area_weight"] is True and wd["cluster_tol"] == 0.1
    assert wd["edge_connected"] is False and wd["preserve_orientation"] is False
    assert wd["orientation_fallback"] is True
    Vlw = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [0, 2, 0]], float)
    Flw = np.array([[0, 1, 2], [0, 2, 3], [2, 4, 3]], int)
    UVw = np.array([[[0., 0.], [1., 0.], [0., 1.]],
                    [[.02, .01], [1., 1.], [0., 0.]],
                    [[0., 1.], [1., 1.], [0., 0.]]], float)
    chart = np.array([0, 0, 1])
    unc = np.array([[False, False, False], [False, True, False], [False, False, True]])
    wkw = dict(uncovered=unc, area_weight=False, cluster_tol=.05,
               edge_connected=True, preserve_orientation=True, orientation_fallback=False)
    wa = ts.weld_corner_uvs(Vlw, Flw, UVw, chart, **wkw)
    wp = ts.weld_corner_uvs(Vlw, Flw, UVw, chart, params=wkw)
    wl = ts.weld_corner_uvs(Vlw, Flw, UVw, chart, *wkw.values())
    assert plain(wa) == plain(wp) == plain(wl)
    for fn in (ts.normalize_transfer_surface_params, ts.normalize_weld_corner_uvs_params):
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
    for call in (lambda: ts.transfer_surface(V, F, UV, V, F, 1e-3, max_dist=1e-3),
                 lambda: ts.transfer_surface(V, F, UV, V, F, 1e-3, params={"max_dist": 1e-3}),
                 lambda: ts.weld_corner_uvs(Vlw, Flw, UVw, chart, None, uncovered=unc),
                 lambda: ts.weld_corner_uvs(Vlw, Flw, UVw, chart, None, params={"uncovered": unc})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    for call in (lambda: ts.transfer_surface(V, F, UV, V, F, *range(9)),
                 lambda: ts.weld_corner_uvs(Vlw, Flw, UVw, chart, *range(7))):
        try:
            call()
            assert False, "too many positional config args must fail"
        except TypeError:
            pass

def main():
    t_transfer_recovers_planar_uv()
    print("PASS t_transfer_recovers_planar_uv")
    t_cross_chart_face_flagged()
    print("PASS t_cross_chart_face_flagged")
    t_uncovered_flagged_when_off_surface()
    print("PASS t_uncovered_flagged_when_off_surface")
    t_weld_merges_same_chart_corners()
    print("PASS t_weld_merges_same_chart_corners")
    t_weld_keeps_cross_chart_separate()
    print("PASS t_weld_keeps_cross_chart_separate")
    t_weld_area_weighted_and_uncovered_untouched()
    print("PASS t_weld_area_weighted_and_uncovered_untouched")
    t_weld_cluster_tol_splits_far_uv()
    print("PASS t_weld_cluster_tol_splits_far_uv")
    t_weld_cluster_tol_merges_near_uv_only()
    print("PASS t_weld_cluster_tol_merges_near_uv_only")
    t_transfer_normal_filter_avoids_backface_seed()
    print("PASS t_transfer_normal_filter_avoids_backface_seed")
    t_weld_preserve_orientation_rejects_flipping_cluster()
    print("PASS t_weld_preserve_orientation_rejects_flipping_cluster")
    t_weld_edge_connected_only_merges_via_shared_edges()
    print("PASS t_weld_edge_connected_only_merges_via_shared_edges")
    t_transfer_and_weld_param_modes_match_legacy()
    print("PASS t_transfer_and_weld_param_modes_match_legacy")
    print("12/12 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
