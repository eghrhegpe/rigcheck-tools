# -*- coding: utf-8 -*-
"""mesh_topology.py — OBJ 拓扑读数的一次构建、多处消费（2026-12-06 共享内核）

背景：obj_peek / part_peek / rigfit 原来各自 `load_obj_faces()` + 建边表 + 并查集，
同一件 1.4MB OBJ 被开 11 次，`g1gate` 2.6s。这里只做**读数**，不新增判据：

  Topology.build(path) → nv/coords/faces/remap/wf + 原始/焊接两套边表/连通块/体积

`obj_peek.peek(path, topo=...)` 与 `part_peek.analyze(path, topo=...)` 可共用同一对象；
不传 topo 时仍按原路径自己 build，单独跑两个脚本行为不变。

注意：本文件只收 OBJ；GLB 仍走 part_peek.load_glb_mesh（拓扑语义不同，别硬套）。
"""
from __future__ import annotations

from pathlib import Path

import itertools
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import SHEET_THICK_EPS, S3_ZERO_VOL_EPS, load_obj_faces, uf_find, uf_union


@dataclass
class Topology:
    path: str
    nv: int
    coords: list[tuple[float, float, float]]
    faces: list[list[int]]
    remap: list[int]
    weld_nv: int
    wf: list[list[int]]
    arity: Counter
    nvt: int = 0
    nvn: int = 0
    mtllib: str | None = None

    # 原始拓扑（未焊）
    parent: list[int] = field(default_factory=list)
    edge_use: Counter = field(default_factory=Counter)
    used: set[int] = field(default_factory=set)
    comp_sizes: list[int] = field(default_factory=list)
    components: int = 0
    comp_top: list[int] = field(default_factory=list)
    comp_lt_100: int = 0
    largest_comp_pct: float = 0.0

    # 0.1mm 焊接后拓扑
    wparent: list[int] = field(default_factory=list)
    wedge: Counter = field(default_factory=Counter)
    wcomps: Counter = field(default_factory=Counter)
    weld_components: int = 0
    weld_largest_pct: float = 0.0
    weld_boundary_edges: int = 0
    weld_nonmanifold_edges: int = 0
    flip_set: set[tuple[int, int]] = field(default_factory=set)
    flip_edges: int = 0
    weld_vol: dict[int, float] = field(default_factory=dict)
    neg_vol_comps: int = 0
    sheet_comps: int = 0
    comp_thin_m: dict[int, float] = field(default_factory=dict)
    sheet_comps_vol0: int = 0

    # 原始统计
    dup_verts: int = 0
    boundary_edges: int = 0
    nonmanifold_edges: int = 0
    bbox_m: list[float] | None = None
    size_m: list[float] | None = None
    height_m: float | None = None
    mb: float = 0.0


