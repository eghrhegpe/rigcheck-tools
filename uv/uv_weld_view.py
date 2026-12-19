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
