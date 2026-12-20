# -*- coding: utf-8 -*-
"""OBJ UV 解析与逐面采样收敛的特征测试。

钉住：
  1) core.mesh_io.load_obj_uv_tri 是唯一解析/三角化/负索引归一入口；
  2) uv_regen / uv_swap_core / uv_seam_metrics / uv_chart_shape 的包装契约
     （1-based vs 0-based、缺 vt 的 0 / -1 / None）保持不变，且四边形不再被静默丢弃；
  3) uv_swap_core 的光栅化 + 双线性采样 helper 的坐标/夹紧/退化行为。
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from core.mesh_io import load_obj_uv_tri
from tools.uv import uv_chart_shape as CS
from tools.uv import uv_regen as R
from tools.uv import uv_seam_metrics as M
from tools.uv import uv_swap_core as SW
from tools.uv import uv_transfer_surface as TS

OBJ_TEXT = """# quad + negative indices + missing vt
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
f 1/1 2/2 3/3 4/4
f -4/-4 -2/-2 -1/-1
f 1//1 2//1 3//1
"""


def _tmp_obj(td):
    p = os.path.join(td, "mixed.obj")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(OBJ_TEXT)
    return p


def test_canonical_parser_triangulates_and_normalizes_negative():
    with tempfile.TemporaryDirectory() as td:
        V, VT, F = load_obj_uv_tri(_tmp_obj(td))
    assert len(V) == 4 and len(VT) == 4
    # quad -> 2 tris; negative tri -> 1; missing vt tri -> 1
    assert len(F) == 4, F
    assert F[0] == ([1, 2, 3], [1, 2, 3])
    assert F[1] == ([1, 3, 4], [1, 3, 4])
    assert F[2] == ([1, 3, 4], [1, 3, 4]), "负索引按读取行时的计数归一"
    assert F[3] == ([1, 2, 3], [None, None, None]), "缺 vt 在单源用 None"


def test_wrappers_keep_contracts_and_keep_quads():
    with tempfile.TemporaryDirectory() as td:
        p = _tmp_obj(td)
        Vr, VTr, Fr = R.read_obj(p)
        Vs, VTs, Fs = SW.read_obj(p)
        Pm, Fm, UVm, VTm = M.load_obj(p)
        Vc, VTc, Fc = CS.load_obj(p)
    assert Vr.shape == (4, 3) and VTr.shape == (4, 2) and len(Fr) == 4
    assert Fr[0] == ([1, 2, 3], [1, 2, 3]) and Fr[3][1] == [0, 0, 0]
    assert Vs.shape == (4, 3) and VTs.shape == (4, 2) and len(Fs) == 4
    assert Fs[1] == ([1, 3, 4], [1, 3, 4]) and Fs[3][1] == [0, 0, 0]
    assert Pm.shape == (4, 3) and VTm.shape == (4, 2) and Fm.shape == (4, 3)
    assert UVm.shape == (4, 3) and Fm[0].tolist() == [0, 1, 2]
    assert UVm[2].tolist() == [0, 2, 3]
    assert UVm[3].tolist() == [-1, -1, -1], "uv_seam_metrics 缺 vt 用 -1"
    assert len(Fc) == 4 and Fc[0] == [(0, 0), (1, 1), (2, 2)]
    assert Fc[1] == [(0, 0), (2, 2), (3, 3)]
    assert Fc[3] == [(0, -1), (1, -1), (2, -1)]


def test_projection_reader_keeps_fans_relative_faces_and_missing_uv():
    prefix = OBJ_TEXT.split("f ", 1)[0]
    text = (prefix + "vn deliberately unused\n"
            "f -4/5/unused -3/-4 -2/-3 -1/-2\n"
            "f 1//unused 2/2 3\n"
            "v 9 9 9\nvt 0.25 0.75\n")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "forward.obj")
        with open(path, "w", encoding="utf-8") as fp:
            fp.write(text)
        v, faces, uv = TS.read_obj_uv(path)
    assert v.shape == (5, 3)
    assert faces.tolist() == [[0, 1, 2], [0, 2, 3], [0, 1, 2]]
    assert np.array_equal(uv[:2], [[[0.25, 0.75], [0, 0], [1, 0]],
                                 [[0.25, 0.75], [1, 0], [1, 1]]]), uv
    assert np.isnan(uv[2, [0, 2]]).all() and uv[2, 1].tolist() == [1, 0]


def test_projection_reader_rejects_explicit_zero_and_invalid_indices():
    prefix = OBJ_TEXT.split("f ", 1)[0]
    cases = (("0/1", "v", True), ("1/0", "vt", True),
             ("-5/1", "v", True), ("1/-5", "vt", True),
             ("5/1", "v", False), ("1/5", "vt", False))
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "invalid.obj")
        for corner, kind, append in cases:
            with open(path, "w", encoding="utf-8") as fp:
                fp.write(prefix + f"f {corner} 2/2 3/3\n")
                if append:
                    fp.write("v 9 9 9\nvt 0.25 0.75\n")
            try:
                TS.read_obj_uv(path)
            except ValueError as exc:
                assert f":10: {kind} index" in str(exc), exc
            else:
                raise AssertionError(f"accepted malformed {kind} corner {corner}")


def test_chart_shape_measure_accepts_quad_after_convergence():
    """旧 uv_chart_shape.load_obj 只收三角面，四边形 UV 岛会被读成 0 面并报错。"""
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "quad.obj")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
                     "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                     "f 1/1 2/2 3/3 4/4\n")
        r = CS.measure(p)
    assert r["charts"] == 1, r
    assert abs(r["fill_wmed"] - 1.0) < 1e-6, r
    assert abs(r["compactness_wmed"] - 0.785398) < 1e-3, r


def test_swap_verdict_density_sees_quad_faces():
    """uv_swap_core.read_obj 修掉丢四边形后，依赖它的 density_stats 不再漏 87% 面。"""
    from tools.uv import uv_verdict
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "quad.obj")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
                     "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                     "f 1/1 2/2 3/3 4/4\n")
        d = uv_verdict.density_stats(p, 1024)
    assert d["area3"] > 0.99 and d["flip"] == 0, d


def test_chart_shape_uses_welded_vertex_view_for_split_duplicate_vertices():
    """同坐标重复顶点（未焊导出）必须在 chart_shape 里焊回同一边界面口径。"""
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "dup.obj")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
                     "v 0 0 0\nv 1 1 0\n"
                     "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                     "f 1/1 2/2 3/3\n"
                     "f 5/1 6/3 4/4\n")
        r = CS.measure(p)
    assert r["charts"] == 1, r
    assert abs(r["fill_wmed"] - 1.0) < 1e-6, r
    assert abs(r["compactness_wmed"] - 0.785398) < 1e-3, r


def test_sampling_helpers_coordinates_clamp_and_degenerate():
    # 4x4 梯度：行 0 = v≈0；中心采样应对应 4 个中心像素平均
    img = np.arange(16, dtype=np.float32).reshape(4, 4)[..., None] * np.ones((1, 1, 3), np.float32)
    got = SW._bilinear_uv(img, 0.5, 0.5)
    exp = img[1:3, 1:3].mean(axis=(0, 1))
    assert np.allclose(got, exp, atol=1e-6), (got, exp)
    # 越界坐标夹紧到边界像素，不产生 NaN / 越界索引
    assert np.allclose(SW._bilinear_uv(img, -1.0, -1.0), img[0, 0], atol=1e-6)
    assert np.allclose(SW._bilinear_uv(img, 2.0, 2.0), img[3, 3], atol=1e-6)
    # _sample 标量接口与统一 helper 同源
    sc = SW._sample(img, (0.5, 0.5), 4, 4)
    assert np.allclose(sc, got, atol=1e-6), (sc, got)
    # 退化目标 UV 三角不产生光栅像素
    deg = np.array([[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]], float)
    assert SW._rasterize_uv_tri(deg, 64) is None
    tri = np.array([[0.05, 0.05], [0.45, 0.05], [0.05, 0.45]], float)
    gx, gy, l0, l1, l2, inside = SW._rasterize_uv_tri(tri, 64)
    assert inside.any() and np.allclose(l0 + l1 + l2, 1.0, atol=1e-6)
    # 重心映射与手算一致
    sx, sy = SW._barycentric_sample(tri, np.array([0.2]), np.array([0.3]), np.array([0.5]))
    exp_s = 0.2 * tri[0, 0] + 0.3 * tri[1, 0] + 0.5 * tri[2, 0]
    assert np.allclose(sx, [exp_s]) and np.allclose(sy, [0.2 * tri[0, 1] + 0.3 * tri[1, 1] + 0.5 * tri[2, 1]])


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
        print("PASS %s" % fn.__name__)
    print("%d/%d PASS" % (len(tests), len(tests)))


if __name__ == "__main__":
    raise SystemExit(main())
