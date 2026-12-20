# -*- coding: utf-8 -*-
"""test_uv_semantic_seam.py — 语义切缝共享原语（uv_semantic_seam）最小钉桩。

合成网格：绕 y 轴闭合圆管（nθ×ny 顶点），用于验证：
  边界环 → 轴拟合/极角 → 角度罚权 Dijkstra 切缝 → 圆柱条带 UV → 子网格 OBJ 写回 → Blender LSCM 重摊。
"""
import math
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_seam as SS
from tools.uv import uv_semantic_core as core


def _tube(nt=8, ny=4, tilt=0.2, x0=0.5, r=0.5, y0=0.0, dy=0.25, zshift=0.3):
    """闭合圆管：中心线 x=x0+tilt*y, z=-0.3*y；半径 r。返回 V, F(局部 0-based 四边面), theta。"""
    V = []
    for j in range(ny):
        y = y0 + j * dy
        for i in range(nt):
            th = 2 * math.pi * i / nt
            V.append([x0 + tilt * y + r * math.cos(th), y, -zshift * y + r * math.sin(th)])
    F = []
    for j in range(ny - 1):
        for i in range(nt):
            a = j * nt + i
            b = j * nt + (i + 1) % nt
            c = (j + 1) * nt + (i + 1) % nt
            d = (j + 1) * nt + i
            F.append([a, b, c, d])
    return np.array(V, float), F


def test_wrap_angle_range_and_edge_angle_dev_short_arc():
    for a in (-3 * math.pi, -math.pi, math.pi, 3 * math.pi):
        w = SS.wrap_angle(a)
        assert -math.pi < w <= math.pi and abs(abs(w) - math.pi) < 1e-12, (a, w)
    # 跨 ±π 的两端角：短弧中点约 2.892 rad，角差不能超过 π
    th = np.array([2.0, -2.5, 0.0])
    dev = SS._edge_angle_dev(th, 0, 1, 0.0)
    assert dev <= math.pi + 1e-12, dev
    assert abs(dev - 2.89159) < 1e-3, dev
    # 同侧两端取平均偏差
    assert abs(SS._edge_angle_dev(np.array([0.4, 0.6]), 0, 1, 0.1) - 0.4) < 1e-12


def test_build_local_mesh_edge_info_and_boundary_loops():
    V, F = _tube()
    verts, faces, vmap = SS.build_local_mesh(V, F, list(range(len(F))))
    assert len(verts) == len(V) and len(faces) == len(F)
    assert sorted(vmap.keys()) == list(range(len(V)))
    counts, edges, bnd = SS.edge_info(faces)
    assert len(edges) == 8 * 3 + 8 * 4   # 3 环 × 8 竖边 + 4 排 × 8 横边
    assert len(bnd) == 16                  # 上下两个边界环各 8 边
    loops = SS.boundary_loops(verts, bnd)
    assert sorted(len(l) for l in loops) == [8, 8]
    # 每条边最多被 2 个面共享；边界边计数=1
    assert all(c in (1, 2) for c in counts.values())


def test_fit_axis_centerline_and_theta_fn():
    V, F = _tube(nt=12, ny=5, tilt=0.2, x0=0.5, r=0.5, dy=0.25)
    coefs, radial = SS.fit_axis_centerline(V, axis=1, plane=(0, 2))
    # 拟合 x(y)、z(y) 线性系数
    assert abs(coefs[0][0] - 0.2) < 1e-6 and abs(coefs[0][1] - 0.5) < 1e-6
    assert abs(coefs[2][0] + 0.3) < 1e-6 and abs(coefs[2][1]) < 1e-6
    th = SS.axis_theta_fn(V, coefs, axis=1, plane=(0, 2))
    assert len(th) == len(V)
    # 半径稳定在 0.5 附近
    assert abs(np.median(radial) - 0.5) < 1e-6
    # 极角覆盖完整圆
    assert np.ptp(th) > math.pi


