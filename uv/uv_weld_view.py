# -*- coding: utf-8 -*-
"""uv_weld_view.py — 统一焊接拓扑视图（P0）。

把「同坐标重复顶点」按 round4（≈0.1mm 口径）虚拟焊接后，重建一套一致的
(Vw, VTw, Fw, FTw, groups) 供下游审计/分组/策略判定使用；UV 连续性按
「共享网格边 + 两端 UV 坐标一致」判岛（与 uv_peek rev5 同口径），只共享一个
顶点或独立壳 UV 坐标重合都不并岛。不改原文件、不移动 UV。

用法:
    python3 uv/uv_weld_view.py <asset.obj> [--json out.json]
"""
from __future__ import annotations
import argparse
import json
import os as _os
import sys as _sys
import numpy as np

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _R)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from proc_io import write_json  # noqa: E402


def weld_vertex_map(V, digits=4):
    """按坐标 round(digits) 合并重复顶点。返回 (remap ndarray, Vw unique ndarray, dup_pct)。"""
    V = np.asarray(V, float)
    if V.size == 0:
        return np.zeros(0, np.int64), np.zeros((0, 3), float), 0.0
    remap = np.zeros(len(V), np.int64)
    uniq = {}
    rows = []
    extra = 0
    for i, row in enumerate(V):
        if not np.all(np.isfinite(row)):
            # 非有限坐标各自独立，不参与焊接（由 facts 报 NaN/Inf）
            remap[i] = len(rows)
            rows.append(row.copy())
            extra += 1
            continue
        k = tuple(np.round(row, int(digits)).tolist())
        j = uniq.get(k)
        if j is None:
            j = len(rows); uniq[k] = j; rows.append(row.copy())
        remap[i] = j
    Vw = np.asarray(rows, float) if rows else np.zeros((0, 3), float)
    dup_pct = 0.0 if len(V) == 0 else 100.0 * (1.0 - float(len(rows)) / float(len(V)))
    return remap, Vw, dup_pct


