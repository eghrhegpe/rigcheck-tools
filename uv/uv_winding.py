# -*- coding: utf-8 -*-
"""uv_winding.py — 按存储法线校准面绕序（PMX/外部导出 OBJ 常见绕序不统一）。

只改面角点顺序（F 与 FT 同步反转，保持每个 3D 顶点的 UV 不变），不改 UV 坐标；
用于在进入 uv_policy 前把“绕序反了”与“UV 局部翻面”区分开。不声称能修复有意镜面
复用产生的局部负面积（那属于对应关系分类）。
"""
from __future__ import annotations
import numpy as np


def face_geometric_normals(V, F):
    """(N,3) 面法线（多边形用 Newell 法，长度为 2×面积）。"""
    V = np.asarray(V, float)
    out = np.zeros((len(F), 3), float)
    for fi, f in enumerate(F):
        fv = [int(v) for v in f]
        if len(fv) < 3:
            continue
        p = V[fv]
        n = np.zeros(3, float)
        for k in range(len(fv)):
            a = p[k]; b = p[(k + 1) % len(fv)]
            n[0] += (a[1] - b[1]) * (a[2] + b[2])
            n[1] += (a[2] - b[2]) * (a[0] + b[0])
            n[2] += (a[0] - b[0]) * (a[1] + b[1])
        out[fi] = n
    return out


def normal_agreement(V, F, face_normal, tol=1e-12):
    """返回 (agree, disagree, degenerate) 计数：几何法线与给定向量的点积符号。"""
    g = face_geometric_normals(V, F)
    fn = np.asarray(face_normal, float)
    if fn.ndim == 1:
        fn = np.tile(fn, (len(F), 1))
    dot = np.einsum("ij,ij->i", g, fn[:len(F)])
    lg = np.linalg.norm(g, axis=1); ln = np.linalg.norm(fn[:len(F)], axis=1)
    deg = (lg <= tol) | (ln <= tol)
    agree = int(((dot > 0) & ~deg).sum()); disagree = int(((dot < 0) & ~deg).sum())
    return agree, disagree, int(deg.sum())


def calibrate_winding_to_normals(V, F, FT, face_normal, tol=1e-12):
    """把与存储法线方向相反的面反向（F/FT 同步反转），返回 (F2, FT2, log)。

    face_normal: (N,3) 每面参考法线（常见取三个顶点法线均值）。
    """
    g = face_geometric_normals(V, F)
    fn = np.asarray(face_normal, float)
    if fn.ndim == 1:
        fn = np.tile(fn, (len(F), 1))
    dot = np.einsum("ij,ij->i", g, fn[:len(F)])
    lg = np.linalg.norm(g, axis=1); ln = np.linalg.norm(fn[:len(F)], axis=1)
    deg = (lg <= tol) | (ln <= tol)
    bad = set(int(i) for i in np.where((dot < 0) & ~deg)[0])
    F2 = np.array([list(row)[::-1] if i in bad else list(row) for i, row in enumerate(F)], dtype=object)
    FT2 = np.array([list(row)[::-1] if i in bad else list(row) for i, row in enumerate(FT)], dtype=object)
    log = dict(faces=int(len(F)), reversed=int(len(bad)), already_agree=int(((dot > 0) & ~deg).sum()),
               degenerate=int(deg.sum()))
    return F2, FT2, log
