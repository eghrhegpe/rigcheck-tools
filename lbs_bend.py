# -*- coding: utf-8 -*-
"""lbs_bend.py — 手工 LBS 弯腰读数（不依赖 pose 求值/约束/NLA）

为什么不用 bend_probe：那支走 glb→depsgraph→逐骨扫轴，重且要求导出件；
躯干硬切只需要一个动作——上半身绕腰线旋 20°——用手工 LBS 直接算，权重结构变了就跟着变。

口径：目标骨及其全部子孙按同一枢轴（目标骨 head）绕 X 轴旋转 deg°，
       其余骨 delta=恒等；v' = Σ w_i · D_i · v；读指定 z 带内边长变化 p50/p90/p99/max。

用法：blender -b --factory-startup -P lbs_bend.py -- <blend> [--pivot spine.006]
      [--deg 20] [--zlo 0.80] [--zhi 0.92] [--json out]
"""
import bpy
import json
import sys
from pathlib import Path

import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC = argv[0]
PIVOT, DEG, ZLO, ZHI, OUT, TOPN = "spine.006", 20.0, 0.80, 0.92, None, 8
for i, a in enumerate(argv):
    if a == "--pivot" and i + 1 < len(argv):
        PIVOT = argv[i + 1]
    if a == "--deg" and i + 1 < len(argv):
        DEG = float(argv[i + 1])
    if a == "--zlo" and i + 1 < len(argv):
        ZLO = float(argv[i + 1])
    if a == "--zhi" and i + 1 < len(argv):
        ZHI = float(argv[i + 1])
    if a == "--top" and i + 1 < len(argv):
        TOPN = int(argv[i + 1])
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
nv = len(me.vertices)
A = np.array(arm.matrix_world)
co = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices])

tgt = [b for b in arm.data.bones if PIVOT in b.name and b.name.startswith("DEF-")] or \
      [b for b in arm.data.bones if PIVOT in b.name]
if not tgt:
    print(f"BEND_ERR pivot {PIVOT} not found", file=sys.stderr)
    raise SystemExit(1)
root = tgt[0]
names = [b.name for b in arm.data.bones]
bidx = {n: i for i, n in enumerate(names)}
moved = {root.name}


# Rigify 的 DEF 链在部分件上是扁平结构（children 为空），按层级走会漏掉肩/臂/头。
# 弯腰是「枢轴以上整体旋转」，改按 DEF 骨 head 高度判定上半身，不依赖层级。
pv = float(root.head_local.z)
for b in arm.data.bones:
    if b.name.startswith("DEF-") and float(b.head_local.z) >= pv - 1e-4:
        moved.add(b.name)
moved.add(root.name)
piv = np.array((arm.matrix_world @ root.head_local)[:])
th = np.radians(DEG)
R = np.array([[1, 0, 0, 0], [0, np.cos(th), -np.sin(th), 0], [0, np.sin(th), np.cos(th), 0], [0, 0, 0, 1]])
T1 = np.eye(4); T1[:3, 3] = -piv
T2 = np.eye(4); T2[:3, 3] = piv
D = T2 @ R @ T1

gname = {g.index: g.name for g in ob.vertex_groups}
new = co.copy()
for v in me.vertices:
    acc = np.zeros(3); ws = 0.0
    for g in v.groups:
        if g.weight <= 0:
            continue
        gn = gname.get(g.group, "")
        if gn not in moved:
            acc += g.weight * co[v.index]; ws += g.weight
            continue
        p = D @ np.append(co[v.index], 1.0)
        acc += g.weight * p[:3]; ws += g.weight
    if ws > 1e-6:
        new[v.index] = acc / ws

z = co[:, 2]
zmin, H = float(z.min()), float(z.max() - z.min())
E = np.array([e.vertices[:] for e in me.edges], dtype=np.int64)
l0 = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1) * 1000
l1 = np.linalg.norm(new[E[:, 0]] - new[E[:, 1]], axis=1) * 1000
d = np.abs(l1 - l0)
midz = (z[E[:, 0]] + z[E[:, 1]]) / 2
m = (midz >= zmin + ZLO * H) & (midz <= zmin + ZHI * H) & (l0 >= 2.0)

res = dict(file=SRC.split("/")[-1], pivot=PIVOT, deg=DEG, band=[ZLO, ZHI],
           moved_bones=len(moved), edges=int(m.sum()),
           d_p50=round(float(np.percentile(d[m], 50)), 2) if m.any() else None,
           d_p90=round(float(np.percentile(d[m], 90)), 2) if m.any() else None,
           d_p99=round(float(np.percentile(d[m], 99)), 2) if m.any() else None,
           d_max=round(float(d[m].max()), 2) if m.any() else None,
           over_3_69=int((d[m] > 3.69).sum()) if m.any() else 0)
print("BEND " + json.dumps(res, ensure_ascii=False))
gname2 = {k: v for k, v in gname.items()}
idx = np.where(m)[0]
idx = idx[np.argsort(-d[idx])][:TOPN]
for i in idx:
    a, b = int(E[i, 0]), int(E[i, 1])
    wa = sorted(((gname2[g.group], round(g.weight, 2)) for g in me.vertices[a].groups), key=lambda t: -t[1])[:3]
    wb = sorted(((gname2[g.group], round(g.weight, 2)) for g in me.vertices[b].groups), key=lambda t: -t[1])[:3]
    print(f"WORST d={d[i]:6.2f} l0={l0[i]:6.2f} zA={z[a]*1000:6.1f} zB={z[b]*1000:6.1f} A{wa} B{wb}")
if OUT:
    Path(OUT).parent.mkdir(parents=True, exist_ok=True)
    Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
