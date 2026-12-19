"""bone_limb_axis.py — 把手/脚骨的方向重指到各自体块的"中轴"上（骨头不动，只改尾端方向）。

背景：bone_inside 量到手/脚骨离壳面 0.2–3mm，等于骨头贴着表面走而不是穿在肉里。
做法：取主导骨=该骨的顶点集，按当前骨轴分箱，取远端 40% 的质心当目标点，
      head 不变，tail 只改方向（长度保留）。关节位置不动 → 不影响 IK/脚掌写回口径。
<<<<<<<< HEAD:rig/rig_limb_axis.py
用法：blender -b --factory-startup -P rig/rig_limb_axis.py -- <in> <out> [--bones DEF-foot.L,...]
========
用法：blender -b --factory-startup -P bone/bone_limb_axis.py -- <in> <out> [--bones DEF-foot.L,...]
>>>>>>>> c6400d14 (chore(layout): 迁入 rig/bone/ik/hand 批 15 个骨架与绑定工具):bone/bone_limb_axis.py
"""
import bpy, sys, json
import os
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
<<<<<<<< HEAD:rig/rig_limb_axis.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
========
>>>>>>>> c6400d14 (chore(layout): 迁入 rig/bone/ik/hand 批 15 个骨架与绑定工具):bone/bone_limb_axis.py
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

a = _argv()
src, dst = a[0], a[1]
opts = {}
for i in range(2, len(a) - 1, 2):
    opts[a[i].lstrip("-")] = a[i + 1]
BONES = [b for b in opts.get("bones", "DEF-foot.L,DEF-foot.R,DEF-hand.L,DEF-hand.R").split(",") if b]

bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
mesh = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
me = mesh.data
co = np.array([v.co[:] for v in me.vertices])
gname = group_name_map(mesh)

dom = np.empty(len(co), dtype=object)
for i, v in enumerate(me.vertices):
    best = None
    for g in v.groups:
        if best is None or g.weight > best[1]:
            best = (gname[g.group], g.weight)
    dom[i] = best[0] if best else "-"

plan = {}
for bn in BONES:
    b = arm.data.bones.get(bn)
    if not b:
        print("LIMBAXIS skip missing", bn)
        continue
    h = np.array(b.head_local)
    t = np.array(b.tail_local)
    L = float(np.linalg.norm(t - h))
    axis = (t - h) / max(L, 1e-9)
    pts = co[dom == bn]
    if len(pts) < 20:
        print("LIMBAXIS skip thin", bn, len(pts))
        continue
    u = (pts - h) @ axis
    far = pts[u > (0.6 * L)]
    tgt = far.mean(0) if len(far) >= 10 else pts.mean(0)
    new_dir = (tgt - h) / max(np.linalg.norm(tgt - h), 1e-9)
    # 只允许在垂直骨轴的平面内转向：沿轴分量过大说明质心在轴外太远，直接采用
    ang = float(np.degrees(np.arccos(np.clip(new_dir @ axis, -1, 1))))
    plan[bn] = {"head": h, "tail": h + new_dir * L, "angle_deg": round(ang, 1),
                "off_mm": round(float(np.linalg.norm((tgt - h) - ((tgt - h) @ axis) * axis) * 1000), 1)}

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
for bn, p in plan.items():
    eb = arm.data.edit_bones[bn]
    eb.head = Vector(p["head"])
    eb.tail = Vector(p["tail"])
bpy.ops.object.mode_set(mode='OBJECT')
bpy.context.view_layer.update()
print("LIMBAXIS", json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "head" and kk != "tail"} for k, v in plan.items()}, ensure_ascii=False))
bpy.ops.wm.save_as_mainfile(filepath=dst)