def weld_topology_view(V, VT, F, FT, vertex_digits=4, uv_digits=4):
    """建立焊接后的统一拓扑视图。

    返回 dict:
      Vw, VTw, Fw, FTw : 焊接/角点压缩后的可审计数组（Vw 为唯一三维坐标；VTw 为唯一 UV 角点；
                          Fw 使用焊接顶点 id；FTw 使用压缩 UV 角点 id）
      remap_vertex     : 原 V -> Vw 的映射
      remap_vt         : 原 VT -> VTw 的映射
      dup_vert_pct     : 重复顶点百分比
      n_orig_verts / n_welded_verts / n_orig_vt / n_compact_vt
      labels           : 每面所属岛根标签（原面序）
      groups           : list[list[face]]，按 (面数, 最小面号) 排序
      n_charts         : 岛数（共享边 + 两端 UV 连续口径）
    """
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    nf = len(F)
    remap, Vw, dup_pct = weld_vertex_map(V, digits=vertex_digits)
    # 压缩 UV 角点：按 (原 VT 坐标量化) 合并；F/FT 的角点对应通过原 t 索引查表
    uv_q = []
    vt_map = np.zeros(len(VT), np.int64)
    uniq_uv = {}
    uv_rows = []
    finite_vt = np.zeros(len(VT), bool)
    for i, row in enumerate(VT):
        if not np.all(np.isfinite(row)):
            vt_map[i] = len(uv_rows); uv_rows.append(row.copy()); uv_q.append(None)
            continue
        k = tuple(np.round(row, int(uv_digits)).tolist())
        j = uniq_uv.get(k)
        if j is None:
            j = len(uv_rows); uniq_uv[k] = j; uv_rows.append(row.copy())
        vt_map[i] = j; uv_q.append(k); finite_vt[i] = True
    VTw = np.asarray(uv_rows, float) if uv_rows else np.zeros((0, 2), float)

    # 逐面角点：同时构建 Fw / FTw 与边并查集
    Fw = np.empty(nf, dtype=object)
    FTw = np.empty(nf, dtype=object)
    FT_orig = np.empty(nf, dtype=object)
    from mesh.mesh_topo import lazy_union_find  # 统一并查集实现源
    _find, _union, _count = lazy_union_find()
    for _fi in range(nf):
        _find(_fi)

    edge_owner = {}
    valid_face = [False] * nf
    for fi in range(nf):
        fv = [int(x) for x in F[fi]]
        ft = [int(x) for x in FT[fi]]
        FT_orig[fi] = [int(t) for t in ft]
        if len(fv) < 3 or len(ft) != len(fv):
            Fw[fi] = fv; FTw[fi] = [int(t) for t in ft]
            continue
        wv = [int(remap[v]) for v in fv]
        wt = []
        ok = True
        for t in ft:
            ti = int(t)
            if ti < 0 or ti >= len(VT) or not finite_vt[ti]:
                ok = False; wt.append(ti if 0 <= ti < len(VT) else 0)
            else:
                wt.append(int(vt_map[ti]))
        Fw[fi] = wv; FTw[fi] = wt
        if not ok:
            continue
        valid_face[fi] = True
        # 边键：焊接后三维端点 + 两端 UV 量化坐标；方向归一保证无向边一致
        n = len(fv)
        for k in range(n):
            va, vb = wv[k], wv[(k + 1) % n]
            if va == vb:
                continue
            ca, cb = uv_q[ft[k]], uv_q[ft[(k + 1) % n]]
            key = (va, vb, ca, cb) if va < vb else (vb, va, cb, ca)
            own = edge_owner.get(key)
            if own is None:
                edge_owner[key] = fi
            else:
                _union(fi, own)
    roots = [_find(i) for i in range(nf)]
    buckets = {}
    for fi in range(nf):
        buckets.setdefault(roots[fi], []).append(fi)
    groups = sorted([sorted(v) for v in buckets.values()], key=lambda xs: (len(xs), min(xs)))
    # 重新给 groups 连续编号（不依赖内部根）
    root_to_idx = {}
    labels = [None] * nf
    for gi, faces in enumerate(groups):
        for fi in faces:
            root_to_idx[roots[fi]] = gi
            labels[fi] = gi
    return dict(
        Vw=Vw, VTw=VTw, Fw=Fw, FTw=FTw, FT_orig=FT_orig,
        remap_vertex=remap, remap_vt=vt_map,
        dup_vert_pct=float(dup_pct),
        n_orig_verts=int(len(V)), n_welded_verts=int(len(Vw)),
        n_orig_vt=int(len(VT)), n_compact_vt=int(len(VTw)),
        labels=labels, groups=groups, n_charts=int(len(groups)),
    )



