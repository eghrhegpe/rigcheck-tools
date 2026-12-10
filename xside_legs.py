# -*- coding: utf-8 -*-
"""xside_legs.py — 跨侧对打：把「站在左侧却带右腿骨权重」的顶点改判回同侧同名骨

    blender -b <blend> -P _rigcheck/xside_legs.py -- [--apply] [--out x.blend] [--min-mm 20]

口径：
  · 左右分界用两髋头连线投影（件可能整体转过 90°，世界 X 不可靠）
  · 只在 |投影| > min_mm 的顶点上动手，中线附近保持原样
  · 只改「主导骨属于对侧腿/髋」的顶点，同一根骨的另一侧同名骨接替，权重原值搬过去
    （茉子制服是 100% 单骨，kmax=1，这样改不破坏它的刚性口径）

输出：改判前后的跨侧边数、改判顶点数、按带位分布。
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
MINM = float(o.get("min-mm", 20)) / 1000.0

SIDE_BONES = ("thigh", "shin", "foot", "toe", "pelvis")


def flip(name):
    if name.endswith(".L"):
        return name[:-2] + ".R"
    if name.endswith(".R"):
        return name[:-2] + ".L"
    if ".L." in name:
        return name.replace(".L.", ".R.")
    if ".R." in name:
        return name.replace(".R.", ".L.")
    return None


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

thL, thR = arm.data.bones.get("DEF-thigh.L") or arm.data.bones.get("thigh.L"), \
           arm.data.bones.get("DEF-thigh.R") or arm.data.bones.get("thigh.R")
pL = arm.matrix_world @ thL.head_local
pR = arm.matrix_world @ thR.head_local
axis = np.array((pL - pR).normalized())
mid = np.array((pL + pR) / 2)

co = np.array([(mesh.matrix_world @ v.co)[:] for v in mesh.data.vertices])
proj = (co - mid) @ axis                      # >0 → L 侧
side = np.where(proj > 0, "L", "R")

dn = np.array([names[i] for i in dom])
is_leg = np.array([any(k in n for k in SIDE_BONES) for n in dn])
bone_side = np.array([("L" if (n.endswith(".L") or ".L." in n) else
                       ("R" if (n.endswith(".R") or ".R." in n) else "")) for n in dn])
wrong = is_leg & (bone_side != "") & (bone_side != side) & (np.abs(proj) > MINM)

edges = np.array([list(e.vertices) for e in mesh.data.edges])
cross = (bone_side[edges[:, 0]] != bone_side[edges[:, 1]]) & \
        (bone_side[edges[:, 0]] != "") & (bone_side[edges[:, 1]] != "")

# 只统计真正「跨左右」的边（同侧不同骨不算）
def side_of_e(a, b):
    return bone_side[a], bone_side[b]


res = dict(file=os.path.basename(bpy.data.filepath), verts=len(co),
           cross_edges_before=int(cross.sum()), wrong_verts_before=int(wrong.sum()),
           by_bone={}, by_band={})

for n, w in zip(dn[wrong], np.abs(proj[wrong])):
    res["by_bone"][n] = res["by_bone"].get(n, 0) + 1

z = co[:, 2] * 1000
def band(zm):
    if zm >= 500: return ">500"
    if zm >= 400: return "400-500"
    if zm >= 300: return "300-400"
    if zm >= 200: return "200-300"
    return "<200"
for zm in z[wrong]:
    k = band(zm)
    res["by_band"][k] = res["by_band"].get(k, 0) + 1

if APPLY and wrong.any():
    moved = 0
    for vi in np.nonzero(wrong)[0]:
        src = names[dom[vi]]
        dst = flip(src)
        if dst is None or dst not in gi:
            continue
        w = W[vi, dom[vi]]
        # 先清空该顶点所有骨，再写同侧同名骨
        for g in list(mesh.data.vertices[vi].groups):
            mesh.vertex_groups[g.group].remove([int(vi)])
        mesh.vertex_groups[dst].add([int(vi)], float(w), "REPLACE")
        moved += 1
    res["moved"] = moved
    # 改判后重新统计
    W2 = np.zeros_like(W)
    for v in mesh.data.vertices:
        for g in v.groups:
            W2[v.index, g.group] = g.weight
    dn2 = np.array([names[i] for i in W2.argmax(1)])
    bs2 = np.array([("L" if (n.endswith(".L") or ".L." in n) else
                     ("R" if (n.endswith(".R") or ".R." in n) else "")) for n in dn2])
    cross2 = (bs2[edges[:, 0]] != bs2[edges[:, 1]]) & (bs2[edges[:, 0]] != "") & (bs2[edges[:, 1]] != "")
    res["cross_edges_after"] = int(cross2.sum())
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=str(o["out"]))
        res["out"] = o["out"]

# 中线软带：单骨刚性绑定在胯下必然是一条「纯 L / 纯 R」的硬切，
# 逐边看是跨侧边，本质是这条切缝。这里只在中线两侧 band 内把腿骨权重按位置线性混合，
# 其它顶点一个不动（保持这件 100% 单骨的其余部分不变）。
BLEND = float(o.get("blend-mm", 0)) / 1000.0
if APPLY and BLEND > 0:
    cand = np.nonzero((np.abs(proj) < BLEND) & is_leg)[0]
    t = 0.5 + 0.5 * np.clip(proj[cand] / BLEND, -1, 1)
    done = 0
    for vi, tv in zip(cand, t):
        src = names[dom[vi]]
        # 只处理 thigh 家族：其他腿骨在中线附近本就少见，交给逐边报告
        if "thigh" not in src:
            continue
        base = src[:-2] if src.endswith((".L", ".R")) else src
        lname, rname = (base + ".L", base + ".R") if src.endswith((".L", ".R")) else (None, None)
        if not lname or lname not in gi or rname not in gi:
            continue
        for g in list(mesh.data.vertices[vi].groups):
            mesh.vertex_groups[g.group].remove([int(vi)])
        mesh.vertex_groups[lname].add([int(vi)], float(tv), "REPLACE")
        mesh.vertex_groups[rname].add([int(vi)], float(1.0 - tv), "REPLACE")
        done += 1
    res["blend_band_mm"] = BLEND * 1000
    res["blend_verts"] = done
    if o.get("out"):
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        bpy.ops.wm.save_as_mainfile(filepath=str(o["out"]))
        res["out"] = o["out"]

print("XSIDE " + json.dumps(res, ensure_ascii=False))
