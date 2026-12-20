# -*- coding: utf-8 -*-
"""hand_curl.py — 指骨屈曲原语：mesh_si 与 hand_pose 共用的单一实现。"""
import math

import numpy as np

PALM_N = np.array([0.325, -0.463, 0.824])       # 手部 PCA 最小特征向量（掌面法线）


def curl_bone(pb, deg, palm_n=PALM_N):
    """绕「骨向量 × 掌面法线」屈曲 deg 度（基空间轴换算）。"""
    from mathutils import Matrix, Vector
    bd = np.array(pb.bone.tail_local, float) - np.array(pb.bone.head_local, float)
    bd /= np.linalg.norm(bd) + 1e-12
    ax = np.cross(bd, np.asarray(palm_n, float))
    ax /= np.linalg.norm(ax) + 1e-12
    pb.rotation_mode = "QUATERNION"
    pb.matrix_basis = Matrix.Rotation(math.radians(deg), 4,
                                     pb.bone.matrix_local.to_3x3().inverted()
                                     @ Vector(ax.tolist()))