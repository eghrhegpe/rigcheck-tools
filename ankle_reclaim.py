# -*- coding: utf-8 -*-
"""ankle_reclaim.py — 把落在 foot 骨段内却绑在 shin 上的顶点改判 foot（错绑纠正，不加过渡带）

证据（ankle_endpoints）：抬脚 40mm 时踝带内 48 条边 d>3.69mm，全部是同一条硬切线：
一端 z 27.6–41.5 的顶点 100% DEF-foot，另一端 z 35.8–44.2 的顶点 100% DEF-shin.001。
DEF-foot 骨段是 0–0.073H（0–72mm），DEF-shin.001 是 0.084–0.188H（83–186mm）。
即 z 35–44 的脚背顶点被绑到了 40–140mm 之外的小腿骨——属错绑，不是「缺过渡带」。

修法：z < --zmax 且 shin 系权重占优的顶点，把 shin 权重整体让给 foot（同侧），
其余组不动。只改权重，不新增骨、不动几何。

用法：blender -b --factory-startup -P ankle_reclaim.py -- <in.blend> <out.blend>
      [--zmax 0.072] [--side L] [--dry]
输出：RECLAIM {json}
"""
import bpy
import sys
import json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
ZMAX, SIDE = 0.072, "L"
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--zmax" and i + 1 < len(argv):
        ZMAX = float(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
gi = {g.name: g.index for g in ob.vertex_groups}
names = {g.index: g.name for g in ob.vertex_groups}
co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
z = co[:, 2]
FB = gi.get(f"DEF-foot.{SIDE}")
SS = {gi[n] for n in (f"DEF-shin.{SIDE}", f"DEF-shin.{SIDE}.001", f"DEF-shin.{SIDE}.002") if n in gi}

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
