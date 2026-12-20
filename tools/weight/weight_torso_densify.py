# -*- coding: utf-8 -*-
"""weight_torso_densify.py — 按「权重换手处没有顶点」定向细分网格，给过渡留出顶点。

为什么：v21 的躯干真红不是权重梯度不足，而是过渡区的网格密度坍塌——
腰环 z=570 一层只有 82 顶点（z=580 有 462），整段 hips→spine 的 0.34 权重差被压进
一两条 24–33mm 的长边，spine 绕本地轴 45° 时这些边被拉长 25.91mm。
权重侧修法全部失败（z 向高斯平滑更差、Laplace 调和场崩到 82mm、端点拉平 −4%），
见 ADR-009 §二十.233。本脚本从几何侧修：只在「两端权重比例差 > thr」的边上细分，
权重一个字节不改，靠 bmesh 的 deform layer 插值就地生成过渡顶点。

判据（两轮，各自重新选边）：
  |Δ s| > thr  或  |Δ c| > thr   且 rest 边长 > min_edge_mm
  s = spine/(hips+spine+chest)，c = chest/(hips+spine+chest)
等价于对 (spine | hips+chest) 与 (chest | hips+spine) 各做一次比例判据——实现走 densify_core。

通用化（`--split "A|B"`）：把判据换成 A/(A+B)，A/B 支持 `前缀*` 通配与 `|` 并集。
骨架换手一律适用——躯干用默认三骨，裙腰传 `--split "SKIRT-*|DEF-hips"`（ADR-009 §二十.235：
裙腰 85.22mm 也是同一类「权重换手处没有顶点」，同样靠细分降到 10.54mm，而 4cm 权重过渡带反而把它放大到 85.41mm）。

跑法：
  blender -b --factory-startup <in.blend> -P tools/weight/weight_torso_densify.py -- <out.blend> \
      [--thr 0.10] [--cuts 2] [--rounds 2] [--min-edge-mm 6] [--split "A|B"]
产物：<out.blend>，并打印一行 `RESULT {...}`（顶点/面/各轮选边数）。
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from tools.weight import weight_densify_core as DC  # 与 skirt_densify 共用选边/细分核
from riglib import pick_biggest_mesh  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = _argv()
OUT = argv[0]
opts = {"thr": 0.10, "cuts": 2, "rounds": 2, "min_edge_mm": 6.0, "split": ""}
for i, a in enumerate(argv):
    if a.startswith("--") and i + 1 < len(argv):
        k = a[2:].replace("-", "_")
        if k in opts:
            opts[k] = type(opts[k])(argv[i + 1]) if k != "split" else argv[i + 1]

arm = pick_largest_armature()
obj = pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = obj.data

if opts["split"]:
    _a, _b = opts["split"].split("|")
    GA, GB = DC.resolve_groups(obj, _a), DC.resolve_groups(obj, _b)
    if not GA or not GB:
        print("torso_densify: --split 组为空（A=%d B=%d）" % (len(GA), len(GB)))
        raise SystemExit(2)
    selectors = [lambda bm, mesh: DC.pick_ratio_edges(bm, mesh, GA, GB, opts["thr"], opts["min_edge_mm"])]
else:
    def _g(name):
        vg = obj.vertex_groups.get(name)
        if vg is None:
            print("torso_densify: 缺少 %s 顶点组" % name)
            raise SystemExit(2)
        return {vg.index}

    HI, SP, CH = _g("DEF-hips"), _g("DEF-spine"), _g("DEF-chest")
    selectors = [
        lambda bm, mesh: DC.pick_ratio_edges(bm, mesh, SP, HI | CH, opts["thr"], opts["min_edge_mm"]),
        lambda bm, mesh: DC.pick_ratio_edges(bm, mesh, CH, HI | SP, opts["thr"], opts["min_edge_mm"]),
    ]

v0, f0 = len(me.vertices), len(me.polygons)


def _selector(bm, mesh):
    keep = set()
    for sel_fn in selectors:
        keep |= set(sel_fn(bm, mesh))
    return list(keep)


picked = DC.subdivide(me, _selector, cuts=opts["cuts"], rounds=opts["rounds"])

bpy.ops.wm.save_as_mainfile(filepath=OUT)
res = {"script": "torso_densify", "out": OUT.split("/")[-1],
       "verts": [v0, len(me.vertices)], "faces": [f0, len(me.polygons)],
       "picked_per_round": picked, "thr": opts["thr"], "cuts": opts["cuts"],
       "min_edge_mm": opts["min_edge_mm"], "split": opts["split"]}
print("RESULT " + json.dumps(res, ensure_ascii=False))