def test_tube_seam_dijkstra_stays_at_hidden_angle():
    nt, ny = 16, 6
    V, F = _tube(nt=nt, ny=ny)
    verts, faces, vmap = SS.build_local_mesh(V, F, list(range(len(F))))
    counts, edges, bnd = SS.edge_info(faces)
    loops = SS.boundary_loops(verts, bnd)
    loops = sorted(loops, key=lambda l: np.mean(verts[l][:, 1]))
    coefs, _ = SS.fit_axis_centerline(verts, axis=1, plane=(0, 2))
    th = SS.axis_theta_fn(verts, coefs, axis=1, plane=(0, 2))
    t0 = -math.pi / 2   # 手臂底面
    seams, path = SS.tube_seam(verts, faces, loops[0], loops[1], th, t0, edges=edges, angle_penalty=150.0)
    # 起点/终点在各自边界环上，且都贴近 t0
    assert path[0] in set(loops[0]) and path[-1] in set(loops[1])
    assert abs(SS.wrap_angle(th[path[0]] - t0)) < 2 * math.pi / nt
    assert abs(SS.wrap_angle(th[path[-1]] - t0)) < 2 * math.pi / nt
    # 角度罚权足够大时，路径不会绕到背面：每一步的极角偏差都很小
    assert max(abs(SS.wrap_angle(th[v] - t0)) for v in path) < 2 * math.pi / nt + 1e-9
    # 路径步数约等于环间层数（直线竖切）
    assert len(path) == ny
    assert len(seams) == len(path) - 1
    edge_set = {tuple(sorted(e)) for e in edges}
    assert all(tuple(sorted(e)) in edge_set for e in seams)
    # 无罚权（penalty=0）时行为仍合法：返回连通路径
    seams0, path0 = SS.tube_seam(verts, faces, loops[0], loops[1], th, t0, edges=edges, angle_penalty=0.0)
    assert len(path0) >= 2 and len(seams0) == len(path0) - 1


def test_cylinder_strip_uv_continuous_except_seam():
    nt, ny = 16, 5
    V, F = _tube(nt=nt, ny=ny, r=0.5, tilt=0.0)
    faces = list(range(len(F)))
    theta0 = math.pi   # 背面竖缝
    uv = SS.cylinder_strip_uv(V, F, faces, theta0=theta0, axis=1, plane=(0, 2), nb=4)
    assert set(uv.keys()) == set(faces)
    allu = []
    big_jumps = 0
    for fi in faces:
        pts = uv[fi]
        assert len(pts) == 4 and all(math.isfinite(u) and math.isfinite(v) for u, v in pts)
        us = sorted(p[0] for p in pts)
        if us[-1] - us[0] > 0.9 * (2 * math.pi * 0.5 / nt) * 1.5:
            big_jumps += 1   # 只有跨缝的那一列面（恰有 1 个面）出现 u 大跳
        allu += [p[0] for p in pts]
    assert big_jumps == ny - 1, big_jumps
    assert max(allu) - min(allu) > 2.0   # 展开长度接近周长 2πr≈3.14
    # v 沿轴向单调：同一面内最大最小 v 差 ≈ dy
    for fi in faces[:4]:
        vs = [p[1] for p in uv[fi]]
        assert abs((max(vs) - min(vs)) - 0.25) < 1e-6


def test_split_faces_by_plane():
    V, F = _tube(nt=8, ny=5)   # y: 0,0.25,0.5,0.75,1.0
    lo, hi = SS.split_faces_by_plane(V, F, list(range(len(F))), axis=1, threshold=0.5)
    assert len(lo) + len(hi) == len(F) and lo and hi
    assert all(V[F[f]].mean(0)[1] <= 0.5 for f in lo)
    assert all(V[F[f]].mean(0)[1] > 0.5 for f in hi)


def test_write_submesh_obj_roundtrip_with_new_uv():
    V, F = _tube(nt=8, ny=3)
    VT = np.zeros((1, 2))
    FT = [[0] * len(f) for f in F]
    faces = list(range(2, 7))
    uv = SS.cylinder_strip_uv(V, F, faces, theta0=0.0, nb=2)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "sub.obj")
        SS.write_submesh_obj(p, V, VT, F, FT, faces, new_uv=uv)
        V2, VT2, F2, FT2 = core.load_obj(p)
        assert len(F2) == len(faces)
        assert len(V2) == len({v for f in faces for v in F[f]})
        assert len(VT2) > 0
        # 逐面角 UV 与输入一致（6 位小数写回）
        for k, fi in enumerate(faces):
            got = [tuple(np.round(VT2[t], 6)) for t in FT2[k]]
            want = [(round(u, 6), round(v, 6)) for u, v in uv[fi]]
            assert got == want, (got, want)


