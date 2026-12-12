# -*- coding: utf-8 -*-
"""pose_util.py — 摆骨之前先「静音约束」，否则 rigify 上摆了个寂寞

**这是 2026-12-07 的一次真假绿**：`pose_shot` / `pose_sweep` 都是直接改
`arm.pose.bones[x].rotation_euler` 来摆姿。但 rigify 生成的 `DEF-*` 骨上挂着
`COPY_TRANSFORMS`（source=骨架自身），约束每帧把 pose 覆盖回原样，于是：

  - `pose_shot` 渲 4 个状态，画面**一动不动** → 被读成「手臂没有权重」；
  - `pose_sweep` 扫 49 格全是 `1.00×` → 被读成「这个 rig 扛得住动作」。

两次读数都是错的：把该骨的约束静音后，`DEF-upper_arm.L` 转 20° 位移 26.7mm /
4,596 个顶点。**不是骨头死了，是测法被约束吃了。**

用法（每个进程内记账，测完必须还原）：

    import pose_util
    pose_util.mute(pb)        # 进测前
    ... 摆姿 / 渲染 / 量读数 ...
    pose_util.unmute_all()    # 出测后（`clear()` 里调一次就够）

只静音传进来的那根骨；父骨上的约束不动（父骨被驱动不影响子骨**局部**旋转的增量）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import math

SAVED = {}

# 世界轴 → 3×3 旋转轴向量（摆骨语义按**世界**轴算，换哪根骨意思都一样）
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


def world_basis(pb, axis, deg):
    """把「世界轴 R(axis,deg)」换算成该骨的 matrix_basis 欧拉（前提：父级仍在 rest）。

    为什么需要：直接改 `rotation_euler[0/1/2]` 绕的是**骨局部**轴。对垂下来的手臂，
    局部 X 是「前后摆」而正交正面相机几乎看不出轮廓变化——`papers/pose_proof.py`
    第一版九张图清一色「手臂朝下」就是栽在这。pose_proof 用世界轴后
    `upper_arm.L:Y:-90` 才是真侧举（质心 420mm+，局部 X 只有 78mm）。
    """
    from mathutils import Matrix, Vector
    ax = AXES[str(axis).lower()] if isinstance(axis, str) else Vector(axis)
    R = Matrix.Rotation(math.radians(float(deg)), 3, ax)
    M = pb.bone.matrix_local.to_3x3()
    return (M.inverted() @ R @ M).to_euler("XYZ")


def set_world(pb, axis, deg):
    """按世界轴摆一根骨（rotation_mode=XYZ + 换算欧拉）。"""
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = world_basis(pb, axis, deg)
    return pb


def mute(pb):
    """静音该 pose bone 的全部约束，首次调用时记下原始 mute 状态。返回静音个数。"""
    key = id(pb)
    if key not in SAVED:
        SAVED[key] = (pb, [(c, c.mute) for c in getattr(pb, "constraints", [])])
    n = 0
    for c in getattr(pb, "constraints", []):
        c.mute = True
        n += 1
    return n


def unmute_all():
    """还原所有被静音的约束（幂等）。返回还原个数。"""
    n = 0
    for pb, items in SAVED.values():
        for c, m0 in items:
            c.mute = m0
            n += 1
    SAVED.clear()
    return n


def muted_bones():
    """当前被静音的骨名（按名排序，方便打印）。"""
    return sorted(getattr(pb, "name", "?") for pb, _ in SAVED.values())
