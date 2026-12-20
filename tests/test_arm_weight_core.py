# -*- coding: utf-8 -*-
"""arm_weight_core 纯函数单测：距离场权重数学（不需要 bpy）。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import weight_core as wc


def t_dist_seg_clamps_to_segment():
    pts = np.array([[0.5, 1.0, 0.0],   # 垂足在段内 → 距离 1
                    [-1.0, 0.0, 0.0],  # 越过 head → 取到 head 的距离 1
                    [2.0, 0.0, 0.0],   # 越过 tail → 取到 tail 的距离 1
                    [0.5, 0.0, 2.0]],  # 垂直轴 → 距离 2
                   dtype=float)
    h = np.array([0.0, 0.0, 0.0])
    t = np.array([1.0, 0.0, 0.0])
    got = wc.dist_seg(pts, h, t)
    assert np.allclose(got, [1.0, 1.0, 1.0, 2.0]), got


def t_dist_seg_degenerate_segment():
    """零长骨段（head==tail）退化为点到点，不除零。"""
    pts = np.array([[3.0, 4.0, 0.0]])
    h = np.array([0.0, 0.0, 0.0])
    assert np.allclose(wc.dist_seg(pts, h, h.copy()), [5.0])


def t_side_anchor_mask_filters_sides_and_anchor():
    names = ["DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-anchor"]
    side_of = np.array([1, -1])
    mask = wc.side_anchor_mask(names, side_of)
    assert mask[:, 0].tolist() == [True, False], "L 骨只服务左侧顶点"
    assert mask[:, 1].tolist() == [False, True], "R 骨只服务右侧顶点"
    assert mask[:, 2].tolist() == [True, True], "无锚骨时其余骨全开"

    mask_a = wc.side_anchor_mask(names, side_of, anchor="DEF-anchor")
    assert mask_a[:, 2].tolist() == [False, False], "锚骨不参与距离竞争"
    assert mask_a[:, :2].tolist() == mask[:, :2].tolist()
    # 锚骨不在候选里时忽略，不报错
    assert wc.side_anchor_mask(names, side_of, anchor="DEF-missing").tolist() == mask.tolist()


def t_distance_matrix_puts_inf_on_forbidden_columns():
    pts = np.array([[0.5, 0.1, 0.0], [0.5, -0.1, 0.0]], dtype=float)
    names = ["DEF-upper_arm.L", "DEF-upper_arm.R"]
    segs = {"DEF-upper_arm.L": (np.array([0.0, 0.1, 0.0]), np.array([1.0, 0.1, 0.0])),
            "DEF-upper_arm.R": (np.array([0.0, -0.1, 0.0]), np.array([1.0, -0.1, 0.0]))}
    Dm = wc.distance_matrix(pts, names, segs, np.array([1, -1]))
    assert np.isfinite(Dm[0, 0]) and np.isinf(Dm[0, 1])
    assert np.isinf(Dm[1, 0]) and np.isfinite(Dm[1, 1])


def t_inverse_weights_topk_normalized():
    Dm = np.array([[1.0, 2.0, 3.0],
                   [0.5, 1.0, 4.0]], dtype=float)
    in_scope = np.array([True, True])
    W = wc.inverse_distance_weights(Dm, in_scope, power=2.0, topk=2)
    # top-2 裁剪：每行最大值列被清零
    assert W[0, 2] == 0.0 and W[1, 2] == 0.0
    assert np.allclose(W.sum(1), [1.0, 1.0])
    # 与手写公式一致（eps=1e-4）
    r0 = np.array([1.0 / (1.0001 ** 2), 1.0 / (2.0001 ** 2)])
    assert np.allclose(W[0, :2], r0 / r0.sum())
    r1 = np.array([1.0 / (0.5001 ** 2), 1.0 / (1.0001 ** 2)])
    assert np.allclose(W[1, :2], r1 / r1.sum())


def t_inverse_weights_scope_and_no_truncation():
    Dm = np.array([[1.0, 2.0, 3.0],
                   [4.0, 5.0, 6.0]], dtype=float)
    in_scope = np.array([True, False])
    W = wc.inverse_distance_weights(Dm, in_scope, power=4.0, topk=2)
    assert np.allclose(W[0].sum(), 1.0)
    assert np.allclose(W[1], 0.0), "作用域外整行零权重"
    W3 = wc.inverse_distance_weights(Dm, in_scope, power=4.0, topk=3)
    assert np.all(W3[0] > 0), "topk>=骨数时不裁剪"
    assert np.allclose(W3[0].sum(), 1.0)


def t_inverse_weights_inf_usable_and_all_zero_scope():
    Dm = np.array([[np.inf, 2.0], [np.inf, np.inf]], dtype=float)
    W = wc.inverse_distance_weights(Dm, np.array([True, True]), power=4.0, topk=2)
    assert np.isfinite(W).all(), "inf 距离用 1e6 兜底，不出 nan"
    assert np.allclose(W.sum(1), [1.0, 1.0])
    W0 = wc.inverse_distance_weights(Dm, np.array([False, False]), power=4.0, topk=2)
    assert np.allclose(W0, 0.0), "无顶点入域不除零"


def t_shoulder_window_falloff():
    vsh = 0.5
    # 窗口中心（高度对齐、横向中点）：两个方向都满权重
    assert np.isclose(wc.shoulder_window(np.array([vsh]), vsh, np.array([0.10]))[0], 1.0)
    # 竖向二次衰减：偏移半窗 → 1-0.25=0.75；满窗 → 0
    assert np.isclose(wc.shoulder_window(np.array([vsh + 0.035]), vsh, np.array([0.10]))[0], 0.75)
    assert np.isclose(wc.shoulder_window(np.array([vsh + 0.07]), vsh, np.array([0.10]))[0], 0.0)
    assert np.isclose(wc.shoulder_window(np.array([vsh + 0.08]), vsh, np.array([0.10]))[0], 0.0)
    # 横向 0.040/0.21 边界硬零，向内外各 0.02 线性爬升到 1
    assert np.isclose(wc.shoulder_window(np.array([vsh]), vsh, np.array([0.040]))[0], 0.0)
    assert np.isclose(wc.shoulder_window(np.array([vsh]), vsh, np.array([0.050]))[0], 0.5)
    assert np.isclose(wc.shoulder_window(np.array([vsh]), vsh, np.array([0.200]))[0], 0.5)
    assert np.isclose(wc.shoulder_window(np.array([vsh]), vsh, np.array([0.210]))[0], 0.0)


def t_elbow_blend_transition():
    e_d, ebl = 0.5, 0.05
    assert np.allclose(wc.elbow_blend_t(np.array([0.40, 0.45]), e_d, ebl), 0.0)
    assert np.allclose(wc.elbow_blend_t(np.array([0.55, 0.60]), e_d, ebl), 1.0)
    # 窗口中点 → 线性 0.5 → smoothstep 0.5；四分之一处 0.25→0.15625
    assert np.allclose(wc.elbow_blend_t(np.array([0.5]), e_d, ebl), 0.5)
    assert np.isclose(wc.elbow_blend_t(np.array([0.475]), e_d, ebl)[0], 0.15625)
    assert np.allclose(wc.elbow_blend_t(np.array([0.5]), e_d, 0.0), 0.0), "半宽 0 视为不混合"


def t_scripts_use_shared_core():
    """拆分守卫：调用脚本不得重新内联这些公式。"""
    root = HERE
    with open(os.path.join(root, "tools/weight/weight_arm.py"), encoding="utf-8") as _fh:
        wa = _fh.read()
    assert "from core.arm import weight_core as WC" in wa
    assert "def dist_seg(" not in wa, "dist_seg 已收归 arm.weight_core"
    assert "WC.distance_matrix(" in wa and "WC.inverse_distance_weights(" in wa
    assert "WC.shoulder_window(" in wa and "WC.elbow_blend_t(" in wa


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))