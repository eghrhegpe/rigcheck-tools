# -*- coding: utf-8 -*-
"""test_weight_shell_envelope.py — 壳分类包络公共后端的纯函数契约。

钉住四件事：100% 加权、top-k 归一、左右侧不串权、壳分类不把裙摆/头壳混为 default。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.weight import weight_shell_envelope as se  # noqa: E402


def _scene():
    # 身高 1.6m，Z 向上；两腿、两臂、头、裙摆各一个连通壳
    verts, faces = [], []

    def add_box(x0, x1, y0, y1, z0, z1, n=4):
        base = len(verts)
        for zi in range(n + 1):
            z = z0 + (z1 - z0) * zi / n
            for i, (x, y) in enumerate(((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
                verts.append((x, y, z))
        for zi in range(n):
            a = base + zi * 4
            b = a + 4
            faces.append((a, a + 1, b, b + 1))
            faces.append((a + 1, a + 2, b + 1, b + 2))
            faces.append((a + 2, a + 3, b + 2, b + 3))
            faces.append((a + 3, a, b + 3, b))

    add_box(0.03, 0.10, -0.03, 0.03, 0.02, 0.80)    # 左腿
    add_box(-0.10, -0.03, -0.03, 0.03, 0.02, 0.80)  # 右腿
    add_box(0.18, 0.58, -0.02, 0.02, 1.08, 1.22)    # 左臂
    add_box(-0.58, -0.18, -0.02, 0.02, 1.08, 1.22)  # 右臂
    add_box(-0.07, 0.07, -0.07, 0.07, 1.30, 1.60, 3)  # 头
    add_box(-0.22, 0.22, -0.14, 0.14, 0.45, 0.86, 3)  # 裙摆
    edges = []
    for f in faces:
        for i in range(len(f)):
            edges.append((f[i], f[(i + 1) % len(f)]))
    bones = [
        ("DEF-spine", (0, 0, 0.85), (0, 0, 1.05)),
        ("DEF-spine.006", (0, 0, 1.30), (0, 0, 1.58)),
        ("DEF-pelvis.L", (0.06, 0, 0.83), (0.06, 0, 0.76)),
        ("DEF-pelvis.R", (-0.06, 0, 0.83), (-0.06, 0, 0.76)),
        ("DEF-thigh.L", (0.07, 0, 0.78), (0.07, 0, 0.42)),
        ("DEF-shin.L", (0.07, 0, 0.42), (0.07, 0, 0.05)),
        ("DEF-thigh.R", (-0.07, 0, 0.78), (-0.07, 0, 0.42)),
        ("DEF-shin.R", (-0.07, 0, 0.42), (-0.07, 0, 0.05)),
        ("DEF-shoulder.L", (0.08, 0, 1.15), (0.18, 0, 1.15)),
        ("DEF-upper_arm.L", (0.18, 0, 1.15), (0.40, 0, 1.15)),
        ("DEF-forearm.L", (0.40, 0, 1.15), (0.58, 0, 1.15)),
        ("DEF-shoulder.R", (-0.08, 0, 1.15), (-0.18, 0, 1.15)),
        ("DEF-upper_arm.R", (-0.18, 0, 1.15), (-0.40, 0, 1.15)),
        ("DEF-forearm.R", (-0.40, 0, 1.15), (-0.58, 0, 1.15)),
        ("DEF-breast.L", (0.05, -0.08, 1.10), (0.05, -0.14, 1.10)),  # 应永不为权
    ]
    return np.array(verts, float), np.array(edges, int), bones


def test_envelope_coverage_top4_and_normalized():
    co, edges, bones = _scene()
    W, st = se.solve_shell_envelope(co, edges, bones, smooth_iters=4, max_inf=4)
    assert W.shape == (len(co), len(bones))
    assert st["envelope"]["weighted_frac"] == 1.0
    assert st["envelope"]["max_influences"] <= 4
    s = W.sum(1)
    assert np.all(s > 0)
    assert np.max(np.abs(s - 1.0)) < 1e-4
    bn = [b[0] for b in bones]
    assert np.all(W[:, bn.index("DEF-breast.L")] == 0)


def test_envelope_left_right_isolated():
    co, edges, bones = _scene()
    W, _ = se.solve_shell_envelope(co, edges, bones, smooth_iters=4, max_inf=4)
    bn = [b[0] for b in bones]
    # 腿与手臂分开取区域：大裙摆壳横跨左右，相邻平滑会把腿权重扩散到对侧边缘（预期行为）
    leg_l = (co[:, 0] > 0.02) & (co[:, 0] < 0.15) & (co[:, 2] < 0.42)
    leg_r = (co[:, 0] < -0.02) & (co[:, 0] > -0.15) & (co[:, 2] < 0.42)
    arm_l = (co[:, 0] > 0.18) & (co[:, 2] > 1.0)
    arm_r = (co[:, 0] < -0.18) & (co[:, 2] > 1.0)
    assert W[leg_l, bn.index("DEF-thigh.L")].sum() > W[leg_r, bn.index("DEF-thigh.L")].sum()
    assert W[leg_l, bn.index("DEF-shin.L")].sum() > W[leg_r, bn.index("DEF-shin.L")].sum()
    assert W[leg_r, bn.index("DEF-thigh.R")].sum() > W[leg_l, bn.index("DEF-thigh.R")].sum()
    assert W[leg_r, bn.index("DEF-shin.R")].sum() > W[leg_l, bn.index("DEF-shin.R")].sum()
    assert W[arm_l, bn.index("DEF-upper_arm.L")].sum() > 0
    assert W[arm_r, bn.index("DEF-upper_arm.L")].sum() == 0
    assert W[arm_r, bn.index("DEF-upper_arm.R")].sum() > 0
    assert W[arm_l, bn.index("DEF-upper_arm.R")].sum() == 0
    for n in ("DEF-shin.L", "DEF-upper_arm.L"):
        assert W[leg_r | arm_r, bn.index(n)].sum() == 0


def test_shell_classification_head_and_skirt():
    co, edges, _ = _scene()
    roots, vcls = se.classify_shells(co, edges, 0.0, 0.02, 1.58)
    z = co[:, 2]
    assert np.all(vcls[z > 1.35] == 1)       # 头壳 → head_hair
    skirt = (z > 0.50) & (z < 0.80) & (np.abs(co[:, 0]) > 0.12)
    assert np.all(vcls[skirt] == 3)          # 裙摆 → lower_skirt
    arm = (np.abs(co[:, 0]) > 0.30) & (z > 1.05) & (z < 1.25)
    assert np.all(vcls[arm] == 2)            # 手臂 → arm_accessory


def test_envelope_deterministic():
    co, edges, bones = _scene()
    W1, _ = se.solve_shell_envelope(co, edges, bones, smooth_iters=3, max_inf=4)
    W2, _ = se.solve_shell_envelope(co, edges, bones, smooth_iters=3, max_inf=4)
    assert np.array_equal(W1, W2)


def test_tall_main_shell_not_misclassified_as_head_hair():
    """莲 v3 回归：从腰到顶的单一主壳不能被 zmax>0.83H 误判成头壳。

    误判会让 arm 骨在 c[1] 类权重被清零，动态姿态下袖子不动、手壳飞走。
    """
    co = np.array([
        [-0.05, 0.0, 0.42], [0.05, 0.0, 0.42],
        [-0.05, 0.0, 1.55], [0.05, 0.0, 1.55],
    ], float)
    edges = np.array([[0, 1], [1, 3], [3, 2], [2, 0]])
    _roots, vcls = se.classify_shells(co, edges, 0.0, 0.02, 1.58)
    assert np.all(vcls == 0), vcls



def test_v3_real_main_shell_fixture_not_head_hair():
    """真实资产回归：莲 v3 e4 主壳（3577 顶点）不能整壳判成 head_hair。

    Fixture 来自 `rigcheck-assets/永不枯萎的世界与终焉之花-莲/.work/s3_round4/exp_bind_v3/v3_baseline.blend`
    的最大连通壳。旧规则只看 `zmax > 0.83H` 时，该壳 zmin=0.438H、zmax=0.935H 会被误判为
    head_hair，导致袖骨权重清零、手壳飞走；本测试钉住 `zmin > 0.52H` 的共现条件。
    """
    fx = Path(__file__).resolve().parent / "fixtures" / "v3_main_shell.npz"
    data = np.load(fx)
    co = data["co"].astype(float)
    edges = data["edges"].astype(int)
    roots, vcls = se.classify_shells(co, edges, float(data["cx"]), float(data["zmin"]), float(data["H"]))
    assert len(np.unique(roots)) == 1
    assert np.all(vcls == 0), f"v3 主壳被误分类: classes={np.unique(vcls).tolist()}"

def test_multipart_envelope_is_invariant_to_disconnected_shell_packaging():
    """Split hands, legs, head and skirt must use the character frame, not their own bounds."""
    from core.topo import components

    xyz, edges, old_bones = _scene()
    # Rotate the bone layout only by translation/scale, preserving the documented Z-up/X-side frame.
    for scale, offset in [(1., (0., 0., 0.)), (.64, (.14, -.09, .25)), (1.7, (-.31, .24, -.2))]:
        co = scale * xyz + offset
        bones = [(n, scale * np.asarray(h) + offset, scale * np.asarray(t) + offset)
                 for n, h, t in old_bones]
        full, whole = se.solve_shell_envelope(co, edges, bones, smooth_iters=3)
        labels, _ = components(len(co), edges)
        rows = np.asarray(labels)
        parts = [np.flatnonzero(rows == label) for label in np.unique(rows)]
        # The packed fixture has no co-located vertices across shells. A match means we
        # used the same frame without introducing inter-object edges or transfers.
        frame = se.envelope_frame(np.concatenate([co[p] for p in parts]))
        assert frame == se.envelope_frame(co)
        wrong_frame_reproduced = 0
        for p in parts:
            lookup = np.full(len(co), -1)
            lookup[p] = np.arange(len(p))
            sub_edges = lookup[edges]
            sub_edges = sub_edges[np.all(sub_edges >= 0, axis=1)]
            wrong, _ = se.solve_shell_envelope(co[p], sub_edges, bones, smooth_iters=3)
            wrong_frame_reproduced += int(not np.allclose(wrong, full[p], atol=1e-6))
            sub, info = se.solve_shell_envelope(co[p], sub_edges, bones, smooth_iters=3, frame=frame)
            assert info["height"] == whole["height"]
            assert np.allclose(sub, full[p], atol=1e-6)
        assert wrong_frame_reproduced >= 3


def test_shared_envelope_frame_does_not_stitch_independent_objects():
    """Sampling one common frame must not cause snapping weights across object boundaries."""
    co, edges, bones = _scene()
    frame = se.envelope_frame(co)
    separate_a, _ = se.solve_shell_envelope(co, edges, bones, smooth_iters=3, frame=frame)
    touching = co[:4].copy()
    # A tiny separate part can share locations but must never mutate another part's result.
    se.solve_shell_envelope(touching, np.array([[0, 1], [1, 2], [2, 3]]), bones, frame=frame)
    separate_b, _ = se.solve_shell_envelope(co, edges, bones, smooth_iters=3, frame=frame)
    assert np.array_equal(separate_a, separate_b)


def test_rebind_envelope_adapter_shares_frame_but_keeps_mesh_calls():
    from types import SimpleNamespace
    from unittest.mock import patch

    from tools.weight import weight_rebind

    def mesh(name, xyz):
        return SimpleNamespace(name=name, matrix_world=np.eye(3),
                               data=SimpleNamespace(vertices=[SimpleNamespace(co=np.array(x)) for x in xyz]))

    a = mesh("left", [(3., 0., 1.), (4., 0., 1.2)])
    b = mesh("right", [(-4., 0., .1), (-3., 0., .2)])
    empty = mesh("empty", [])
    fake_bpy = SimpleNamespace(ops=SimpleNamespace(wm=SimpleNamespace(save_as_mainfile=lambda **_: None)))
    with patch.object(weight_rebind, "bpy", fake_bpy), patch.object(se, "apply_shell_envelope") as apply:
        got = weight_rebind.envelope({}, [a, empty, b], "unused.blend")
    assert list(got) == ["left", "right"]
    assert [c.args[1] for c in apply.call_args_list] == [a, b]
    assert [c.kwargs["frame"] for c in apply.call_args_list] == [se.envelope_frame([(3., 0., 1.), (4., 0., 1.2), (-4., 0., .1), (-3., 0., .2)])] * 2

