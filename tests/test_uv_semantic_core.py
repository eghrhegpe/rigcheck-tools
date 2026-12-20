# -*- coding: utf-8 -*-
"""test_uv_semantic_core.py — 语义 UV 共享原语的最小钉桩（纯 numpy，不依赖资产/Blender）。

钉六条：
  1) load_obj 经 rigcheck_util.load_obj_vt 归一为 0-based 面角索引（含负索引/四边形/双索引）；
  2) write_obj_vt 只改 vt 行、保留其余行；vt 数不匹配必须报错；
  3) UV Jacobian 列基正确：J 作用在局部边向量上等于两端 UV 差（防转置回归）；
  4) chart_metrics：等比映射 dist=1；方向 +V/-V 的 dir_cons 与 reverse_frac 正确；
  5) flip_stats：正常/翻面/退化零面积在 zero_tol 与 inclusive_zero 下的口径；
  6) chart_align_angle + rotate_faces_uv：把 +U 方向转到 +V，刚体旋转不改变畸变。
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_core as c


def _square_obj(uv=(0, 0, 1, 0, 1, 1, 0, 1)):
    return "\n".join([
        "o sq", "v 0 0 0", "v 1 0 0", "v 1 0 1", "v 0 0 1",
        "vt %.6f %.6f" % (uv[0], uv[1]),
        "vt %.6f %.6f" % (uv[2], uv[3]),
        "vt %.6f %.6f" % (uv[4], uv[5]),
        "vt %.6f %.6f" % (uv[6], uv[7]),
        "f 1/1 2/2 3/3 4/4", ""])


def t_load_obj_zero_based_and_negative_indices():
    txt = "\n".join([
        "v 0 0 0", "v 1 0 0", "v 0 1 0",
        "vt 0 0", "vt 1 0", "vt 0 1",
        "f 1/1 2/2 3/3",
        "f -3/1 -1/3 -2/2", ""])
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.obj")
        open(p, "w").write(txt)
        V, VT, F, FT = c.load_obj(p)
    assert V.shape == (3, 3) and VT.shape == (3, 2), (V.shape, VT.shape)
    assert [list(map(int, f)) for f in F] == [[0, 1, 2], [0, 2, 1]], F
    assert [list(map(int, t)) for t in FT] == [[0, 1, 2], [0, 2, 1]], FT


def t_write_obj_vt_preserves_non_vt():
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "a.obj")
        dst = os.path.join(td, "b.obj")
        open(src, "w").write(_square_obj())
        V, VT, F, FT = c.load_obj(src)
        VT2 = VT.copy()
        VT2[:, 0] += 0.25
        c.write_obj_vt(src, dst, VT2)
        lines0 = open(src).readlines()
        lines1 = open(dst).readlines()
        assert len(lines0) == len(lines1)
        for a, b in zip(lines0, lines1):
            if a.startswith("vt "):
                assert b.startswith("vt ") and a != b
            else:
                assert a == b
        V2, VT2b, F2, FT2 = c.load_obj(dst)
        assert np.allclose(V2, V) and np.allclose(VT2b, VT2)
        bad = False
        try:
            c.write_obj_vt(src, dst, np.vstack([VT, [[0, 0]]]))
        except ValueError:
            bad = True
        assert bad, "vt 数量不匹配应抛 ValueError"


def t_jacobian_maps_edges_to_uv_deltas():
    p0 = np.array([0., 0., 0.])
    p1 = np.array([1., 1., 0.])
    p2 = np.array([-1., 2., 0.])
    uv0 = np.array([0.1, 0.2]); uv1 = np.array([0.7, 0.4]); uv2 = np.array([0.3, 0.9])
    res, area = c.triangle_uv_jacobian(p0, p1, p2, uv0, uv1, uv2)
    assert res is not None and area > 0
    J, bx, by = res
    e1, e2 = p1 - p0, p2 - p0
    loc1 = np.array([e1 @ bx, e1 @ by])
    loc2 = np.array([e2 @ bx, e2 @ by])
    assert np.allclose(J @ loc1, uv1 - uv0, atol=1e-12)
    assert np.allclose(J @ loc2, uv2 - uv0, atol=1e-12)


def t_metrics_identity_and_direction():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "sq.obj")
        open(p, "w").write(_square_obj())  # 默认 UV：+X→+U, +Z→+V
        V, VT, F, FT = c.load_obj(p)
        # V 坐标是 (x, 0, z)，+Y 方向在 3D 中退化为 (0,1,0) 不在面平面；用面内 +Z 方向
        D = {0: np.array([0., 0., 1.])}
        r = c.chart_metrics(V, VT, F, FT, [0], D)
        assert abs(r["dist_p95"] - 1.0) < 1e-6, r
        assert r["dir_cons"] > 0.999, r
        assert r["reverse_frac"] == 0.0, r
        assert abs(r["area3"] - 1.0) < 1e-6 and abs(r["uvarea"] - 1.0) < 1e-6, r
        # 翻转 V：UV=(0,0),(0,-1)... 相当于反转 V
        open(p, "w").write(_square_obj(uv=(0, 0, 1, 0, 1, -1, 0, -1)))
        V, VT, F, FT = c.load_obj(p)
        r2 = c.chart_metrics(V, VT, F, FT, [0], D)
        assert r2["dir_cons"] < -0.999 and r2["reverse_frac"] == 1.0, r2


def t_flip_stats_rules():
    # 平面三角形，正常 UV / 翻转 UV / 退化 UV
    V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
    F = np.array([[0, 1, 2]], dtype=object)
    ok_vt = np.array([[0., 0.], [1., 0.], [0., 1.]])
    flip_vt = np.array([[0., 0.], [0., 1.], [1., 0.]])
    deg_vt = np.array([[0., 0.], [0.5, 0.], [1., 0.]])
    FT = np.array([[0, 1, 2]], dtype=object)
    r = c.flip_stats_obj(V, ok_vt, F, FT, [0])
    assert r["flips"] == 0 and r["flip_area_frac"] == 0.0
    r = c.flip_stats_obj(V, flip_vt, F, FT, [0])
    assert r["flips"] == 1 and abs(r["flip_area_frac"] - 1.0) < 1e-12
    r = c.flip_stats_obj(V, deg_vt, F, FT, [0], zero_tol=1e-12, inclusive_zero=False)
    assert r["flips"] == 0, "zero_tol=1e-12 下退化零面积不记翻面"
    r = c.flip_stats_obj(V, deg_vt, F, FT, [0], inclusive_zero=True)
    assert r["flips"] == 1 and abs(r["flip_area_frac"] - 1.0) < 1e-12
    r = c.flip_stats_map(V, F, [0], {0: np.array([0., 0.]), 1: np.array([1., 0.]), 2: np.array([0., 1.])})
    assert r["flips"] == 0


def t_align_rotates_u_to_v_and_preserves_dist():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "sq.obj")
        open(p, "w").write(_square_obj())  # UV 与 3D (x,z) 同向：+Z 对应 +V? 这里 V 坐标是 (x,0,z)
        V, VT, F, FT = c.load_obj(p)
        # 3D +Z 在 UV 中指向 +V（uv z 相同），先人为旋转 -90° 使其指向 +U
        VT0 = VT.copy()
        c.rotate_faces_uv(VT0, F, FT, [0], -np.pi / 2)
        D = {0: np.array([0., 0., 1.])}
        r0 = c.chart_metrics(V, VT0, F, FT, [0], D)
        assert r0["dir_cons"] < 0.001 and abs(r0["mean_angle_from_x"]) < 1e-6, r0
        alpha = c.chart_align_angle(V, VT0, F, FT, [0], D)
        VT1 = VT0.copy()
        ids = c.rotate_faces_uv(VT1, F, FT, [0], alpha)
        assert len(ids) == 4
        r1 = c.chart_metrics(V, VT1, F, FT, [0], D)
        assert r1["dir_cons"] > 0.999 and r1["reverse_frac"] == 0.0, r1
        assert abs(r1["dist_p95"] - r0["dist_p95"]) < 1e-9, (r0, r1)
        assert np.allclose(VT0, VT) is False  # 输入对象确实变了


def t_chart_metrics_zero_3d_area_is_none_not_nan():
    V = np.zeros((3, 3))
    VT = np.array([[0, 0], [1, 0], [0, 1]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = F.copy()
    D = {0: np.array([0., -1., 0.])}
    r = c.chart_metrics_raw(V, VT, F, FT, [0], D)
    assert r["dist_p50"] is None and r["dist_p95"] is None and r["dist_p99"] is None, r
    for k, v in r.items():
        if isinstance(v, (float, np.floating)):
            assert not np.isnan(v), (k, v)
    m = c.chart_metrics(V, VT, F, FT, [0], D)
    assert m["dist_p50"] is None and "min_width_px_1024" in m and "pixel_area_1024" in m, m
    assert m["mean_angle_from_x"] == 0.0
    # 混合：一个有效面 + 一个 3D 退化面（UV 仍非零）不能把权重和中 0 分量算成 NaN
    V2 = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    VT2 = np.array([[0, 0], [1, 0], [0, 1], [2, 0], [3, 0], [2, 1]], float)
    F2 = np.array([[0, 1, 2], [3, 4, 5]], dtype=object); FT2 = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    r2 = c.chart_metrics_raw(V2, VT2, F2, FT2, [0, 1], D)
    assert r2["dist_p50"] is not None and not np.isnan(r2["dist_p95"]), r2


def main():
    fns = (t_load_obj_zero_based_and_negative_indices, t_write_obj_vt_preserves_non_vt,
           t_jacobian_maps_edges_to_uv_deltas, t_metrics_identity_and_direction,
           t_flip_stats_rules, t_align_rotates_u_to_v_and_preserves_dist,
           t_chart_metrics_zero_3d_area_is_none_not_nan)
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("%d/%d PASS" % (len(fns), len(fns)))


if __name__ == "__main__":
    main()
    raise SystemExit(0)