def build(path: str | Path) -> Topology:
    """一次读 OBJ，产出 obj_peek / part_peek 共用的拓扑读数。"""
    path = str(path)
    nv, (xs, ys, zs), faces, remap, weld_nv, (nvt, nvn, mtllib) = \
        load_obj_faces(path, with_meta=True)
    coords = list(zip(xs, ys, zs))
    arity = Counter(len(f) for f in faces)

    # ── 原始拓扑：边使用次数 + 连通块（按共享顶点合并）
    identity = weld_nv == nv
    parent = list(range(nv + 1))
    edge_use: Counter = Counter()
    edge_flags: dict[tuple[int, int], int] = {}
    used = set()
    for idx in faces:
        base = idx[0]
        used.update(idx)
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            edge_use[ek] += 1
            if identity:
                edge_flags[ek] = edge_flags.get(ek, 0) | (1 if a < b else 2)
            uf_union(parent, base, b)
    comps: Counter = Counter()
    for v in used:
        comps[uf_find(parent, v)] += 1
    sizes = sorted(comps.values(), reverse=True)

    # ── 0.1mm 焊接后的面与拓扑
    # 无重合顶点时 remap 恒等，焊后拓扑就是原始拓扑：直接复用，别再建第二套并查集。
    # 这类件在存量里不少（丛雨就是 26,710 顶点零重合），省的是整轮边表/并查集。
    if identity:
        wf = faces
        wparent = parent
        wedge = edge_use
        wcomps = comps
    else:
        wf = [[remap[v] for v in idx] for idx in faces]
        wparent = list(range(nv + 1))
        wedge = Counter()
        for idx in wf:
            base = idx[0]
            for k in range(len(idx)):
                a, b = idx[k], idx[(k + 1) % len(idx)]
                wedge[(a, b) if a < b else (b, a)] += 1
                uf_union(wparent, base, b)
        wcomps = Counter()
        for v in {v for idx in wf for v in idx}:
            wcomps[uf_find(wparent, v)] += 1

    # 绕向：同一无向边的两张面方向必须相反（identity 已在原始循环里顺手建好）。
    # flags: bit0=a<b, bit1=a>b；恰好两张面时 f 为 1/2 才是同向，3 是一正一反。
    # 不再给每条边存方向 list——5 万条边省掉 5 万个 list。
    if not identity:
        edge_flags = {}
        for idx in wf:
            for k in range(len(idx)):
                a, b = idx[k], idx[(k + 1) % len(idx)]
                ek = (a, b) if a < b else (b, a)
                edge_flags[ek] = edge_flags.get(ek, 0) | (1 if a < b else 2)
    flip_set = {ek for ek, f in edge_flags.items()
                if (edge_use.get(ek, 0) if identity else wedge.get(ek, 0)) == 2 and f != 3}
    flip_edges = len(flip_set)

    # 有向体积：焊后按连通块累加（与 obj_peek 旧实现同公式）
    weld_vol: dict[int, float] = defaultdict(float)
    for idx in wf:
        p = [coords[i - 1] for i in idx]
        r = uf_find(wparent, idx[0])
        for k in range(1, len(p) - 1):
            a, b, c = p[0], p[k], p[k + 1]
            weld_vol[r] += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6.0

    # 每块焊后壳的厚度：无厚度片由「顶点最小主轴展布」认，不再靠「对原点的体积≈0」
    comp_verts: dict[int, set[int]] = defaultdict(set)
    for idx in wf:
        comp_verts[uf_find(wparent, idx[0])].update(idx)
    comp_thin = {r: thin_m(coords, ids) for r, ids in comp_verts.items()}

    # 重合顶点：load_obj_faces 的 weld_nv 已是 0.1mm 量化后的唯一键数
    dup = nv - weld_nv
    boundary = sum(1 for c in edge_use.values() if c == 1)
    nonmanifold = sum(1 for c in edge_use.values() if c > 2)

    return Topology(
        path=path, nv=nv, coords=coords, faces=faces, remap=remap, weld_nv=weld_nv,
        wf=wf, arity=arity, nvt=nvt, nvn=nvn, mtllib=mtllib,
        parent=parent, edge_use=edge_use, used=used, comp_sizes=sizes,
        components=len(comps), comp_top=sizes[:8],
        comp_lt_100=sum(1 for s in sizes if s < 100),
        largest_comp_pct=round(100.0 * max(comps.values()) / max(1, len(used)), 1) if comps else 0.0,
        wparent=wparent, wedge=wedge, wcomps=wcomps,
        weld_components=len(wcomps),
        weld_largest_pct=round(100.0 * max(wcomps.values()) / max(1, sum(wcomps.values())), 1) if wcomps else 0.0,
        weld_boundary_edges=sum(1 for c in wedge.values() if c == 1),
        weld_nonmanifold_edges=sum(1 for c in wedge.values() if c > 2),
        flip_set=flip_set, flip_edges=flip_edges,
        weld_vol=dict(weld_vol),
        neg_vol_comps=sum(1 for v in weld_vol.values() if v < 0),
        sheet_comps=sum(1 for th in comp_thin.values() if th < SHEET_THICK_EPS),
        comp_thin_m=comp_thin,
        sheet_comps_vol0=sum(1 for v in weld_vol.values() if abs(v) < S3_ZERO_VOL_EPS),
        dup_verts=dup, boundary_edges=boundary, nonmanifold_edges=nonmanifold,
        bbox_m=[round(min(xs), 3), round(max(xs), 3),
                round(min(ys), 3), round(max(ys), 3),
                round(min(zs), 3), round(max(zs), 3)] if xs else None,
        size_m=[round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3),
                round(max(zs) - min(zs), 3)] if xs else None,
        height_m=round(max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)), 3) if xs else None,
        mb=round(os.path.getsize(path) / 1048576, 2),
    )


