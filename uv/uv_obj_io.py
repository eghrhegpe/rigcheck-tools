# -*- coding: utf-8 -*-
"""uv_obj_io.py — UV 侧 OBJ 读取 adapter 的唯一真源（L0；解析仍只走 core.mesh_io）。

`uv/` 历史上有 8 个同名入口（load_obj/read_obj/read_obj_uv）和 4 套返回契约。
本模块集中放置所有契约转换；原模块保留同名 alias，调用方无需改签名，新代码只需
从本模块选契约，不新增手写 v/vt/f 行解析器。

契约一览（全部由 `core.mesh_io.load_obj_uv_tri` / `load_obj_vt` 单次解析派生）：
- contract_tri_corners(path)   → (V float ndarray, VT float ndarray, F list[list[(vi0, ti0|-1)]])
                                 三角化；0-based；缺 vt 记 -1。           [uv_chart_shape.load_obj]
- contract_tri_1based(path)    → (V float ndarray, VT float ndarray, F list[(vs, ts)])
                                 三角化；v/vt 1-based；缺 vt 记 0。         [uv_regen/uv_swap_core.read_obj]
- contract_tri_arrays(path)    → (V ndarray, F int ndarray, UV_index int ndarray, VT ndarray)
                                 三角化；F/UV_index 0-based 面角索引；缺 vt 记 -1。 [uv_seam_metrics.load_obj]
- contract_poly_corners(path)  → (vs list, vts list, F list[list[(vi0, ti0|-1)]])
                                 保留多边形角序；0-based；缺 vt 记 -1。    [uv_from_2kpbr.load_obj]
- contract_poly_arrays(path)   → (V ndarray, VT ndarray, F object ndarray, FT object ndarray)
                                 保留多边形角序；0-based；缺 vt 记 -1。    [uv_semantic_core.load_obj]
- contract_uv_corners(path)    → (V ndarray, F int ndarray, UV_corner (nf,3,2) ndarray)
                                 三角化；0-based；缺 vt 的角点记 (nan, nan)。[uv_transfer_surface.read_obj_uv]
- contract_vt_polygons(path)   → (vts list, faces list[list[int]])
                                 只取有 vt 的角；多边形 vt 索引 0-based。 [uv_atlas_match.read_obj_uv]
"""
from __future__ import annotations

import numpy as np


def _tri_raw(path, projection=False):
    from core.mesh_io import load_obj_uv_tri
    return load_obj_uv_tri(path, projection=projection)


def _poly_raw(path):
    from core.mesh_io import load_obj_vt
    return load_obj_vt(path)


def contract_tri_corners(path):
    """(V, VT, F)：三角化，F 每角为 (vi0, ti0|-1)。"""
    vs, vts, tris = _tri_raw(path)
    F = [[(vi - 1, ti - 1 if ti is not None else -1) for vi, ti in zip(fv, ft)]
         for fv, ft in tris]
    return np.array(vs, float), np.array(vts, float), F


def contract_tri_1based(path):
    """(V, VT, F)：三角化，F 为 [(vs 1-based, ts 1-based|0)]。"""
    vs, vts, tris = _tri_raw(path)
    F = [(fv, [ti if ti is not None else 0 for ti in ft]) for fv, ft in tris]
    return np.array(vs, float), np.array(vts, float), F


def contract_tri_arrays(path):
    """(V, F, UV_index, VT)：三角化，F/UV_index 为 0-based 面角索引，缺 vt 记 -1。"""
    vs, vts, tris = _tri_raw(path)
    F = [[vi - 1 for vi in fv] for fv, _ft in tris]
    UV = [[(ti - 1 if ti is not None else -1) for ti in ft] for _fv, ft in tris]
    return np.array(vs, float), np.array(F, int), np.array(UV, int), np.array(vts, float)


def contract_poly_corners(path):
    """(vs list, vts list, F)：保留原多边形角序，F 每角为 (vi0, ti0|-1)。"""
    vs, vts, faces = _poly_raw(path)
    F = [[(vi - 1, ti - 1 if ti is not None else -1) for vi, ti in zip(fv, ft)]
         for fv, ft in faces]
    return vs, vts, F


def contract_poly_arrays(path):
    """(V, VT, F, FT)：保留原多边形角序，F/FT 为 object ndarray，0-based，缺 vt 记 -1。"""
    verts, vts, faces = _poly_raw(path)
    V = np.array(verts, dtype=float) if verts else np.empty((0, 3), dtype=float)
    VT = np.array(vts, dtype=float) if vts else np.empty((0, 2), dtype=float)
    F = (np.array([[int(vi) - 1 for vi in fv] for fv, _ft in faces], dtype=object)
         if faces else np.empty((0,), dtype=object))
    FT = (np.array([[(int(ti) - 1 if ti is not None else -1) for ti in ft]
                    for _fv, ft in faces], dtype=object)
          if faces else np.empty((0,), dtype=object))
    return V, VT, F, FT


def contract_uv_corners(path):
    """(V, F, UV_corner)：三角化，0-based；UV_corner (nf,3,2)，缺 vt 记 NaN。

    projection=True：严格校验 v/vt 索引（0 / 越界 / 向前引用非法抛 ObjUVIndexError）。
    """
    vs, vts, tris = _tri_raw(path, projection=True)
    V = np.array(vs, float)
    VT = np.array(vts, float)
    F = np.array([[vi - 1 for vi in fv] for fv, _ft in tris], int)
    UV = np.full((len(F), 3, 2), np.nan, float)
    for fi, (_fv, ft) in enumerate(tris):
        for ki, ti in enumerate(ft):
            if ti is not None:
                UV[fi, ki] = VT[ti - 1]
    return V, F, UV


def contract_vt_polygons(path):
    """(vts list, faces)：只取带 vt 的角，多边形 vt 索引 0-based，少于 3 角跳过。"""
    _verts, vts, faces = _poly_raw(path)
    out = []
    for _fv, ft in faces:
        idx = [ti - 1 for ti in ft if ti is not None]
        if len(idx) >= 3:
            out.append(idx)
    return list(vts), out