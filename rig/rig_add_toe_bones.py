"""rig_add_toe_bones.py — 给单刚体脚加 toe 骨（DEF-toe.L/R）并按"脚骨局部前向比例"拆前掌权重。

用途：绕前脚掌 pivot + 抬跟（relevé）时，刚体脚会把脚尖压进地面；有了 toe 骨，
脚背 pitch 起来、前掌保持水平，鞋跟才抬得干净。

用法：
    blender -b --factory-startup <in.blend> -P rig/rig_add_toe_bones.py -- <out.blend> [blend_lo] [blend_hi]
    blend_lo/hi 是沿脚骨方向的归一化区间（默认 0.85 / 1.10）：s<lo 归脚，s>hi 归 toe，中间线性。
"""
import os
import sys
import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 族内互引
from core.cli import payload as _argv  # noqa: E402
from core.weight import ensure_group  # noqa: E402

argv = _argv()
out_path = argv[0]
lo = float(argv[1]) if len(argv) > 1 else 0.85
hi = float(argv[2]) if len(argv) > 2 else 1.10

arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
ob = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000][0]
me = ob.data

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
geom = []
for s in "LR":
    fb = eb[f"DEF-foot.{s}"]
    head, tail = fb.head.copy(), fb.tail.copy()
    d = (tail - head).normalized()
    tb = eb.new(f"DEF-toe.{s}")
    tb.head = tail
    tb.tail = tail + d * 0.045
    tb.parent = fb
    tb.use_connect = False
    tb.roll = fb.roll
    geom.append((s, head, tail, d))
bpy.ops.object.mode_set(mode="OBJECT")

for s, head, tail, d in geom:
    vg_f = ob.vertex_groups[f"DEF-foot.{s}"]
    vg_t = ensure_group(ob, f"DEF-toe.{s}")
    L = (tail - head).length
    moved = 0
    for v in me.vertices:
        w = 0.0
        for g in v.groups:
            if g.group == vg_f.index:
                w = g.weight
        if w <= 0.05:
            continue
        sv = (v.co - head).dot(d) / L
        a = min(max((sv - lo) / (hi - lo), 0.0), 1.0)
        if a <= 0.0:
            continue
        vg_t.add([v.index], w * a, "REPLACE")
        vg_f.add([v.index], w * (1 - a), "REPLACE")
        moved += 1
    print(f"toe weights {s}: {moved}")

print("bones", len(arm.data.bones), "groups", len(ob.vertex_groups))
bpy.ops.wm.save_as_mainfile(filepath=out_path)
print("saved " + out_path)
