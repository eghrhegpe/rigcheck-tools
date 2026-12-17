# -*- coding: utf-8 -*-
"""cloth_bake_cluster / cloth_bake_layers 共用：簇拟合骨与逐帧关键帧烘焙。"""
from __future__ import annotations


def bone_from_cluster(idx, REST):
    """>=3 个顶点按主轴拟合一段骨；点太少返回 None。返回 (head, tail)。"""
    if len(idx) < 3:
        return None
    import numpy as np
    pts = REST[idx]
    c = pts.mean(0)
    Q = pts - c
    w_, V_ = np.linalg.eigh(Q.T @ Q)
    a = V_[:, int(np.argmax(w_))]
    ln = max(float(np.sqrt(max(w_.max(), 1e-8)) * 2.0), 0.008)
    return c - a * ln / 2, c + a * ln / 2


def bake_fit_frames(arm, sc, names, FITT, RESTM, frames):
    """把每帧每骨刚体拟合 (R,t) 写回姿态骨 matrix 并插入 location/quaternion 关键帧。"""
    from mathutils import Matrix
    import bpy
    for nm in names:
        arm.pose.bones[nm].rotation_mode = "QUATERNION"
    for f in range(1, frames + 1):
        sc.frame_set(f)
        for j, nm in enumerate(names):
            R, t = FITT[f][j]
            M = Matrix(([R[0][0], R[0][1], R[0][2], t[0]],
                        [R[1][0], R[1][1], R[1][2], t[1]],
                        [R[2][0], R[2][1], R[2][2], t[2]], [0, 0, 0, 1]))
            pb = arm.pose.bones[nm]
            pb.matrix = M @ RESTM[nm]
            pb.keyframe_insert("location", frame=f)
            pb.keyframe_insert("rotation_quaternion", frame=f)
        bpy.context.view_layer.update()
