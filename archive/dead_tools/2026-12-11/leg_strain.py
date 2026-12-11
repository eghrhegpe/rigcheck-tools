# -*- coding: utf-8 -*-
"""leg_strain.py — 腿区抬脚应变（边长法），骨名自适应，可与改骨架前后同口径对比

用法：blender -b --factory-startup -P leg_strain.py -- <blend> [--mm 40] [--json out.json]
输出：LEGSTRAIN {json} 含 region_n / l0_med / strain_p99 / strain_max / abs_max_mm
      不做 glow、不写盘。
"""
import bpy
import sys
import json
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC = argv[0] if argv else None
MM = 40.0
OUT = None
for i, a in enumerate(argv):
    if a == "--mm" and i + 1 < len(argv):
        MM = float(argv[i + 1])
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))

# 清动画，确保 pose 可控
if arm.animation_data:
    arm.animation_data_clear()
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)

names = [g.name for g in ob.vertex_groups]
gi = {n: i for i, n in enumerate(names)}
nv = len(ob.data.vertices)
top = []
for v in ob.data.vertices:
    best, bw = None, 0.0
    for g in v.groups:
        if g.weight > bw:
            bw, best = g.weight, names[g.group]
    top.append(best)

LEGKEY = ("thigh", "shin", "calf", "foot", "toe", "pelvis")
leg = np.array([bool(t) and any(k in t for k in LEGKEY) and ("arm" not in t and "upper" not in t) for t in top])

rest = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
edges = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges], dtype=int)
em = leg[edges[:, 0]] & leg[edges[:, 1]]
edges = edges[em]
l0 = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1) * 1000.0

# 抬脚：直接平移脚骨（armature space）
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='POSE')
moved = []
for s in ("L", "R"):
    for nm in ("foot." + s, "DEF-foot." + s):
        pb = arm.pose.bones.get(nm)
        if pb:
            m = pb.matrix.copy()
            m.translation.z += MM / 1000.0
            pb.matrix = m
            moved.append(nm)
            break
bpy.context.view_layer.update()
mode = arm.data.pose_position
arm.data.pose_position = 'POSE'
bpy.context.view_layer.update()

dg = bpy.context.evaluated_depsgraph_get()
ev = ob.evaluated_get(dg)
me = ev.to_mesh()
cur = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices])
ev.to_mesh_clear()
arm.data.pose_position = mode

l1 = np.linalg.norm(cur[edges[:, 0]] - cur[edges[:, 1]], axis=1) * 1000.0
sel = l0 >= 2.5
d = np.abs(l1[sel] - l0[sel])
res = dict(src=SRC.split("/")[-1], mm=MM, moved=moved, region_n=int(sel.sum()),
           l0_med=round(float(np.median(l0[sel])), 2) if sel.sum() else None,
           strain_p99=round(float(np.percentile(d, 99)), 2) if sel.sum() else None,
           strain_max=round(float(d.max()), 2) if sel.sum() else None)
print("LEGSTRAIN " + json.dumps(res, ensure_ascii=False))
if OUT:
    open(OUT, "w").write(json.dumps(res, ensure_ascii=False, indent=1))