def topology_views(V, VT, F, FT, *, material_of_face=None, normal_of_face=None,
                   normal_cos=-1.0, vertex_digits=4, uv_digits=4):
    """三种拓扑视图（同时返回，避免把统计邻接当成修改权限）：

      index_groups    : 原始索引拓扑（不焊顶点，只按原始 V 索引 + UV 角点连续连面）
      weld_groups     : 几何焊接拓扑（round4 三维焊接，用于统一统计/寻找潜在邻接）
      semantic_groups : 语义约束拓扑（几何焊接 + 材质边界 + 可选法线夹角；用于合并/切缝/参数化）

    第 3 种不会跨不同 material_of_face 连面；传入 normal_of_face(N,3) 时还要求
    dot(n_a, n_b) >= normal_cos。没有语义信息时退化为 weld_groups。
    """
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    nf = len(F)
    view = weld_topology_view(V, VT, F, FT, vertex_digits=vertex_digits, uv_digits=uv_digits)
    uv_q = []
    for row in VT:
        if not np.all(np.isfinite(row)):
            uv_q.append(None)
        else:
            uv_q.append(tuple(np.round(row, int(uv_digits)).tolist()))
    remap = view["remap_vertex"]

    def _groups(use_weld, barrier=None):
        from mesh.mesh_topo import lazy_union_find
        find, union, _cnt = lazy_union_find()
        for i in range(nf):
            find(i)
        owner = {}
        for fi in range(nf):
            fv = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
            if len(fv) < 3 or len(ft) != len(fv):
                continue
            ws = [int(remap[v]) if use_weld else int(v) for v in fv]
            n = len(ws)
            for k in range(n):
                va, vb = ws[k], ws[(k + 1) % n]
                if va == vb:
                    continue
                ca, cb = uv_q[ft[k]], uv_q[ft[(k + 1) % n]]
                if ca is None or cb is None:
                    continue
                key = (va, vb, ca, cb) if va < vb else (vb, va, cb, ca)
                own = owner.get(key)
                if own is None:
                    owner[key] = fi
                elif barrier is None or barrier(own, fi):
                    union(fi, own)
        buckets = {}
        for fi in range(nf):
            buckets.setdefault(find(fi), []).append(fi)
        return sorted([sorted(v) for v in buckets.values()], key=lambda xs: (len(xs), min(xs)))

    # 原始索引拓扑：共享同一原始顶点索引 + 两端 UV 连续才同 chart
    index_groups = _groups(False)
    weld_groups = [list(g) for g in view["groups"]]

    # 语义屏障
    mat = None
    if material_of_face is not None and len(material_of_face) == nf:
        mat = [str(x) for x in material_of_face]
    nrm = None
    if normal_of_face is not None and len(normal_of_face) == nf:
        nrm = np.asarray(normal_of_face, float)
        ln = np.linalg.norm(nrm, axis=1, keepdims=True); ln[ln <= 1e-12] = 1.0
        nrm = nrm / ln
    if mat is None and nrm is None:
        semantic_groups = [list(g) for g in weld_groups]
    else:
        def _compat(a, b):
            if mat is not None and mat[a] != mat[b]:
                return False
            if nrm is not None:
                if float(np.dot(nrm[a], nrm[b])) < float(normal_cos):
                    return False
            return True
        semantic_groups = _groups(True, barrier=_compat)

    return dict(
        view=view,
        index_groups=index_groups, weld_groups=weld_groups, semantic_groups=semantic_groups,
        n_index_charts=len(index_groups), n_weld_charts=len(weld_groups),
        n_semantic_charts=len(semantic_groups),
        n_orig_verts=int(len(V)), n_welded_verts=int(len(view["Vw"])),
        dup_vert_pct=float(view["dup_vert_pct"]),
    )


def weld_obj_file(path, **kw):
    from uv import uv_semantic_core as core
    V, VT, F, FT = core.load_obj(str(path))
    return weld_topology_view(V, VT, F, FT, **kw)


def main(argv=None):
    ap = argparse.ArgumentParser(description="统一焊接拓扑视图：输出焊后顶点/UV 岛/chart 分组")
    ap.add_argument("obj")
    ap.add_argument("--vertex-digits", type=int, default=4)
    ap.add_argument("--uv-digits", type=int, default=4)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    r = weld_obj_file(a.obj, vertex_digits=a.vertex_digits, uv_digits=a.uv_digits)
    out = {k: r[k] for k in ("dup_vert_pct", "n_orig_verts", "n_welded_verts",
                             "n_orig_vt", "n_compact_vt", "n_charts")}
    if a.json:
        write_json(a.json, out)
    print("WELD %s | charts=%d verts=%d->%d (dup %.1f%%) vt=%d->%d" % (
        _os.path.basename(a.obj), r["n_charts"], r["n_orig_verts"], r["n_welded_verts"],
        r["dup_vert_pct"], r["n_orig_vt"], r["n_compact_vt"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
