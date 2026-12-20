# -*- coding: utf-8 -*-
"""通用姿态原语：世界轴摆骨与约束静音账本（L0，仅依赖 stdlib + 延迟 bpy）。

原来在 pose/pose_util.py；多个领域（bind/hair/mesh/part/rig/seam/weight）
都在用它，却反向依赖 pose 包。这里是唯一实现，pose.pose_util 只做兼容转发。
"""
import math

SAVED = {}

# 世界轴 → 3×3 旋转轴向量（摆骨语义按**世界**轴算，换哪根骨意思都一样）
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


def world_basis(pb, axis, deg):
    """把「世界轴 R(axis,deg)」换算成该骨的 matrix_basis 欧拉（前提：父级仍在 rest）。"""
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