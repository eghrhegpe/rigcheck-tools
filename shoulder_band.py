"""shoulder_band.py — 肩带 clavicle|upper_arm 硬切改渐变（只动权重）

为什么要有：动作矩阵里外展 150° 撕 2.22×、过头举 160° 撕 2.23×，最差边两侧是
`clavicle 0.60 / upper_arm 0.40` 与 `clavicle 0.08 / upper_arm 0.92`——一次跳 0.52 权重，
边上只有 22mm。腋下与袖山就是死在这条硬边上。

口径（与 ankle_blend 同一套，只换参数轴）
  · 关节原点 joint = 上臂骨 head（肩点）
  · 轴向 axis   = 上臂骨 head→tail（向外）
  · u = (p − joint)·axis，band [u0, u1]：u0 以内给锁骨，u1 以外全给上臂
  · 只重分「锁骨+上臂」的权重总和，其它骨一律不动；最后整体归一到 1
  · 扩 N 环：把带外一圈邻居一起纳入，避免带边缘自己成新台阶

用法：
  blender -b --factory-startup -P shoulder_band.py -- <in.blend> <out.blend>
      [--side L|R] [--u0 -0.015] [--u1 0.075] [--rings 3] [--floor 0.15]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # blender 的 sys.path 不含脚本目录

from core.geom import smoothstep as ss  # 唯一实现（core/geom.py）

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
SIDE, U0, U1, RINGS, FLOOR = "L", -0.015, 0.075, 3, 0.15
for i, a in enumerate(argv):
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]
    if a == "--u0" and i + 1 < len(argv):
        U0 = float(argv[i + 1])
    if a == "--u1" and i + 1 < len(argv):
        U1 = float(argv[i + 1])
    if a == "--rings" and i + 1 < len(argv):
        RINGS = int(argv[i + 1])
    if a == "--floor" and i + 1 < len(argv):
        FLOOR = float(argv[i + 1])

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))

PARENT = f"DEF-clavicle.{SIDE}"
CHILD = f"DEF-upper_arm.{SIDE}"
if PARENT not in arm.data.bones or CHILD not in arm.data.bones:
    raise SystemExit("SHOULDERBAND 缺骨：%s / %s" % (PARENT, CHILD))

gi = {g.name: g.index for g in ob.vertex_groups}
names = {g.index: g.name for g in ob.vertex_groups}
P = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])

cb = arm.data.bones[CHILD]
head = np.array((arm.matrix_world @ cb.head_local)[:])
tail = np.array((arm.matrix_world @ cb.tail_local)[:])
axis = (tail - head)
axis = axis / np.linalg.norm(axis)
u = (P - head) @ axis

pcs = {gi[PARENT], gi[CHILD]}

# 种子：u 带内、且沾了任一侧肩骨
seed = [i for i in range(len(P)) if U0 <= u[i] <= U1 and any(g.group in pcs for g in ob.data.vertices[i].groups)]
adj = {}
for e in ob.data.edges:
    a, b = e.vertices
    adj.setdefault(a, []).append(b)
    adj.setdefault(b, []).append(a)
sel = set(seed)
front = set(seed)
for _ in range(RINGS):
    nxt = {nb for vi in front for nb in adj.get(vi, []) if nb not in sel}
    sel |= nxt
    front = nxt




touched = 0
for vi in sorted(sel):
    v = ob.data.vertices[vi]
    tw = {g.group: g.weight for g in v.groups if g.group in pcs}
    W = sum(tw.values())
    if W <= 1e-6:
        continue
    t = FLOOR + (1.0 - FLOOR) * ss((u[vi] - U0) / max(U1 - U0, 1e-6))   # 1 = 全给上臂
    for k in pcs:
        if k in gi:
            ob.vertex_groups[k].remove([vi])
    ob.vertex_groups[gi[PARENT]].add([vi], W * (1 - t), "REPLACE")
    ob.vertex_groups[gi[CHILD]].add([vi], W * t, "REPLACE")
    tot = sum(g.weight for g in v.groups)
    if abs(tot - 1.0) > 1e-3 and tot > 1e-6:
        snap = [(g.group, g.weight) for g in v.groups]
        for kk, ww in snap:
            ob.vertex_groups[kk].add([vi], ww / tot, "REPLACE")
    touched += 1

bpy.context.view_layer.update()
print("SHOULDERBAND " + json.dumps({
    "input": SRC.split("/")[-1], "side": SIDE, "u0": U0, "u1": U1, "rings": RINGS,
    "floor": FLOOR, "seed_n": len(seed), "band_n": len(sel), "touched": touched,
    "H_note": "weight-only"}, ensure_ascii=False))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("SHOULDERBAND saved", OUT)
