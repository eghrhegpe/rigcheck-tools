# -*- coding: utf-8 -*-
"""head_reclaim.py — 把头部高程上却被绑在 shoulder 上的顶点改判回颈/头骨（只改权重）

依据（arm_torso_probe + arm_torso_band.png）：0.78–0.88H 内 393 条臂×躯干硬切，
其中 shoulder.L|spine.005 202 + shoulder.R|spine.005 127 = 329 条，坐标全部落在
耳/下颌/颈侧两片 U 形区（x −80.9…94.8、y −87.0…35.1、z 773.4…844.4），
而 shoulder 骨段本身在 0.756–0.763H。即头部侧面顶点被错绑到肩骨，转头/抬臂时撕裂。

修法：z ≥ --zlo 且 shoulder 家族权重占优的顶点，把 shoulder 权重整体让给
spine.005（z < --zsplit）或 spine.006（z ≥ zsplit）。其余组不动。
必须用 vertex_groups.add(..., 'REPLACE')——直接赋值在 5.2 上存盘不生效（§65）。

用法：blender -b --factory-startup -P head_reclaim.py -- <in.blend> <out.blend>
      [--zlo 0.78] [--zsplit 0.859] [--dry]
输出：HEADRECLAIM {json}
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import json
import sys

import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC, OUT = argv[0], argv[1]
ZLO, ZSPLIT = 0.78, 0.859
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--zlo" and i + 1 < len(argv):
        ZLO = float(argv[i + 1])
    if a == "--zsplit" and i + 1 < len(argv):
        ZSPLIT = float(argv[i + 1])

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
gi = {g.name: g.index for g in ob.vertex_groups}
SH = {gi[n] for n in gi if any(k in n for k in ("shoulder", "upper_arm"))}
N5 = gi.get("DEF-spine.005")
N6 = gi.get("DEF-spine.006")
z = np.array([(ob.matrix_world @ v.co).z for v in me.vertices])
zmin = float(z.min())
H = float(z.max() - zmin)
lo = zmin + ZLO * H
sp = zmin + ZSPLIT * H

hits, side_cnt, buckets = 0, {"L": 0, "R": 0, "?": 0}, {}
for v in me.vertices:
    if z[v.index] < lo:
        continue
    sw = sum(g.weight for g in v.groups if g.group in SH)
    ow = sum(g.weight for g in v.groups if g.group not in SH)
    if sw <= max(ow, 1e-6):
        continue
    tgt = N5 if z[v.index] < sp else N6
    if tgt is None:
        continue
    for g in v.groups:
        if g.group in SH:
            ob.vertex_groups[g.group].add([v.index], 0.0, 'REPLACE')
    cur = 0.0
    for g in v.groups:
        if g.group == tgt:
            cur = g.weight
    ob.vertex_groups[tgt].add([v.index], cur + sw, 'REPLACE')
    hits += 1
    sd = "L" if any(gi_k.endswith(".L") for gi_k in [gi_name for gi_name, gidx in gi.items()
                                                    if gidx in SH and any(g.group == gidx and g.weight > 0 for g in v.groups)]) else (
        "R" if any(gi_k.endswith(".R") for gi_k in [gi_name for gi_name, gidx in gi.items()
                                                   if gidx in SH and any(g.group == gidx and g.weight > 0 for g in v.groups)]) else "?")
    side_cnt[sd] += 1
    b = int(round((z[v.index] - zmin) / H * 100))
    buckets[b] = buckets.get(b, 0) + 1

res = dict(input=SRC.split("/")[-1], zlo=ZLO, zsplit=ZSPLIT, hits=hits,
           sides=side_cnt, z_buckets=dict(sorted(buckets.items())))
print("HEADRECLAIM " + json.dumps(res, ensure_ascii=False))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("HEADRECLAIM saved", OUT)
