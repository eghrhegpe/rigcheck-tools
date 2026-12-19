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


def _fail(msg):
    print(msg, file=sys.stderr)
    raise SystemExit(2)

argv = _argv()
out_path = argv[0]
lo = float(argv[1]) if len(argv) > 1 else 0.85
hi = float(argv[2]) if len(argv) > 2 else 1.10
if hi <= lo:
    _fail(f"add_toe_bones: 需要 hi > lo（lo={lo}, hi={hi}）")

arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
if not arms:
    _fail("add_toe_bones: 场景里没有 ARMATURE")
arm = arms[0]
mesh_cands = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000]
if not mesh_cands:
    _fail("add_toe_bones: 找不到顶点数 >1000 的蒙皮网格")
ob = mesh_cands[0]
me = ob.data

# 前置检查：源脚骨/顶点组缺失、或已有派生 toe 骨时明确失败，不改半截再产生重名骨
have_bones = {b.name for b in arm.data.bones}
missing = [n for n in ("DEF-foot.L", "DEF-foot.R", f"DEF-toe.L", "DEF-toe.R")
           if n not in have_bones and n.startswith("DEF-foot")]
if missing:
    _fail(f"add_toe_bones: 缺少源脚骨 {missing}")
existing = [n for n in ("DEF-toe.L", "DEF-toe.R") if n in have_bones]
if existing:
    _fail(f"add_toe_bones: 已存在派生骨 {existing}，重复执行会造重名骨；拒绝修改")
missing_groups = [f"DEF-foot.{s}" for s in "LR" if f"DEF-foot.{s}" not in ob.vertex_groups]
if missing_groups:
    _fail(f"add_toe_bones: 网格缺少脚骨权重组 {missing_groups}")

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

mw_arm = arm.matrix_world.copy()
mw_mesh = ob.matrix_world.copy()
for s, head_l, tail_l, d_l in geom:
    # 骨段与顶点都换到世界空间比较，避免 mesh/arm 对象变换不一致时沿错轴拆权重
    head_w = mw_arm @ head_l
    tail_w = mw_arm @ tail_l
    d = (mw_arm.to_3x3() @ d_l).normalized()
    vg_f = ob.vertex_groups[f"DEF-foot.{s}"]
    vg_t = ensure_group(ob, f"DEF-toe.{s}")
    L = (tail_w - head_w).length
    moved = 0
    for v in me.vertices:
        w = 0.0
        for g in v.groups:
            if g.group == vg_f.index:
                w = g.weight
        if w <= 0.05:
            continue
        sv = ((mw_mesh @ v.co) - head_w).dot(d) / max(L, 1e-9)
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
