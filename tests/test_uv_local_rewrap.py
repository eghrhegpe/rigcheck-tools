# -*- coding: utf-8 -*-
"""test_uv_local_rewrap.py — 局部重展编排钉桩（xatlas 子网格 + 健康面保留）。"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_local_rewrap as lr


def _mesh():
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 4], [1, 2, 5], [0, 4, 3], [1, 5, 4]], int)
    UV = np.array([[[0.0, 0.0], [0.5, 0.0], [0.5, 0.5]],
                   [[0.5, 0.0], [1.0, 0.0], [1.0, 0.5]],
                   [[0.0, 1.0], [0.5, 1.0], [0.0, 0.5]],
                   [[0.5, 1.0], [1.0, 1.0], [1.0, 0.5]]], float)
    return V, F, UV


def t_healthy_kept_defect_rewrapped():
    V, F, UV = _mesh()
    defect = [2]   # 单面缺陷：xatlas 候选保向且不增加探针缺陷 → 应接受
    out = lr.rewrap_local(V, F, UV, defect, density_match=True)
    UV_new = out["UV"]
    # 健康面 0,1,3 原样保留
    assert np.allclose(UV_new[0], UV[0])
    assert np.allclose(UV_new[1], UV[1])
    assert np.allclose(UV_new[3], UV[3])
    # 缺陷面新 UV 有限
    assert np.isfinite(UV_new[defect]).all()
    assert out["decisions"]["rewrapped_faces"] == defect
    np.testing.assert_allclose(lr._uv_area(UV_new[defect]).sum(),
                               lr._uv_area(UV[defect]).sum())


def t_empty_defect_keeps_original():
    V, F, UV = _mesh()
    out = lr.rewrap_local(V, F, UV, [], density_match=True)
    assert np.allclose(out["UV"], UV)


def t_reject_orientation_regression_falls_back():
    V, F, UV = _mesh()
    defect = [0, 1]   # 原 UV 为正向面；镜像候选会让它们翻面 → 必须回退

    class _FakeXatlas:
        @staticmethod
        def parametrize(Vsub, Fsub):
            uvs = np.stack([-Vsub[:, 0].astype(float), Vsub[:, 1].astype(float)], axis=1)
            vm = np.arange(len(Vsub), dtype=np.int32)
            return vm, Fsub, uvs

    saved = sys.modules.get("xatlas")
    sys.modules["xatlas"] = _FakeXatlas
    try:
        out = lr.rewrap_local(V, F, UV, defect, density_match=True)
    finally:
        if saved is None:
            sys.modules.pop("xatlas", None)
        else:
            sys.modules["xatlas"] = saved
    assert np.allclose(out["UV"], UV), "保向守卫拒绝时应完整回退原 UV"
    assert out["decisions"].get("rejected") is True
    assert out["decisions"]["rewrapped_faces"] == []


def t_reject_defect_regression_falls_back():
    V, F, UV = _mesh()
    defect = [0]   # 正向面故意缩成 0.1x → 保向但造成畸变缺陷上升，必须回退

    class _FakeShrink:
        @staticmethod
        def parametrize(Vsub, Fsub):
            uvs = Vsub[:, :2].astype(float) * 0.1
            vm = np.arange(len(Vsub), dtype=np.int32)
            return vm, Fsub, uvs

    saved = sys.modules.get("xatlas")
    sys.modules["xatlas"] = _FakeShrink
    try:
        out = lr.rewrap_local(V, F, UV, defect, density_match=False)
    finally:
        if saved is None:
            sys.modules.pop("xatlas", None)
        else:
            sys.modules["xatlas"] = saved
    assert np.allclose(out["UV"], UV), "缺陷回归守卫拒绝时应完整回退原 UV"
    assert out["decisions"].get("rejected") is True
    assert out["decisions"]["reject_reason"] == "defect_regression"
    assert out["decisions"]["rewrapped_faces"] == []


def t_split_atlas_vertices_keep_distinct_face_corners():
    from tools.uv.uv_injectivity import audit_faces

    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                  [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]])
    original = V[F][:, :, :2].copy()
    vmapping = np.array([0, 1, 2, 0, 2, 3])
    indices = np.array([[0, 1, 2], [3, 4, 5]])
    atlas = np.array([[0, 0], [1, 0], [0, 1], [3, 0], [3, 2], [1, 0]], float)
    fake = SimpleNamespace(parametrize=lambda *_: (vmapping, indices, atlas))

    with patch.dict(sys.modules, xatlas=fake):
        out = lr.rewrap_local(V, F, original, [0, 1], density_match=False, validate=False)
        scaled = lr.rewrap_local(V, F, original, [0, 1], density_match=True, validate=False)
    np.testing.assert_array_equal(out["UV"][:2], atlas[indices])
    np.testing.assert_array_equal(out["UV"][2], original[2])
    np.testing.assert_array_equal(scaled["UV"][2], original[2])
    np.testing.assert_allclose(lr._uv_area(scaled["UV"][:2]).sum(),
                               lr._uv_area(original[:2]).sum())
    info = audit_faces(V, out["UV"].reshape(-1, 2), F, np.arange(9).reshape(-1, 3),
                       faces=[0, 1], include_pairs=False)
    assert info["canonical_flipped_faces"] == info["overlap_pairs"] == 0


def t_invalid_corner_output_keeps_original_uv():
    V, F, original = _mesh()
    # Defect faces are adjacent, but their order is observable and cannot be guessed.
    defect = [2, 3]
    used = np.unique(F[defect])
    remapped = np.searchsorted(used, F[defect])
    vmapping = np.arange(len(used))
    atlas = np.arange(len(used) * 2, dtype=float).reshape(-1, 2)
    bad_index = remapped.copy()
    bad_index[0, 0] = -1
    bad_atlas = atlas.copy()
    bad_atlas[remapped[0, 0], 0] = np.nan
    for indices, uvs, error in (
        (remapped[::-1], atlas, "match"),
        (bad_index, atlas, "range"),
        (remapped, bad_atlas, "finite"),
    ):
        fake = SimpleNamespace(parametrize=lambda *_: (vmapping, indices, uvs))
        with patch.dict(sys.modules, xatlas=fake):
            result = lr.rewrap_local(V, F, original, defect)
        np.testing.assert_array_equal(result["UV"], original)
        assert result["decisions"]["rewrapped_faces"] == []
        assert result["decisions"]["failed"] == defect
        assert error in result["decisions"]["error"]



def t_option_contract_rejects_unknown_and_positional():
    V, F, UV = _mesh()
    out = lr.rewrap_local(V, F, UV, [], engine="xatlas", density_match=True, validate=True)
    assert out["decisions"]["engine"] == "xatlas"
    raised = False
    try:
        lr.rewrap_local(V, F, UV, [], "xatlas", True, True)
    except TypeError:
        raised = True
    assert raised
    for fn, args in ((lr.rewrap_local, (V, F, UV, [])),
                     (lr.rewrap_local_checked, (V, UV.reshape(-1, 2), F, F))):
        raised = False
        try:
            fn(*args, unknown_option=True)
        except TypeError:
            raised = True
        assert raised


def main():
    t_healthy_kept_defect_rewrapped()
    print("PASS t_healthy_kept_defect_rewrapped")
    t_empty_defect_keeps_original()
    print("PASS t_empty_defect_keeps_original")
    t_reject_orientation_regression_falls_back()
    print("PASS t_reject_orientation_regression_falls_back")
    t_reject_defect_regression_falls_back()
    print("PASS t_reject_defect_regression_falls_back")
    t_split_atlas_vertices_keep_distinct_face_corners()
    print("PASS t_split_atlas_vertices_keep_distinct_face_corners")
    t_invalid_corner_output_keeps_original_uv()
    print("PASS t_invalid_corner_output_keeps_original_uv")
    t_option_contract_rejects_unknown_and_positional()
    print("PASS t_option_contract_rejects_unknown_and_positional")
    print("7/7 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
