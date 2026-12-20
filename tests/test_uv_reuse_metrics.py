# -*- coding: utf-8 -*-
"""test_uv_reuse_metrics.py — 原贴图复用率 / 接缝破坏率读数钉桩（纯 numpy + trimesh）。

桩：
  1) 高低同拓扑、UV 一致 → 面复用率 1.0，texel 有效命中高；
  2) 低模 UV 整体平移 0.3 → 一致面接近 0；
  3) 双 chart 平面：中间一条源缝在粗低模上仍应判为保留缝；
  4) 低模两侧 UV 并成连续 → 源缝判破坏；
  5) 新图集（atlas_new）→ preserved/destroyed 为 N/A。
"""
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_reuse_metrics as rm
from tools.uv import uv_transfer_surface as tr


def _plane():
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0],
                  [0, 2, 0], [1, 2, 0], [2, 2, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                  [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7]], int)
    UVv = V[:, :2] / 2.0
    UV = UVv[F]
    return V, F, UV, UVv


def _two_chart():
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4]], int)
    UV = 0.25 * V[F, :2]
    UV[2:, :, 0] += 0.25
    return V, F, UV


def t_reuse_full_when_identical():
    V, F, UV, UVv = _plane()
    rep = rm.face_reuse(V, F, UV, V, F, UV, alpha_texel=1.0, res=512)
    assert rep["face_reuse_frac"] == 1.0, rep["face_reuse_frac"]
    assert rep["area_weighted_reuse"] == 1.0
    assert rep["uncovered"] == 0


def t_reuse_near_zero_when_shifted():
    V, F, UV, UVv = _plane()
    shifted = (UVv[F] + 0.3) % 1.0
    rep = rm.face_reuse(V, F, UV, V, F, shifted, alpha_texel=1.0, res=512)
    assert rep["face_reuse_frac"] < 0.05, rep["face_reuse_frac"]


def t_seam_preserved_on_coarse_mesh():
    V, F, UV = _two_chart()
    rep = rm.seam_breakage(V, F, UV, V, F, UV, uv_sep=0.02)
    assert rep["source_seams"] >= 1
    assert rep["preserved_frac"] > 0.5
    assert rep["destroyed_frac"] < 0.5


def t_seam_destroyed_when_continuous():
    V, F, UV = _two_chart()
    # 同一几何的连续 UV，两侧图岛已连在一起。
    flat = 0.1 * V[F, :2] + 0.1
    rep = rm.seam_breakage(V, F, UV, V, F, flat, uv_sep=0.02)
    assert rep["destroyed"] >= 1, rep
    assert rep["preserved"] == 0


def t_seam_na_for_new_atlas():
    V, F, UV = _two_chart()
    rep = rm.seam_breakage(V, F, UV, V, F, UV, atlas_new=True)
    assert rep["preserved"] is None and rep["destroyed"] is None
    assert rep["added_frac"] is not None



def t_added_seam_uses_low_vertex_coords():
    """新增缝判定必须用低模自己的顶点坐标：低模仅重排顶点编号时，同几何同缝
    不应因为拿高模同号顶点坐标而误报新增缝（曾误用 Vh_w[a]/Vh_w[b]）。"""
    V, F, UV = _two_chart()
    # 低模同几何同拓扑但顶点重排：把低模 seam 端点 1,2,4,5 重排到别的编号
    perm = np.array([1, 4, 5, 2, 3, 0], int)
    inv = np.argsort(perm)
    Vl = V[perm]
    Fl = inv[F]
    # 原坐标 UV 按新顶点重排（保持与 _two_chart 相同的 chart 划分）
    UVl = UV.copy()   # 只重排 3D 顶点，不合并缝两侧的面角 UV。
    rep_fixed = rm.seam_breakage(V, F, UV, Vl, Fl, UVl, uv_sep=0.02)
    assert rep_fixed["added_seams"] == 0, rep_fixed
    assert rep_fixed["preserved_frac"] > 0.5, rep_fixed


def t_continuous_uv_not_seam_at_different_texel_densities():
    V, F, UV = _two_chart()
    for scale in (0.1, 0.5, 2.0):
        low_uv = scale * V[F, :2] + 0.1
        rep = rm.seam_breakage(V, F, UV, V, F, low_uv)
        assert rep["source_seams"] > 0
        assert rep["destroyed"] == rep["source_seams"], rep
        assert rep["preserved"] == rep["unmatched"] == 0, rep


def t_uncovered_or_nonfinite_seam_is_unmatched():
    V, F, UV = _two_chart()
    for low_v, low_uv in ((V + [0, 0, 5], UV),
                          (V, np.full_like(UV, np.nan))):
        rep = rm.seam_breakage(V, F, UV, low_v, F, low_uv)
        assert rep["source_seams"] > 0
        assert rep["unmatched"] == rep["source_seams"], rep
        assert rep["preserved"] == rep["destroyed"] == 0, rep


def t_face_reuse_weights_the_low_surface():
    F = np.array([[0, 1, 2], [3, 4, 5]])
    low = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                    [2, 0, 0], [4, 0, 0], [2, 2, 0]], float)
    high = low[::-1].copy()   # 高模编号空间不同，面面积顺序恰好相反。
    uv = 0.1 * low[F, :2]
    changed = uv.copy()
    changed[1] += 0.1
    correspondences = dict(high_uvc=uv, uncovered=np.zeros((2, 3), bool),
                           cross_chart_faces=np.zeros(2, bool))
    rep = rm.face_reuse(high, F, uv, low, F, changed, transfer=correspondences)
    assert rep["face_reuse_frac"] == 0.5, rep
    np.testing.assert_allclose(rep["area_weighted_reuse"], 0.2)


