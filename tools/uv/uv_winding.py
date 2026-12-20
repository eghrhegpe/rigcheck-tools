# -*- coding: utf-8 -*-
"""uv_winding.py — 按存储法线校准面绕序（PMX/外部导出 OBJ 常见绕序不统一）。

只改面角点顺序（F 与 FT 同步反转，保持每个 3D 顶点的 UV 不变），不改 UV 坐标；
用于在进入 uv_policy 前把“绕序反了”与“UV 局部翻面”区分开。不声称能修复有意镜面
复用产生的局部负面积（那属于对应关系分类）。
"""
from __future__ import annotations
import collections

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


def _normal_dots(V, F, face_normal, tol):
    """几何法线与参考法线的点积及退化掩码（normal_agreement/calibrate 共用）。"""
    g = face_geometric_normals(V, F)
    fn = np.asarray(face_normal, float)
    if fn.ndim == 1:
        fn = np.tile(fn, (len(F), 1))
    dot = np.einsum("ij,ij->i", g, fn[:len(F)])
    lg = np.linalg.norm(g, axis=1); ln = np.linalg.norm(fn[:len(F)], axis=1)
    deg = (lg <= tol) | (ln <= tol)
    return dot, deg


def normal_agreement(V, F, face_normal, tol=1e-12):
    """返回 (agree, disagree, degenerate) 计数：几何法线与给定向量的点积符号。"""
    dot, deg = _normal_dots(V, F, face_normal, tol)
    agree = int(((dot > 0) & ~deg).sum()); disagree = int(((dot < 0) & ~deg).sum())
    return agree, disagree, int(deg.sum())


def calibrate_winding_to_normals(V, F, FT, face_normal, tol=1e-12):
    """把与存储法线方向相反的面反向（F/FT 同步反转），返回 (F2, FT2, log)。

    face_normal: (N,3) 每面参考法线（常见取三个顶点法线均值）。
    """
    dot, deg = _normal_dots(V, F, face_normal, tol)
    bad = set(int(i) for i in np.where((dot < 0) & ~deg)[0])
    F2 = np.array([list(row)[::-1] if i in bad else list(row) for i, row in enumerate(F)], dtype=object)
    FT2 = np.array([list(row)[::-1] if i in bad else list(row) for i, row in enumerate(FT)], dtype=object)
    log = dict(faces=int(len(F)), reversed=int(len(bad)), already_agree=int(((dot > 0) & ~deg).sum()),
               degenerate=int(deg.sum()))
    return F2, FT2, log


def _face_uv_area(VT, F, FT):
    VT = np.asarray(VT, float)
    out = np.zeros(len(F), float)
    for fi in range(len(F)):
        ft = [int(x) for x in FT[fi]]
        if len(ft) < 3:
            continue
        p = VT[ft]
        a = 0.0
        for k in range(1, len(ft) - 1):
            a += 0.5 * float((p[k, 0] - p[0, 0]) * (p[k + 1, 1] - p[0, 1]) -
                             (p[k, 1] - p[0, 1]) * (p[k + 1, 0] - p[0, 0]))
        out[fi] = a
    return out


_MeshSnapshot = collections.namedtuple('_MeshSnapshot', 'V VT F FT')


def _max_abs_diff(a, b):
    return float(np.max(np.abs(a - b))) if len(a) else 0.0


def _compare_face_lists(Fa, FTa, Fb, FTb):
    same_f = True; same_t = True
    for i in range(len(Fa)):
        fa = [int(x) for x in Fa[i]]; fb = [int(x) for x in Fb[i]]
        ta = [int(x) for x in FTa[i]]; tb = [int(x) for x in FTb[i]]
        if fa != fb:
            same_f = False
        if ta != tb:
            same_t = False
        if not same_f and not same_t:
            break
    return bool(same_f), bool(same_t)


def _parse_mesh_pair(args, opts):
    face_normal = opts.pop('face_normal', None)
    if opts:
        raise TypeError('roundtrip_compare_meshes() unexpected keyword(s): %s' % ', '.join(sorted(opts)))
    if len(args) == 2 and all(isinstance(x, _MeshSnapshot) for x in args):
        return args[0], args[1], face_normal
    if len(args) == 8:
        return _MeshSnapshot(*args[:4]), _MeshSnapshot(*args[4:]), face_normal
    raise TypeError('roundtrip_compare_meshes() expects 8 mesh arrays or 2 _MeshSnapshot values')


def roundtrip_compare_meshes(*args, **opts):
    """比较同一网格的两份表示（直接解析数组 vs OBJ 导出回读）。

    兼容调用：`roundtrip_compare_meshes(Va, VTa, Fa, FTa, Vb, VTb, Fb, FTb,
    face_normal=None)`；也支持把两份数组打包为 `_MeshSnapshot` 传入。
    返回结构化事实：顶点/UV 最大绝对差、面角索引是否逐面一致、有向 UV 面积差、
    存储法线与几何法线一致/相反数（若给 face_normal），不替调用方判“谁对”。
    """
    a, b, face_normal = _parse_mesh_pair(args, opts)
    Va = np.asarray(a.V, float); VTa = np.asarray(a.VT, float)
    Vb = np.asarray(b.V, float); VTb = np.asarray(b.VT, float)
    Fa, FTa, Fb, FTb = a.F, a.FT, b.F, b.FT
    out = dict(n_faces_a=int(len(Fa)), n_faces_b=int(len(Fb)),
               n_verts_a=int(len(Va)), n_verts_b=int(len(Vb)),
               n_vt_a=int(len(VTa)), n_vt_b=int(len(VTb)),
               vertex_max_abs_diff=None, uv_max_abs_diff=None,
               faces_identical=False, corner_uv_identical=False,
               signed_uv_area_max_abs_diff=None)
    if len(Va) == len(Vb):
        out["vertex_max_abs_diff"] = _max_abs_diff(Va, Vb)
    if len(VTa) == len(VTb):
        out["uv_max_abs_diff"] = _max_abs_diff(VTa, VTb)
    if len(Fa) == len(Fb):
        same_f, same_t = _compare_face_lists(Fa, FTa, Fb, FTb)
        out["faces_identical"] = same_f
        out["corner_uv_identical"] = same_t
        if len(VTa) == len(VTb):
            aa = _face_uv_area(VTa, Fa, FTa); ab = _face_uv_area(VTb, Fb, FTb)
            out["signed_uv_area_max_abs_diff"] = _max_abs_diff(aa, ab)
    if face_normal is not None and len(Fa) == len(Fb):
        ag, dis, deg = normal_agreement(Va, Fa, face_normal)
        out["normal_agree"] = ag; out["normal_disagree"] = dis; out["normal_degenerate"] = deg
    return out
