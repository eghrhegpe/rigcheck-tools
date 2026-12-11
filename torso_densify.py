# -*- coding: utf-8 -*-
"""torso_densify：按「躯干权重阶跃」定向细分网格，给权重过渡留出顶点。

为什么：v21 的躯干真红不是权重梯度不足，而是过渡区的网格密度坍塌——
腰环 z=570 一层只有 82 顶点（z=580 有 462），整段 hips→spine 的 0.34 权重差被压进
一两条 24–33mm 的长边，spine 绕本地轴 45° 时这些边被拉长 25.91mm。
权重侧修法全部失败（z 向高斯平滑更差、Laplace 调和场崩到 82mm、端点拉平 −4%），
见 ADR-009 §二十.233。本脚本从几何侧修：只在「两端权重比例差 > thr」的边上细分，
权重一个字节不改，靠 bmesh 的 deform layer 插值就地生成过渡顶点。

判据（两轮，各自重新选边）：
  |Δ s| > thr  或  |Δ c| > thr   且 rest 边长 > min_edge_mm
  s = spine/(hips+spine+chest)，c = chest/(hips+spine+chest)

通用化（`--split "A|B"`）：把判据换成 A/(A+B)，A 支持 `前缀*` 通配。
骨架换手一律适用——躯干用默认三骨，裙腰传 `--split "SKIRT-*|DEF-hips"`（ADR-009 §二十.235：
裙腰 85.22mm 也是同一类「权重换手处没有顶点」，同样靠细分降到 10.54mm，而 4cm 权重过渡带反而把它放大到 85.41mm）。

跑法：
  blender -b --factory-startup <in.blend> -P torso_densify.py -- <out.blend> \
      [--thr 0.10] [--cuts 2] [--rounds 2] [--min-edge-mm 6]
产物：<out.blend>，并打印一行 `RESULT {...}`（顶点/面/各轮选边数）。
"""
import json
import sys

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = argv[0]
opts = {"thr": 0.10, "cuts": 2, "rounds": 2, "min_edge_mm": 6.0, "split": ""}
for i, a in enumerate(argv):
    if a.startswith("--") and i + 1 < len(argv):
        k = a[2:].replace("-", "_")
        if k in opts:
            opts[k] = type(opts[k])(argv[i + 1]) if k != "split" else argv[i + 1]

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda a: len(a.data.bones))
obj = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = obj.data
g = {vg.name: vg.index for vg in obj.vertex_groups}
HI, SP, CH = g.get("DEF-hips"), g.get("DEF-spine"), g.get("DEF-chest")
if HI is None or SP is None:
    print("torso_densify: 缺少 DEF-hips / DEF-spine 顶点组")
    raise SystemExit(2)

v0, f0 = len(me.vertices), len(me.polygons)


SPLIT = None
if opts["split"]:
    _a, _b = opts["split"].split("|")
    A = set(vg.index for vg in obj.vertex_groups
            if (vg.name.startswith(_a[:-1]) if _a.endswith("*") else vg.name == _a))
    B = set(vg.index for vg in obj.vertex_groups
            if (vg.name.startswith(_b[:-1]) if _b.endswith("*") else vg.name == _b))
    if not A or not B:
        print(f"torso_densify: --split 组为空（A={len(A)} B={len(B)}）")
        raise SystemExit(2)
    SPLIT = (A, B)


def ratio(idx):
    if SPLIT is not None:
        a = b = 0.0
        for gg in me.vertices[idx].groups:
            if gg.group in SPLIT[0]:
                a += gg.weight
            elif gg.group in SPLIT[1]:
                b += gg.weight
        tot = a + b
        return (a / tot, None) if tot > 1e-6 else (None, None)
    h = s = c = 0.0
    for gg in me.vertices[idx].groups:
        if gg.group == HI:
            h = gg.weight
        elif gg.group == SP:
            s = gg.weight
        elif gg.group == CH:
            c = gg.weight
    tot = h + s + c
    return (s / tot, c / tot) if tot > 1e-6 else (None, None)


picked = []
for rnd in range(1, opts["rounds"] + 1):
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    sel = []
    for e in bm.edges:
        s0, c0 = ratio(e.verts[0].index)
        s1, c1 = ratio(e.verts[1].index)
        if s0 is None or s1 is None:
            continue
        if (e.verts[0].co - e.verts[1].co).length * 1000 <= opts["min_edge_mm"]:
            continue
        d_s = abs(s0 - s1)
        d_c = abs(c0 - c1) if (c0 is not None and c1 is not None) else 0.0
        if d_s > opts["thr"] or d_c > opts["thr"]:
            sel.append(e)
    picked.append(len(sel))
    if sel:
        bmesh.ops.subdivide_edges(bm, edges=sel, cuts=opts["cuts"], use_grid_fill=False)
    bm.to_mesh(me)
    bm.free()
    me.update()

bpy.ops.wm.save_as_mainfile(filepath=OUT)
res = {"script": "torso_densify", "out": OUT.split("/")[-1],
       "verts": [v0, len(me.vertices)], "faces": [f0, len(me.polygons)],
       "picked_per_round": picked, "thr": opts["thr"], "cuts": opts["cuts"],
       "min_edge_mm": opts["min_edge_mm"]}
print("RESULT " + json.dumps(res, ensure_ascii=False))
