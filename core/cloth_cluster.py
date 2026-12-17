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



def seg_dist(p, h, t):
    """点到线段距离。"""
    import numpy as np
    ax = t - h
    u = max(0.0, min(1.0, float(np.dot(p - h, ax)) / max(float(ax @ ax), 1e-12)))
    return float(np.linalg.norm(p - (h + ax * u)))


def inverse_dist_weights(p, names, segs, max_infl):
    """按到骨段距离平方反比取 top-k 权重并归一。"""
    import numpy as np
    ds = sorted(((seg_dist(p, np.array(h), np.array(t)), nm)
                 for nm, (h, t) in zip(names, segs)))[:max_infl]
    w = np.array([1.0 / max(d * d, 1e-8) for d, _n in ds])
    w /= w.sum()
    return [(nm, float(ww)) for (_d, nm), ww in zip(ds, w)]


def fit_rigid(p, s, w):
    """加权 Kabsch 刚体拟合，返回 (R, t)。"""
    import numpy as np
    ww = w / w.sum()
    cp = (p * ww[:, None]).sum(0)
    csx = (s * ww[:, None]).sum(0)
    H = ((p - cp) * ww[:, None]).T @ (s - csx)
    U, _sv, Vt = np.linalg.svd(H)
    dd = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1.0, 1.0, dd]) @ U.T
    return R, csx - R @ cp


def solve_rigid_fit(Wd, Pf, REST, names):
    """逐骨按权重阈值筛点并做刚体拟合，返回与 names 对齐的 [(R,t)]。"""
    import numpy as np
    out = []
    for j, _nm in enumerate(names):
        w = Wd[:, j]
        sel = w > 1e-4
        if sel.sum() < 5:
            out.append((np.eye(3), np.zeros(3)))
            continue
        out.append(fit_rigid(REST[sel], Pf[sel], w[sel]))
    return out
