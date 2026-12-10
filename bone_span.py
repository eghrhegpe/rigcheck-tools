# -*- coding: utf-8 -*-
"""bone_span.py — 权重顶点的 z 分布 vs 其主骨骨段的 z 区间（谁在谁外面）

判定：顶点分布重心与骨段错开 → 骨位错；顶点覆盖骨段但横向远 → 权重错。
用法：blender -b -P bone_span.py -- <blend>
"""
import bpy
import sys
import json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=argv[0])
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
MW = arm.matrix_world
b = {x.name: x for x in arm.data.bones}
zs = [(ob.matrix_world @ v.co).z * 1000 for v in ob.data.vertices]
z0, H = min(zs), max(zs) - min(zs)
names = [g.name for g in ob.vertex_groups]
fam = {"thigh": [], "shin": [], "foot": []}
for v in ob.data.vertices:
    bn, bw = None, 0.0
    for g in v.groups:
        if g.weight > bw:
            bw, bn = g.weight, names[g.group]
    if not bn or bn not in b:
        continue
    for k in ("thigh", "shin", "calf", "foot", "toe"):
        if k in bn:
            f = "thigh" if k == "thigh" else ("shin" if k in ("shin", "calf") else "foot")
            fam[f].append((MW @ v.co).z * 1000 / H)
            break
out = {"H": round(H, 1)}
for f, arr in fam.items():
    bones = [(n, (MW @ bb.head_local).z * 1000 / H, (MW @ bb.tail_local).z * 1000 / H)
             for n, bb in b.items() if f in n and any(k in n for k in ("thigh", "shin", "calf", "foot", "toe"))
             and ("DEF" in n or n.split(".")[0] in ("thigh", "shin", "foot", "toe"))]
    if not arr:
        continue
    a = np.array(arr)
    out[f] = dict(n=int(len(a)), vert=[round(float(np.percentile(a, q)), 3) for q in (10, 50, 90)],
                  bone=[(n, round(h, 3), round(t, 3)) for n, h, t in bones][:4])
print("SPAN " + json.dumps(out, ensure_ascii=False))
