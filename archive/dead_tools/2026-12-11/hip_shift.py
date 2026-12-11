# -*- coding: utf-8 -*-
"""hip_shift.py — 髋位实验：腿链按 z 线性缩放，结构（含 .001 反向 twist 骨）不变

锚点取踝（不动），把整条腿链上端从原髋压到目标髋。线性映射保证：
  · 每根骨的方向与父子顺序不变（不会把反向 .001 骨翻向）
  · 段长按同一比例缩放，权重带与网格的相对关系成为唯一变量
  · 脚（foot/toe）不动

用法：blender -b -P hip_shift.py -- <in.blend> <out.blend> [--hip 0.36]
输出：HIPSHIFT {json}
"""
import bpy
import sys
import json
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, DST = argv[0], argv[1]
HIP = float(argv[argv.index("--hip") + 1]) if "--hip" in argv else 0.36

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
zs = [(ob.matrix_world @ v.co).z for v in ob.data.vertices]
z0, H = min(zs), max(zs) - min(zs)
target_hip = z0 + HIP * H

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = arm.data.edit_bones
rep = []
for s in ("L", "R"):
    root = None
    for n in ("DEF-thigh." + s, "thigh." + s):
        if eb.get(n):
            root = eb[n]
            break
    if not root:
        continue
    # 收集腿链（排除 foot/toe）
    chain = [root]
    cur = root
    for _ in range(8):
        kids = [c for c in cur.children if (c.name.endswith("." + s) or ("." + s + ".") in c.name)
                and any(k in c.name for k in ("thigh", "shin", "calf"))]
        if not kids:
            break
        cur = kids[0]
        chain.append(cur)
    zs_b = []
    for b in chain:
        zs_b += [b.head.z, b.tail.z]
    top, bot = max(zs_b), min(zs_b)
    if top <= target_hip:
        continue
    k = (target_hip - bot) / (top - bot)
    for b in chain:
        oh, ot = b.head.z, b.tail.z
        b.head.z = bot + (oh - bot) * k
        b.tail.z = bot + (ot - bot) * k
        rep.append({"bone": b.name, "old": (round(oh, 3), round(ot, 3)),
                    "new": (round(b.head.z, 3), round(b.tail.z, 3))})
bpy.ops.object.mode_set(mode='OBJECT')
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.ops.wm.save_as_mainfile(filepath=DST)
print("HIPSHIFT " + json.dumps({"H": round(H, 4), "z0": round(z0, 4),
      "target_hip": round(target_hip, 4), "k": round(k, 4) if rep else None,
      "touched": rep, "out": DST}, ensure_ascii=False))
