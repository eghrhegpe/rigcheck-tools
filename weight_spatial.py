# -*- coding: utf-8 -*-
"""weight_spatial.py — 按空间半径平滑整件权重（治「top-N 截断」造成的权重台阶）

    blender -b x.blend --python weight_spatial.py -- --part cloth_top \
        --bones DEF-spine.001,DEF-spine.002,DEF-spine.003,DEF-spine.004,DEF-spine.005 \
        --radius 0.02 --iters 3 --out y.blend

为什么要有（ADR-009 §十二）：
  `cloth_top` 是腰到颈的一整张壳，只有 7 个顶点组（spine.001–.005 + breast.L + pelvis.L），
  每点恰好 4 个影响 —— 说明 `weight_rebind` 的 **top-4 截断**在骨段排序互换处硬切，
  相邻顶点权重差达 0.15。脊柱骨每段才 5cm，力臂一长，45° 弯腰就把边拉出 200mm+。
  按拓扑平滑过不了 UV 缝；按 KDTree 半径平均（与裙「空间平滑」同一手法）才能跨缝连续。

边界：
  - 只改权重，不碰几何/骨架/材质；平滑后逐点归一（和为 1）；
  - 半径是**绝对米制**（默认 0.02 = 2cm）；太大把整件抹平，太小压不住台阶；
  - 平权只能降低梯度，不能消除「跨铰链」本身：45° 应回到 1.2× 内，90° 仍会拉开。
"""
from __future__ import annotations

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv

ensure_utf8_stdio()


def part_objects(part: str):
    return [o for o in bpy.data.objects
            if o.type == "MESH" and (o.name == part or o.name.startswith(part + "_"))]


def read_w(ob, names):
    idx = {g.name: g.index for g in ob.vertex_groups}
    n = len(ob.data.vertices)
    w = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in w.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    return w


def main() -> int:
    o = parse_kv_argv()
    part = str(o.get("part", "cloth_top"))
    names = [b.strip() for b in str(o.get("bones", "")).split(",") if b.strip()]
    auto = names == ["auto"]   # 自动：所有 DEF-spine* / DEF-breast* / DEF-pelvis* 组
    radius = float(o.get("radius", 0.02))   # 绝对米制：0.02 = 2cm
    iters = int(o.get("iters", 3))
    out = str(o.get("out", ""))
    objs = part_objects(part)
    if not objs or not names:
        # 缺件不是错误：没有该件的资产（koharu 无 cloth_top）不该整链 FAIL。
        # 行为变更：FAIL → SKIP（权重原样透传），与 skirt_rig 缺件跳过同一条规则。
        print("SPATIAL SKIP no-part/no-bones", part, "（本资产无该件：不平滑，权重原样透传）")
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
        return 0
    from mathutils import kdtree
    for ob in objs:
        n = len(ob.data.vertices)
        zs = [v.co.z for v in ob.data.vertices]
        H = (max(zs) - min(zs)) or 1.0
        if auto:
            pat = ("DEF-spine", "DEF-breast", "DEF-pelvis")
            names = [g.name for g in ob.vertex_groups if g.name.startswith(pat)]
        w = read_w(ob, names)
        if not w:
            print("SPATIAL skip", ob.name, "no groups")
            continue
        co = [ob.matrix_world @ v.co for v in ob.data.vertices]
        kd = kdtree.KDTree(n)
        for i, c in enumerate(co):
            kd.insert(c, i)
        kd.balance()
        nb = [[i for (_, i, _) in kd.find_range(co[i], radius)] for i in range(n)]
        g0 = max((max(abs(w[nm][a] - w[nm][b]) for nm in w)
                  for a, b in ((e.vertices[0], e.vertices[1]) for e in ob.data.edges)), default=0.0)
        for _ in range(iters):
            for nm in w:
                arr = w[nm]
                w[nm] = np.array([arr[nb[i]].mean() if nb[i] else arr[i] for i in range(n)])
        for nm, arr in w.items():
            g = ob.vertex_groups[nm]
            for i in range(n):
                if arr[i] > 1e-5:
                    g.add([i], float(arr[i]), "REPLACE")
                else:
                    g.remove([i])
        wset = set(names)
        for v in ob.data.vertices:
            s = sum(gr.weight for gr in v.groups if ob.vertex_groups[gr.group].name in wset)
            if s > 1e-6 and abs(s - 1.0) > 1e-6:
                for gr in v.groups:
                    if ob.vertex_groups[gr.group].name in wset:
                        gr.weight /= s
                        ob.vertex_groups[gr.group].add([v.index], gr.weight, "REPLACE")
        g1 = max((max(abs(w[nm][a] - w[nm][b]) for nm in w)
                  for a, b in ((e.vertices[0], e.vertices[1]) for e in ob.data.edges)), default=0.0)
        print(f"SPATIAL {ob.name} verts={n} groups={len(w)} r={radius * 1000:.1f}mm "
              f"iters={iters} grad {g0:.3f} → {g1:.3f}")
    if out:
        bpy.ops.wm.save_as_mainfile(filepath=out)
        print("SPATIAL saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
