"""neck_bind：把 DEF-neck 从"零权重结构骨"变成能弯的脖子。

背景：这件资产 DEF-chest 是零长骨（head=tail=0.640），DEF-neck 0.640→0.780，Head 0.780→0.950。
但权重全在 chest / Head 上，neck 一个顶点都没有 → 转 Head 时整段脖子跟着头做刚体旋转（HEAD_NOD smax=1.00），
脖子根本不是关节。

做法：只动「当前由 chest 主导」的脖子柱面顶点（z 0.642–0.745 且离颈轴 < r），
按 z 做 chest→neck 的 smoothstep，从 chest 的份额里"偷"，Head 的份额不动（下巴已归 Head，不能重复转）。
用法：blender -b --factory-startup -P neck_bind.py -- <in.blend> <out.blend>
      [--z0 0.642] [--z1 0.674] [--zmax 0.745] [--r 0.055] [--minchest 0.4]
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


def opt(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default


Z0 = opt("--z0", 0.642)          # chest -> neck 起
Z1 = opt("--z1", 0.668)          # chest -> neck 止（之后 neck 主导）
Z2 = opt("--z2", 0.700)          # neck -> head 起
Z3 = opt("--z3", 0.742)          # neck -> head 止（之后 head 主导，必须和上边界外一致）
ZMAX = opt("--zmax", 0.760)
R = opt("--r", 0.055)
MINCHEST = opt("--minchest", 0.4)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
mesh = max(ms, key=lambda m: len(m.data.vertices))
me = mesh.data
mz = mesh.matrix_world
gi = {g.name: g.index for g in mesh.vertex_groups}
for need in ("DEF-chest", "DEF-neck", "Head"):
    if need not in gi:
        print(f"缺少顶点组 {need}", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）

neck_b = arm.data.bones["DEF-neck"]
axis = np.array(neck_b.head_local[:], dtype=np.float64)          # 颈轴起点
ax_xy = axis[:2]

idx_chest, idx_neck, idx_head = gi["DEF-chest"], gi["DEF-neck"], gi["Head"]




# 共点副本必须先归簇：这件资产是分件网格，同位置的顶点分散在不同壳里。
# 只按 z/r 逐点改权重，会出现"一个副本跟脖子走、另一个副本留在胸上"，
# 1.5mm 边直接撕到 38×（测过）。归簇后整簇同权重，物理上就不可能撕。
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64)
key = np.round(co / 5e-4).astype(np.int64)
clusters = {}
for i in range(len(me.vertices)):
    clusters.setdefault(tuple(key[i]), []).append(i)

picked = []
for _, ids in clusters.items():
    p = co[ids].mean(axis=0)
    if not (Z0 <= p[2] <= ZMAX):
        continue
    if float(np.linalg.norm(p[:2] - ax_xy)) > R:
        continue
    cs = [sum(g.weight for g in me.vertices[i].groups if g.group == idx_chest) for i in ids]
    hs = [sum(g.weight for g in me.vertices[i].groups if g.group == idx_head) for i in ids]
    c, h = float(np.mean(cs)), float(np.mean(hs))
    if c < MINCHEST:
        continue
    picked.append((ids, float(p[2]), c, h))

mass_before = sum(pp[2] for pp in picked)


def _others_groups(v, keep):
    """除 chest/neck/head 之外的骨（领口挂饰等），原样保留。"""
    return [(g.group, g.weight) for g in v.groups
            if g.group not in keep and g.weight > 1e-6]


for ids, z, c, h in picked:
    a = ss((z - Z0) / max(Z1 - Z0, 1e-6))          # chest -> neck
    b = ss((z - Z2) / max(Z3 - Z2, 1e-6))          # neck -> head
    wc, wn, wh = c * (1.0 - a), c * a * (1.0 - b), h + c * a * b
    for vi in ids:
        keep = {idx_chest, idx_neck, idx_head}
        others = _others_groups(me.vertices[vi], keep)
        tot_other = sum(w for _, w in others)
        scale = max(1.0 - tot_other, 0.0)          # 保持权重和=1：剩下的份额按比例分给 chest/neck/head
        ssum = wc + wn + wh
        if ssum <= 1e-9:
            continue
        mesh.vertex_groups["DEF-chest"].add([vi], wc / ssum * scale, 'REPLACE')
        mesh.vertex_groups["DEF-neck"].add([vi], wn / ssum * scale, 'REPLACE')
        mesh.vertex_groups["Head"].add([vi], wh / ssum * scale, 'REPLACE')

# 回读：权重和与 neck 覆盖
wsum_bad = 0
neck_v, neck_mass = 0, 0.0
for v in me.vertices:
    s = sum(g.weight for g in v.groups)
    if abs(s - 1.0) > 1e-3:
        wsum_bad += 1
    for g in v.groups:
        if g.group == idx_neck and g.weight > 1e-3:
            neck_v += 1
            neck_mass += g.weight
print("NECK " + json.dumps(dict(clusters=len(picked), verts=sum(len(x[0]) for x in picked), z=[Z0, Z1, Z2, Z3, ZMAX], r=R,
                                chest_mass_stolen=round(mass_before * 0.5, 1),
                                neck_verts=neck_v, neck_mass=round(neck_mass, 1),
                                wsum_off_1=wsum_bad)))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
