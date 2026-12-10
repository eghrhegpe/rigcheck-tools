# -*- coding: utf-8 -*-
"""detach_hand.py — 把手掌/手指骨权重从裙摆·胯区摘下来，改判给最近的腿/髋骨

    blender -b <blend> -P _rigcheck/detach_hand.py -- [--apply] [--out x.blend]
        [--zlo 380] [--zhi 520] [--near-mm 80]

背景：茉子制服 100% 单骨绑定，手自然下垂贴在裙侧，裙面上有一片顶点「最近骨=手掌」，
被绑成 palm.04.R=1.0。抬右脚时右手不动，这片裙面被手掌拽住 → 单边 30mm 级峰值。
判定标准不是「几何重叠所以无所谓」，而是「谁带动它」：裙摆应当跟腿/髋，不该跟手。
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
APPLY = "--apply" in sys.argv
ZLO = float(o.get("zlo", 380))
ZHI = float(o.get("zhi", 520))
NEAR = float(o.get("near-mm", 80)) / 1000.0

HAND = ("palm", "f_index", "f_middle", "f_ring", "f_pinky", "f_thumb", "thumb", "hand")
TARGET = ("DEF-thigh", "thigh", "DEF-pelvis", "pelvis")

arm = max([x for x in bpy.data.objects if x.type == "ARMATURE"], key=lambda x: len(x.data.bones))
mesh = max([x for x in bpy.data.objects if x.type == "MESH"
            and any(m.type == "ARMATURE" for m in x.modifiers)], key=lambda x: len(x.data.vertices))
names = [g.name for g in mesh.vertex_groups]
gi = {n: i for i, n in enumerate(names)}

W = np.zeros((len(mesh.data.vertices), len(names)), dtype=np.float32)
for v in mesh.data.vertices:
    for g in v.groups:
        W[v.index, g.group] = g.weight
dom = W.argmax(1)
dn = np.array([names[i] for i in dom])

co = np.array([(mesh.matrix_world @ v.co)[:] for v in mesh.data.vertices])
z = co[:, 2] * 1000

cand_mask = np.array([any(k in n for k in HAND) for n in dn]) & (z >= ZLO) & (z <= ZHI)

# 目标骨（腿/髋）的轴线距离
targets = [n for n in names if any(n.startswith(t) for t in TARGET)]
segs = []
for n in targets:
    b = arm.data.bones.get(n)
    if b is None:
        continue
    segs.append((n, np.array(arm.matrix_world @ b.head_local), np.array(arm.matrix_world @ b.tail_local)))

def dist_to(d, h, t):
    L2 = float(d @ d) or 1e-9
    u = np.clip(((co - h) @ d) / L2, 0.0, 1.0)
    return np.linalg.norm((co - h) - u[:, None] * d, axis=1)

D = np.stack([dist_to(t - h, h, t) for _, h, t in segs]) if segs else np.zeros((0, len(co)))
cand = np.nonzero(cand_mask)[0]
pick = D[:, cand].argmin(0) if len(segs) else np.zeros(len(cand), dtype=int)
dmin = D[:, cand].min(0) if len(segs) else np.full(len(cand), 9.9)
keep = dmin < NEAR

res = dict(file=os.path.basename(bpy.data.filepath), verts=len(co),
           cand=int(cand_mask.sum()), near_ok=int(keep.sum()))
by = {}
for i, vi in enumerate(cand):
    if keep[i]:
        by[dn[vi]] = by.get(dn[vi], 0) + 1
res["by_bone"] = by
res["to"] = {}
for i, vi in enumerate(cand[keep]):
    t = segs[int(pick[i])][0]
    res["to"][t] = res["to"].get(t, 0) + 1

if APPLY:
    moved = 0
    for i, vi in enumerate(cand[keep]):
        t = segs[int(pick[i])][0]
        w = float(W[vi, dom[vi]]) or 1.0
        for g in list(mesh.data.vertices[vi].groups):
            mesh.vertex_groups[g.group].remove([int(vi)])
        mesh.vertex_groups[t].add([int(vi)], w, "REPLACE")
        moved += 1
    res["moved"] = moved
    if o.get("out"):
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        bpy.ops.wm.save_as_mainfile(filepath=str(o["out"]))
        res["out"] = o["out"]

print("DETACH " + json.dumps(res, ensure_ascii=False))
