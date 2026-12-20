# -*- coding: utf-8 -*-
"""weight_spine_chain.py — 脊柱链在每处骨交界建渐变（只改权重，段内不动）

为什么不用 spine_blend 的单带做法：§65 表明逐段建带只会把峰值搬到下一个交界
（27.29 → 29.37，max 变差而 p99 改善）。§64 的结论是整条链都没有过渡段，
所以要按链处理：在每个骨交界 ±band 内做两骨线性分配，段中心保持原值。

依据骨段（实测 head_z/H）：spine.003 0.709–0.762、spine.004 0.762–0.778、
spine.005 0.778–0.859、spine.006 0.859–0.959。

用法：blender -b --factory-startup -P tools/weight/weight_spine_chain.py -- <in.blend> <out.blend>
      [--band 0.020] [--thin 0.0] [--dry]
输出：SPINECHAIN {json}
"""
import bpy
import json
import sys
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))  # 仓库根
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 族内互引
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

argv = _argv()
SRC, OUT = argv[0], argv[1]
BAND, THIN = 0.020, 0.0
DRY = "--dry" in argv
ONLY = None
for i, a in enumerate(argv):
    if a == "--band" and i + 1 < len(argv):
        BAND = float(argv[i + 1])
    if a == "--thin" and i + 1 < len(argv):
        THIN = float(argv[i + 1])
    if a == "--only" and i + 1 < len(argv):
        ONLY = [float(x) for x in argv[i + 1].split(",")]

# 链：上界骨, 下界骨, 交界 z/H
NODES = [("DEF-spine.006", "DEF-spine.005", 0.859),
         ("DEF-spine.005", "DEF-spine.004", 0.778),
         ("DEF-spine.004", "DEF-spine.003", 0.762)]

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)])
me = ob.data
gi = group_index_map(ob)
z = rest_world_array(ob)[:, 2]
zmin = float(z.min())
H = float(z.max() - zmin)

hit, per_node = 0, {}
for v in me.vertices:
    zn = (z[v.index] - zmin) / H
    for up, dn, zc in NODES:
        if ONLY and not any(abs(zc - o) < 1e-6 for o in ONLY):
            continue
        if abs(zn - zc) > BAND:
            continue
        iu, dn_i = gi.get(up), gi.get(dn)
        if iu is None or dn_i is None:
            continue
        wu = sum(g.weight for g in v.groups if g.group == iu)
        wd_ = sum(g.weight for g in v.groups if g.group == dn_i)
        W = wu + wd_
        if W <= 1e-6:
            continue
        t = float((zn - (zc - BAND)) / (2 * BAND))   # 1 = 上方
        ob.vertex_groups[iu].add([v.index], W * t, 'REPLACE')
        ob.vertex_groups[dn_i].add([v.index], W * (1 - t), 'REPLACE')
        hit += 1
        per_node[f"{up}|{dn}"] = per_node.get(f"{up}|{dn}", 0) + 1
        break

res = dict(input=SRC.split("/")[-1], band=BAND, hit=hit, per_node=per_node,
           H_mm=round(H * 1000, 1))
print("SPINECHAIN " + json.dumps(res, ensure_ascii=False))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("SPINECHAIN saved", OUT)
