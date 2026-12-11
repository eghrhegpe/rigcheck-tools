"""joint_band：沿关节轴加宽「上段骨 ↔ 下段骨」的过渡带（膝/髋/肘通用）。

为什么按轴向而不是按 z：膝是竖直的，肘/髋不是——肘的关节轴沿手臂（Y 向），
用 z 带会横切整条手臂。这里统一用 `d = (p − joint)·u`，u 是上段骨指向下段骨的轴。

原理：LBS 里过渡带越窄，折角内侧越容易塌成一条线；加宽是拿"更长的曲面过渡"换"更小的局部剪切"。
两端必须和外面未动的区域连续（外面是上段 1.0 / 下段 0.0），所以带的两端权重要刚好跑到 0/1。
方向写反过一次（下端给成上段 1.0）→ 与外部 shin 1.0 直接撕到 16×。

用法：blender -b --factory-startup -P joint_band.py -- <in.blend> <out.blend> \
        --upper DEF-thigh.L --lower DEF-shin.L --w 0.08
"""
import json
import os
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


def opt(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default


UPPER, LOWER, W = opt("--upper", ""), opt("--lower", ""), opt("--w", 0.08)
if not (UPPER and LOWER):
    raise SystemExit("需要 --upper / --lower")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
mesh = max(ms, key=lambda m: len(m.data.vertices))
me = mesh.data
mz = mesh.matrix_world
gi = {g.name: g.index for g in mesh.vertex_groups}
iu, il = gi[UPPER], gi[LOWER]
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64)

bu, bl = arm.data.bones[UPPER], arm.data.bones[LOWER]
joint = np.array(bl.head_local[:], dtype=np.float64)
axis = np.array(bu.tail_local[:], dtype=np.float64) - np.array(bu.head_local[:], dtype=np.float64)
axis /= (np.linalg.norm(axis) + 1e-12)                 # 上段骨指向下段骨


def ss(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


d = (co - joint) @ axis
key = np.round(co / 5e-4).astype(np.int64)
clusters = {}
for i in range(len(me.vertices)):
    clusters.setdefault(tuple(key[i]), []).append(i)

picked = verts = 0
for _, ids in clusters.items():
    dv = float(d[ids].mean())
    if not (-W <= dv <= W):
        continue
    share = np.mean([sum(g.weight for g in me.vertices[i].groups if g.group in (iu, il)) for i in ids])
    if share < 0.5:
        continue
    a = ss((dv + W) / max(2 * W, 1e-9))          # 0=上段侧, 1=下段侧
    picked += 1
    for vi in ids:
        other = sum(g.weight for g in me.vertices[vi].groups
                    if g.group not in (iu, il) and g.weight > 1e-6)
        s = max(1.0 - other, 0.0)
        mesh.vertex_groups[UPPER].add([vi], s * (1.0 - a), 'REPLACE')
        mesh.vertex_groups[LOWER].add([vi], s * a, 'REPLACE')
        verts += 1

bad = sum(1 for v in me.vertices if abs(sum(g.weight for g in v.groups) - 1.0) > 1e-3)
print("JOINTBAND " + json.dumps(dict(upper=UPPER, lower=LOWER, w=W, clusters=picked,
                                    verts=verts, wsum_off_1=bad)))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
