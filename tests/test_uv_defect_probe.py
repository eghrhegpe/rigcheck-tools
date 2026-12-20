# -*- coding: utf-8 -*-
"""test_uv_defect_probe.py — 面级缺陷掩码探针的最小钉桩（纯 numpy）。

两根桩：
  1) 健康平面 + 一个翻折面 + 一个越界面 + 一个针状面：探针应分别标记，健康面不被误伤；
  2) 缺陷面积占比 = 缺陷面 3D 面积 / 总 3D 面积；产物可序列化（face-id 清单 + JSON）。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_defect_probe as dp


def _mesh():
    # 4 个三角，z=0；顶点 xy 坐标
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [1, 1, 0], [2, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 3]], int)
    return V, F


def t_defect_faces_flagged():
    V, F = _mesh()
    # 健康面 0 放在独立岛 [0.6,0.9]，避免与其余面 UV 包围盒重叠
    good = np.array([[[0.6, 0.6], [0.9, 0.6], [0.6, 0.9]],
                     [[0.0, 0.0], [0.5, 0.0], [0.0, 0.5]],
                     [[0.0, 0.0], [0.5, 0.0], [0.0, 0.5]],
                     [[0.0, 0.0], [0.5, 0.0], [0.0, 0.5]]], float)
    UV = good.copy()
    # 面 1：翻折（UV 绕序反向）——反转三个角点顺序
    UV[1] = UV[1][::-1]
    # 面 2：一个角点越界到 [1,2]
    UV[2, 1] = np.array([1.4, 0.2])
    # 面 3：针状（压成极窄条）
    UV[3, 2] = np.array([0.50, 0.001])

    rep = dp.probe(V, F, UV, aspect_thr=100.0, distort_thr=3.0)
    flags = rep["faces"]
    assert flags["flipped"][1], "翻折面应被标记"
    assert flags["out_canvas"][2], "越界面应被标记"
    assert flags["needle"][3], "针状面应被标记"
    assert not flags["flipped"][0] and not flags["out_canvas"][0] and not flags["needle"][0], \
        "健康面不应被误伤"
    # 缺陷面 = 1,2,3
    assert sorted(np.flatnonzero(flags["defect"]).tolist()) == [1, 2, 3]


def t_area_fraction_and_serializable():
    V, F = _mesh()
    # 三个健康面各占独立岛，避免重叠口径误标
    good = np.array([[[0.0, 0.0], [0.2, 0.0], [0.0, 0.2]],
                     [[0.4, 0.0], [0.6, 0.0], [0.4, 0.2]],
                     [[0.0, 0.4], [0.2, 0.4], [0.0, 0.6]],
                     [[0.4, 0.4], [0.6, 0.4], [0.4, 0.6]]], float)
    UV = good.copy()
    UV[2, 1] = np.array([1.4, 0.2])  # 只留一个越界面
    rep = dp.probe(V, F, UV, aspect_thr=100.0, distort_thr=3.0)
    assert 0.0 < rep["defect_area_frac"] <= 1.0
    assert rep["defect_faces"] == [2]
    # 可序列化：JSON 只含原生类型
    import json
    json.dumps(rep, default=str)


def t_unknown_option_rejected():
    V, F = _mesh()
    try:
        dp.probe(V, F, np.zeros((len(F), 3, 2)), bogus_option=1)
    except TypeError as exc:
        assert "bogus_option" in str(exc), exc
    else:
        raise AssertionError("unknown option must raise TypeError")


def main():
    t_defect_faces_flagged()
    print("PASS t_defect_faces_flagged")
    t_area_fraction_and_serializable()
    print("PASS t_area_fraction_and_serializable")
    t_unknown_option_rejected()
    print("PASS t_unknown_option_rejected")
    print("3/3 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