def t_empty_low_faces_keep_empty_reuse_report():
    V, F, UV, _ = _plane()
    uv = np.empty((0, 3, 2))
    transfer = dict(high_uvc=uv, uncovered=np.empty((0, 3), bool),
                    cross_chart_faces=np.empty(0, bool))
    for faces in ([], np.array([], dtype=int), F[:0]):
        for precomputed in (transfer, None):
            rep = rm.face_reuse(V, F, UV, V, faces, uv, transfer=precomputed)
            assert rep["consistent"].shape == (0,) and rep["consistent"].dtype == bool
            assert rep["faces"] == rep["uncovered"] == rep["cross_chart_faces"] == 0, rep
            assert rep["face_reuse_frac"] == rep["area_weighted_reuse"] == 0.0, rep
            assert rep["dev_texel_mean"] is rep["dev_texel_median"] is rep["dev_texel_p95"] is None, rep
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "vertices-only.obj"
        target.write_text("v 0 0 0\n", encoding="utf-8")
        empty = rm.face_reuse(V, F, UV, *tr.read_obj_uv(target))
    assert empty["faces"] == 0 and empty["dev_texel_p95"] is None, empty


def t_texel_reuse_skips_nonfinite_faces_on_either_input():
    _, F, UV, _ = _plane()
    good = rm.texel_reuse(F[:1], UV[:1], F[:1], UV[:1], res=32)
    for invalid in (np.nan, np.inf, -np.inf):
        bad = UV[:2].copy()
        bad[1, 0, 0] = invalid
        assert rm.texel_reuse(F[:2], bad, F[:2], bad, res=32) == good


def _same(a, b):
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return (isinstance(a, np.ndarray) and isinstance(b, np.ndarray)
                and a.shape == b.shape and a.dtype == b.dtype
                and np.array_equal(a, b, equal_nan=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, float) and np.isnan(a) and np.isnan(b):
        return True
    return a == b


def _expect_param_error(fn):
    try:
        fn()
    except (TypeError, ValueError):
        return
    raise AssertionError("expected parameter error")


def t_reuse_param_modes_and_bind_legacy():
    V, F, UV, UVv = _plane()
    shift = (UVv[F] + 0.3) % 1.0
    kw = dict(alpha_texel=2.0, res=64, bbox_diag=2.5, transfer=None)
    a = rm.face_reuse(V, F, UV, V, F, shift, **kw)
    b = rm.face_reuse(V, F, UV, V, F, shift, params=kw)
    c = rm.face_reuse(V, F, UV, V, F, shift, *kw.values())
    d = rm.face_reuse(V, F, UV, V, F, shift, 2.0, 64, bbox_diag=2.5)
    assert _same(a, b) and _same(a, c) and _same(a, d)
    assert rm.normalize_face_reuse_params() == rm._FACE_REUSE_DEFAULTS
    for bad in (lambda: rm.face_reuse(V, F, UV, V, F, UV, bogus=1),
                lambda: rm.face_reuse(V, F, UV, V, F, UV, params={"bogus": 1}),
                lambda: rm.face_reuse(V, F, UV, V, F, UV, 1.0, alpha_texel=2.0),
                lambda: rm.face_reuse(V, F, UV, V, F, UV, 1, 2, 3, 4, 5)):
        _expect_param_error(bad)

    V2, F2, UV2 = _two_chart()
    kw2 = dict(bbox_diag=2.0, uv_sep=0.1, threed=0.2, atlas_new=False)
    a2 = rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, **kw2)
    b2 = rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, params=kw2)
    c2 = rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, *kw2.values())
    d2 = rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, 2.0, uv_sep=0.1, threed=0.2)
    assert _same(a2, b2) and _same(a2, c2) and _same(a2, d2)
    assert rm.normalize_seam_breakage_params() == rm._SEAM_BREAKAGE_DEFAULTS
    for bad in (lambda: rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, bogus=1),
                lambda: rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, params={"bogus": 1}),
                lambda: rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, 2.0, 0.1, uv_sep=0.2),
                lambda: rm.seam_breakage(V2, F2, UV2, V2, F2, UV2, 1, 2, 3, 4, 5)):
        _expect_param_error(bad)


def main():
    t_reuse_full_when_identical()
    print("PASS t_reuse_full_when_identical")
    t_reuse_near_zero_when_shifted()
    print("PASS t_reuse_near_zero_when_shifted")
    t_seam_preserved_on_coarse_mesh()
    print("PASS t_seam_preserved_on_coarse_mesh")
    t_seam_destroyed_when_continuous()
    print("PASS t_seam_destroyed_when_continuous")
    t_seam_na_for_new_atlas()
    print("PASS t_seam_na_for_new_atlas")
    t_added_seam_uses_low_vertex_coords()
    print("PASS t_added_seam_uses_low_vertex_coords")
    t_continuous_uv_not_seam_at_different_texel_densities()
    print("PASS t_continuous_uv_not_seam_at_different_texel_densities")
    t_uncovered_or_nonfinite_seam_is_unmatched()
    print("PASS t_uncovered_or_nonfinite_seam_is_unmatched")
    t_face_reuse_weights_the_low_surface()
    print("PASS t_face_reuse_weights_the_low_surface")
    t_texel_reuse_skips_nonfinite_faces_on_either_input()
    print("PASS t_texel_reuse_skips_nonfinite_faces_on_either_input")
    t_empty_low_faces_keep_empty_reuse_report()
    print("PASS t_empty_low_faces_keep_empty_reuse_report")
    t_reuse_param_modes_and_bind_legacy()
    print("PASS t_reuse_param_modes_and_bind_legacy")
    print("12/12 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
