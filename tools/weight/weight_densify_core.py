"""weight_densify_core.py — 权重换手处定向细分的共用核（被 torso_densify / skirt_densify 共用）

为什么抽出来：同一段「遍历边 → 比两端权重 → subdivide_edges」在两个脚本里各写一遍，
判据只差一个"换手对"。ADR-009 §二十.233/235 的结论是这类红的根因统一是
**换手区间内没有顶点**，修法也统一是**加顶点**（局部权重拉扯四类修法全部证伪），
所以判据应该只有一处实现，避免两边阈值/取整各自漂移。

两种判据
  ratio（加权比例）：A 组权重占比  s = ΣA / (ΣA + ΣB)，选 |Δs| > thr
                    —— 裙腰 hips↔SKIRT、躯干 hips/spine/chest 都是这个形状
  l1（全向量）：两端权重向量的 L1 距离 Σ|wA_k − wB_k|，选 > thr
                    —— 跨层长边（-0 层与 -2 层直连）权重不是两两换手，比值会被稀释，必须用 L1

组解析
  "SKIRT-*"  前缀通配；"DEF-hips"  精确名；"A|B|C"  多组并集
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导：仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import bmesh

DEFAULT_MIN_EDGE_MM = 6.0


def resolve_groups(mesh_obj, spec: str) -> set:
    """把 "前缀*" / "精确名" / "a|b|c" 解析成顶点组索引集合。"""
    out = set()
    for part in spec.split("|"):
        part = part.strip()
        if not part:
            continue
        if part.endswith("*"):
            pre = part[:-1]
            out |= {vg.index for vg in mesh_obj.vertex_groups if vg.name.startswith(pre)}
        else:
            vg = mesh_obj.vertex_groups.get(part)
            if vg is not None:
                out.add(vg.index)
    return out


def weight_vector(mesh, idx: int) -> dict:
    return {g.group: g.weight for g in mesh.vertices[idx].groups if g.weight > 1e-4}


def _ratio(mesh, idx: int, ga: set, gb: set):
    a = b = 0.0
    for g in mesh.vertices[idx].groups:
        if g.group in ga:
            a += g.weight
        elif g.group in gb:
            b += g.weight
    tot = a + b
    return a / tot if tot > 1e-6 else None


def pick_ratio_edges(bm, mesh, ga: set, gb: set, thr: float,
                     min_edge_mm: float = DEFAULT_MIN_EDGE_MM) -> list:
    """选两端 A/(A+B) 比例差超阈、且 rest 边足够长的边。"""
    sel = []
    for e in bm.edges:
        s0 = _ratio(mesh, e.verts[0].index, ga, gb)
        s1 = _ratio(mesh, e.verts[1].index, ga, gb)
        if s0 is None or s1 is None:
            continue
        if abs(s0 - s1) > thr and e.calc_length() * 1000 > min_edge_mm:
            sel.append(e)
    return sel


def pick_l1_edges(bm, mesh, groups: set, thr: float,
                  min_edge_mm: float = DEFAULT_MIN_EDGE_MM) -> list:
    """选两端权重向量 L1 距离超阈、且两端都沾目标组、rest 边足够长的边。"""
    sel = []
    for e in bm.edges:
        ia, ib = e.verts[0].index, e.verts[1].index
        wa, wb = weight_vector(mesh, ia), weight_vector(mesh, ib)
        if not (set(wa) & groups and set(wb) & groups):
            continue
        l1 = sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in set(wa) | set(wb))
        if l1 > thr and e.calc_length() * 1000 > min_edge_mm:
            sel.append(e)
    return sel


def subdivide(mesh, selector, cuts: int = 1, rounds: int = 1, log=print) -> list:
    """按 selector(bm, mesh) 每轮重新选边并细分，返回每轮选中条数。"""
    picked = []
    for rnd in range(rounds):
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.verts.ensure_lookup_table()
        sel = selector(bm, mesh)
        picked.append(len(sel))
        if not sel:
            bm.free()
            break
        bmesh.ops.subdivide_edges(bm, edges=sel, cuts=cuts, use_grid_fill=False)
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
        log("轮%d: 选 %d 条" % (rnd + 1, len(sel)))
    return picked
