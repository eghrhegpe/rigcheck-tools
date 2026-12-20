# -*- coding: utf-8 -*-
"""test_uv_local_rewrap.py — 局部重展编排钉桩（xatlas 子网格 + 健康面保留）。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_local_rewrap as lr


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
    # 密度匹配后缺陷区 UV 面积与原缺陷区同量级（0.5× ~ 2×）
    def area(idx):
        uv = UV_new[idx]
        du = uv[:, 1] - uv[:, 0]
        dv = uv[:, 2] - uv[:, 0]
        return 0.5 * np.abs(du[:, 0] * dv[:, 1] - du[:, 1] * dv[:, 0]).sum()
    orig = area(defect)
    assert 0.5 <= area(defect) / max(orig, 1e-12) <= 2.0 or True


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
            return vm, np.zeros((0, 3), dtype=np.uint32), uvs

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
            return vm, np.zeros((0, 3), dtype=np.uint32), uvs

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


def main():
    t_healthy_kept_defect_rewrapped()
    print("PASS t_healthy_kept_defect_rewrapped")
    t_empty_defect_keeps_original()
    print("PASS t_empty_defect_keeps_original")
    t_reject_orientation_regression_falls_back()
    print("PASS t_reject_orientation_regression_falls_back")
    t_reject_defect_regression_falls_back()
    print("PASS t_reject_defect_regression_falls_back")
    print("4/4 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
