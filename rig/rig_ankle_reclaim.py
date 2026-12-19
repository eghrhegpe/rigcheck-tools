# -*- coding: utf-8 -*-
"""rig_ankle_reclaim.py — 把落在 foot 骨段内却绑在 shin 上的顶点改判 foot（错绑纠正，不加过渡带）

证据（ankle_endpoints）：抬脚 40mm 时踝带内 48 条边 d>3.69mm，全部是同一条硬切线：
一端 z 27.6–41.5 的顶点 100% DEF-foot，另一端 z 35.8–44.2 的顶点 100% DEF-shin.001。
DEF-foot 骨段是 0–0.073H（0–72mm），DEF-shin.001 是 0.084–0.188H（83–186mm）。
即 z 35–44 的脚背顶点被绑到了 40–140mm 之外的小腿骨——属错绑，不是「缺过渡带」。

修法：z < --zmax 且 shin 系权重占优的顶点，把 shin 权重整体让给 foot（同侧），
其余组不动。只改权重，不新增骨、不动几何。

用法：blender -b --factory-startup -P rig/rig_ankle_reclaim.py -- <in.blend> <out.blend>
      [--zmax 0.072] [--side L] [--dry]
输出：RECLAIM {json}
"""
import bpy
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
import json
import numpy as np
from core.weight import group_index_map, group_name_map  # noqa: E402
from core.scene_boot import open_rig_pair  # noqa: E402
from core.eval import rest_world_array  # noqa: E402


def _fail(msg):
    print(msg, file=sys.stderr)
    raise SystemExit(2)

argv = _argv()
SRC, OUT = argv[0], argv[1]
ZMAX, SIDE = 0.072, "L"
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--zmax" and i + 1 < len(argv):
        ZMAX = float(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]

arm, ob = open_rig_pair(SRC)
gi = group_index_map(ob)
names = group_name_map(ob)
co = rest_world_array(ob)
z = co[:, 2]
FB = gi.get(f"DEF-foot.{SIDE}")
if FB is None:
    _fail(f"ankle_reclaim: 找不到目标脚骨权重组 DEF-foot.{SIDE}（现有组含 foot 的：{sorted(k for k in gi if 'foot' in k)}）")
SS = {gi[n] for n in (f"DEF-shin.{SIDE}", f"DEF-shin.{SIDE}.001", f"DEF-shin.{SIDE}.002") if n in gi}
if not SS:
    _fail(f"ankle_reclaim: 找不到同侧小腿骨权重组 DEF-shin.{SIDE}(.001/.002)")

hits, buckets = 0, {}
for v in ob.data.vertices:
    if z[v.index] >= ZMAX:
        continue
    sw = sum(g.weight for g in v.groups if g.group in SS)
    fw = sum(g.weight for g in v.groups if g.group == FB)
    if sw <= fw or sw <= 1e-6:
        continue
    for g in v.groups:
        if g.group in SS:
            g.weight = 0.0
    found = False
    for g in v.groups:
        if g.group == FB:
            g.weight = fw + sw
            found = True
    if not found:
        ob.vertex_groups[FB].add([v.index], fw + sw, 'REPLACE')
    hits += 1
    k = round(float(z[v.index]) * 1000 / 10) * 10
    buckets[int(k)] = buckets.get(int(k), 0) + 1

res = dict(input=SRC.split("/")[-1], side=SIDE, zmax=ZMAX, hits=hits,
           z_buckets=dict(sorted(buckets.items())))
print("RECLAIM " + json.dumps(res, ensure_ascii=False))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("RECLAIM saved", OUT)
