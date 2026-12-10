# -*- coding: utf-8 -*-
"""IK 姿态基元：把骨头旋到目标朝向、把骨头世界朝向写成给定四元数。

原先在 anim_ik_run.py 与 anim_ik_walk.py 各一份逐字相同的实现（约 24 行），
两文件靠人抄保持一致。此处为唯一实现，两脚本 import 复用。

依赖 bpy / mathutils，故 bpy 在函数内延迟导入——本模块在纯 numpy 环境 import 不报错。
"""


def aim(ao, name, target_dir, pivot=None):
    """把骨头当前朝向旋到 target_dir（世界系），绕自身 head 转。"""
    import bpy
    from mathutils import Matrix, Vector
    pb = ao.pose.bones[name]
    bpy.context.view_layer.update()
    M = ao.matrix_world @ pb.matrix
    h = M.to_translation()
    cur = (ao.matrix_world @ pb.tail) - h
    if cur.length < 1e-9:
        return
    q = cur.normalized().rotation_difference(Vector(target_dir).normalized())
    R = Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)
    pb.matrix = ao.matrix_world.inverted() @ (R @ M)
    bpy.context.view_layer.update()


def set_orientation(ao, name, rest_q):
    """把骨头世界朝向写成 rest_q（四元数），位置不动——用于脚掌压平。"""
    import bpy
    from mathutils import Matrix
    pb = ao.pose.bones[name]
    bpy.context.view_layer.update()
    M = ao.matrix_world @ pb.matrix
    h = M.to_translation()
    R = rest_q.to_matrix().to_4x4()
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ R)
    bpy.context.view_layer.update()


def bone_world_matrix(ao, name):
    """骨头在世界系的 4×4 姿态矩阵（`ao.matrix_world @ pose_bone.matrix`）。

    原先 `anim_ik_run.py` / `anim_ik_walk.py` 各一份 `wmat`，两处都用它取
    `.to_translation()` / `.to_quaternion()` 做骨点读数。
    **不做 `view_layer.update()`**：历史实现也没有，调用方自己按需刷。
    """
    return ao.matrix_world @ ao.pose.bones[name].matrix