def test_run_blender_lscm_unwrap_tube_optional():
    """真实 Blender LSCM 重摊：有 Blender 才跑（无则静默跳过）。"""
    try:
        from infrastructure.registry import blender_path
        blender = blender_path.find()
    except Exception:
        blender = None
    if not blender:
        return
    nt, ny = 12, 5
    V, F = _tube(nt=nt, ny=ny, tilt=0.0, y0=0.0, dy=0.25, zshift=0.0)   # 直圆管：LSCM 应展成矩形长条（斜管会陷局部极小，不作钉桩）
    verts, faces, vmap = SS.build_local_mesh(V, F, list(range(len(F))))
    counts, edges, bnd = SS.edge_info(faces)
    loops = sorted(SS.boundary_loops(verts, bnd), key=lambda l: np.mean(verts[l][:, 1]))
    coefs, _ = SS.fit_axis_centerline(verts, axis=1, plane=(0, 2))
    th = SS.axis_theta_fn(verts, coefs, axis=1, plane=(0, 2))
    seams, path = SS.tube_seam(verts, faces, loops[0], loops[1], th, math.pi, edges=edges)
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "unwrapped.obj")
        SS.run_blender_lscm_unwrap(verts, faces, seams, out, method="ANGLE_BASED", margin=0.002, blender=blender)
        assert os.path.getsize(out) > 0
        V2, VT2, F2, FT2 = core.load_obj(out)
        assert len(F2) == len(faces)
        assert len(VT2) >= nt
        # 展开后必须是矩形长条：12 边形周长 3.106 / 高 1.0 → 归一化后 u:v ≈ 0.322:1
        verts_uv = VT2
        u_s, v_s = float(np.ptp(verts_uv[:, 0])), float(np.ptp(verts_uv[:, 1]))
        assert abs(u_s / v_s - 0.322) < 0.04, (u_s, v_s)
        # LSCM 在这根可展圆管上不应出现折叠
        for f, ft in zip(F2, FT2):
            if len(f) < 3:
                continue
            p = VT2[list(ft[:3])]
            area2 = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1])
            assert abs(area2) > 1e-12


def _expect_error(fn, exc):
    try:
        fn()
    except exc:
        return
    raise AssertionError("expected parameter error")


def test_semantic_seam_param_modes_and_bind_legacy():
    V, F = _tube(nt=8, ny=4)
    ids = list(range(len(F)))
    kw = dict(theta0=math.pi, axis=1, plane=(0, 2), radius_mode="median", nb=4, scale=2.0)
    a = SS.cylinder_strip_uv(V, F, ids, **kw)
    b = SS.cylinder_strip_uv(V, F, ids, params=kw)
    c = SS.cylinder_strip_uv(V, F, ids, *kw.values())
    d = SS.cylinder_strip_uv(V, F, ids, math.pi, 1, (0, 2), "median", 4, 2.0)
    assert a == b == c == d
    assert SS.normalize_cylinder_strip_uv_params()["nb"] == 12
    for bad, exc in ((lambda: SS.cylinder_strip_uv(V, F, ids, bogus=1), TypeError),
                     (lambda: SS.cylinder_strip_uv(V, F, ids, params={"bogus": 1}), ValueError),
                     (lambda: SS.cylinder_strip_uv(V, F, ids, 1.0, theta0=2.0), TypeError),
                     (lambda: SS.cylinder_strip_uv(V, F, ids, 1, 2, 3, 4, 5, 6, 7), TypeError)):
        _expect_error(bad, exc)

    calls = []

    def fake_argv(blender, *args, **kwargs):
        calls.append((blender, args, kwargs))
        return ["BLENDER"] + list(args)

    def fake_capture(cmd, timeout=None):
        calls.append((list(cmd), timeout))
        with open(cmd[3], "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with tempfile.TemporaryDirectory() as td:
        blender = os.path.join(td, "blender")
        open(blender, "w", encoding="utf-8").close()
        out = os.path.join(td, "out.obj")
        kw2 = dict(method="MINIMUM_STRETCH", margin=0.01, blender=blender,
                   pack=False, pack_rotate=False, timeout=12)
        verts = V.tolist()
        faces = F
        seams = [(0, 1)]
        with patch.object(SS, "blender_argv", fake_argv), patch.object(SS, "run_capture", fake_capture):
            a2 = SS.run_blender_lscm_unwrap(verts, faces, seams, out, **kw2)
            b2 = SS.run_blender_lscm_unwrap(verts, faces, seams, out, params=kw2)
            c2 = SS.run_blender_lscm_unwrap(verts, faces, seams, out, *kw2.values())
        assert a2 == b2 == c2 == out
        assert len(calls) == 6
        assert calls[0][0] == calls[2][0] == calls[4][0]
        assert calls[0][1][2:] == calls[2][1][2:] == calls[4][1][2:]
        assert calls[0][2] == calls[2][2] == calls[4][2]
        assert calls[1][0][3:] == calls[3][0][3:] == calls[5][0][3:]
        assert calls[1][1] == calls[3][1] == calls[5][1] == 12
        assert SS.normalize_run_blender_lscm_unwrap_params()["method"] == "ANGLE_BASED"
        for bad, exc in ((lambda: SS.run_blender_lscm_unwrap(verts, faces, seams, out, bogus=1), TypeError),
                         (lambda: SS.run_blender_lscm_unwrap(verts, faces, seams, out, params={"bogus": 1}), ValueError),
                         (lambda: SS.run_blender_lscm_unwrap(verts, faces, seams, out, "m", method="x"), TypeError),
                         (lambda: SS.run_blender_lscm_unwrap(verts, faces, seams, out, 1, 2, 3, 4, 5, 6, 7), TypeError)):
            _expect_error(bad, exc)
