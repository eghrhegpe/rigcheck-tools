# -*- coding: utf-8 -*-
"""bone_trim.py — 收长骨：只改 shoulder/breast/pelvis 的骨长，方向与头部不动

    blender -b -P _rigcheck/bone_trim.py -- --glb x.glb [--out y.glb] [--apply]

为什么安全：这三组在 Tripo 骨架里是**无父无子**的独立 DEF 骨（只出变换、不挂层级），
骨长不进入骨骼矩阵（matrix_local 只含 head 与朝向），所以缩放尾端不改蒙皮、不动子骨。
目标长度按同部位宽度取一半：肩=0.5×双上臂头距，胸=0.5×双胸骨根距，盆=0.5×双大腿头距。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def kv(k, d=""): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d
def flag(k): return ("--" + k) in argv

glb = kv("glb", ""); out = kv("out", ""); apply = flag("apply")
if not glb:
    print("NEED_GLB", file=sys.stderr); raise SystemExit(2)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
B = arm.data.bones

def head(n): return B[n].head_local if n in B else None
def span(a, b):
    ha, hb = head(a), head(b)
    return (ha - hb).length if (ha and hb) else 0.0

targets = {
    "DEF-shoulder.L": 0.5 * span("DEF-upper_arm.L", "DEF-upper_arm.R"),
    "DEF-shoulder.R": 0.5 * span("DEF-upper_arm.L", "DEF-upper_arm.R"),
    "DEF-breast.L": 0.5 * span("DEF-breast.L", "DEF-breast.R"),
    "DEF-breast.R": 0.5 * span("DEF-breast.L", "DEF-breast.R"),
    "DEF-pelvis.L": 0.5 * span("DEF-thigh.L", "DEF-thigh.R"),
    "DEF-pelvis.R": 0.5 * span("DEF-thigh.L", "DEF-thigh.R"),
}
changed = 0
plan = {}
for n, tgt in targets.items():
    b = B.get(n)
    if not b or tgt <= 1e-4: continue
    old = (b.tail_local - b.head_local).length
    print("TRIM %-16s %6.1f -> %6.1f mm  (child=%d parent=%s)"
          % (n, old * 1000, tgt * 1000, len(b.children), b.parent.name if b.parent else "None"))
    if apply:
        plan[n] = tgt
if apply and plan:
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for n, tgt in plan.items():
        eb = arm.data.edit_bones.get(n)
        if eb:
            eb.tail = eb.head + (eb.tail - eb.head).normalized() * tgt
            changed += 1
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    print("TRIMMED_OK %d" % changed)
    if out:
        bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=False,
                                  export_apply=False, export_animations=False)
        print("EXPORT %s" % out)