def _min_eig_sym(m: tuple) -> float:
    """3×3 对称阵最小特征值（Cardano 闭式）。m=((a,b,c),(b,d,e),(c,e,f))。"""
    (a, b, c), (_, d, e), (_, _, f) = m
    q = (a + d + f) / 3.0
    p2 = (a - q) ** 2 + (d - q) ** 2 + (f - q) ** 2 + 2 * (b * b + c * c + e * e)
    p = (p2 / 6.0) ** 0.5
    if p < 1e-15:
        return min(a, d, f)
    b11, b22, b33 = (a - q) / p, (d - q) / p, (f - q) / p
    b12, b13, b23 = b / p, c / p, e / p
    det = (b11 * (b22 * b33 - b23 * b23) - b12 * (b12 * b33 - b23 * b13)
           + b13 * (b12 * b23 - b22 * b13))
    r = det / 2.0
    r = 1.0 if r > 1.0 else (-1.0 if r < -1.0 else r)
    phi = math.acos(r) / 3.0
    return q + 2.0 * p * math.cos(phi + 2.0 * math.pi / 3.0)


def thin_m(coords: list, idxs) -> float:
    """顶点展布的最小主轴厚度（米）：sqrt(12·λmin)。薄板 → 0，与原点、朝向、绕向都无关。"""
    n = 0
    sx = sy = sz = sxx = syy = szz = sxy = sxz = syz = 0.0
    for i in idxs:
        x, y, z = coords[i - 1]
        n += 1
        sx += x; sy += y; sz += z
        sxx += x * x; syy += y * y; szz += z * z
        sxy += x * y; sxz += x * z; syz += y * z
    if n < 2:
        return 0.0
    mx, my, mz = sx / n, sy / n, sz / n
    var = max(0.0, _min_eig_sym(((sxx / n - mx * mx, sxy / n - mx * my, sxz / n - mx * mz),
                                 (sxy / n - mx * my, syy / n - my * my, syz / n - my * mz),
                                 (sxz / n - mx * mz, syz / n - my * mz, szz / n - mz * mz))))
    return 0.0 if var < 1e-12 else (12.0 * var) ** 0.5


def tri_equiv(arity: Counter) -> int:
    """与 obj_peek 同公式：三角/四边/ngon 折成三角当量。"""
    return (arity.get(3, 0) + 2 * arity.get(4, 0)
            + sum((k - 2) * n for k, n in arity.items() if k > 4))


__all__ = ["Topology", "build", "tri_equiv"]


def weld_components_within(topo: "Topology", tol_m: float = 0.0005) -> int:
    """按真实距离合并顶点（≤tol_m）后的连通块数——只做预览，不改 Topology。

    与 `weld_components`（0.1mm 网格量化）的区别：量化焊只能合并四舍五入后同格的顶点，
    两条 0.4mm 缝不会被合并；这里用空间哈希 + 并查集把距离 ≤ tol_m 的顶点并进同一块。
    给 WELD_STUCK 提供「0.5mm 距离焊能不能救」的证据，不参与任何硬闸判定。
    """
    nv = topo.nv
    parent = list(range(nv + 1))
    for idx in topo.faces:
        if not idx:
            continue
        base = idx[0]
        for v in idx[1:]:
            uf_union(parent, base, v)
    cell = float(tol_m) if tol_m and tol_m > 0 else 1e-9
    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for i, c in enumerate(topo.coords, start=1):
        grid[(int(math.floor(c[0] / cell)), int(math.floor(c[1] / cell)),
              int(math.floor(c[2] / cell)))].append(i)
    r2 = float(tol_m) * float(tol_m)
    for (gx, gy, gz), ids in grid.items():
        for dx, dy, dz in itertools.product((-1, 0, 1), repeat=3):
            other = grid.get((gx + dx, gy + dy, gz + dz))
            if not other:
                continue
            for i in ids:
                ci = topo.coords[i - 1]
                for j in other:
                    if j <= i:
                        continue
                    cj = topo.coords[j - 1]
                    d2 = ((ci[0] - cj[0]) ** 2 + (ci[1] - cj[1]) ** 2 + (ci[2] - cj[2]) ** 2)
                    if d2 <= r2:
                        uf_union(parent, i, j)
    roots = set()
    for idx in topo.faces:
        if idx:
            roots.add(uf_find(parent, idx[0]))
    return len(roots)
