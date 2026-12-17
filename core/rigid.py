"""core/rigid.py — 世界空间骨骼矩阵与刚性预测/残差的共用实现。"""
from __future__ import annotations


def rest_matrices(rig, names=None):
    """rest 骨矩阵（世界空间，float64 ndarray）；names=None 取全部骨。"""
    import numpy as np
    if names is None:
        return {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    return {n: np.array(rig.matrix_world @ rig.data.bones[n].matrix_local) for n in names}


def rest_matrix(rig, name):
    """单骨 rest 世界矩阵。"""
    return rest_matrices(rig, (name,))[name]


def pose_matrices(rig, names=None):
    """当前姿态骨矩阵（世界空间，float64 ndarray）；names=None 取全部数据骨名。"""
    import numpy as np
    if names is None:
        names = [b.name for b in rig.data.bones]
    return {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}


def pose_matrix(rig, name):
    """单骨当前姿态世界矩阵。"""
    return pose_matrices(rig, (name,))[name]


def rigid_apply(delta, pts):
    """4x4 刚性 delta 作用于 (N,3) 点集。"""
    return (delta[:3, :3] @ pts.T).T + delta[:3, 3]


def residual_mm(observed, predicted):
    """逐点欧氏残差，单位 mm。"""
    import numpy as np
    return np.linalg.norm(observed - predicted, axis=1) * 1000.0
