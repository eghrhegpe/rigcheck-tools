"""skirt_texshot.py — 不做对象白名单的整件渲染（新拆出来的独立片也能看见）

    blender -b <blend> --factory-startup -P skirt/skirt_texshot.py -- <outdir> <TAG> <DEG> [AXIS=hip] [VIEWS=front,q]

输出 <outdir>/<TAG>_f<帧>_<视角>.png，帧取 1（静止）与抬腿峰（34）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import math
import os
import sys

import addon_utils
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
outd, tag, deg = argv[0], argv[1], float(argv[2])
AXIS = argv[3] if len(argv) > 3 else "hip"
VIEWS = (argv[4] if len(argv) > 4 else "front,q").split(",")
os.makedirs(outd, exist_ok=True)

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
KEEP = os.environ.get("KEEP_ANIM") == "1"
if arm.animation_data and not KEEP:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    if not KEEP:
        pb.matrix_basis.identity()
try:
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = True
except Exception:
    pass

th = arm.pose.bones["L_Thigh"]
KEYS = [(1, 0), (12, 0), (34, deg), (52, deg), (60, 0)]
if KEEP:
    pass
elif AXIS == "hip":
    from mathutils import Matrix
    M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
    ax = (M.inverted() @ Vector((0, -1, 0))).normalized()
    th.rotation_mode = "QUATERNION"
    for f, d in KEYS:
        th.rotation_quaternion = Matrix.Rotation(math.radians(d), 4, ax).to_quaternion()
        th.keyframe_insert("rotation_quaternion", frame=f)
else:
    th.rotation_mode = "XYZ"
    for f, d in KEYS:
        th.rotation_euler[0] = math.radians(d)
        th.keyframe_insert("rotation_euler", index=0, frame=f)
sc.frame_start, sc.frame_end = 1, 60

sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"
sh.color_type = "TEXTURE"
sh.show_cavity = True
sh.show_backface_culling = False
sc.render.resolution_x, sc.render.resolution_y = 720, 860
for o in bpy.data.objects:
    o.hide_render = False

cam = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
sc.collection.objects.link(cam)
sc.camera = cam
cam.data.lens = 62
tgt = Vector((0.0, 0.03, 0.52))
VIEW = {"front": (1.35, 0.20, 0.62), "q": (0.95, 0.95, 0.60), "side": (0.15, 1.35, 0.60)}
dg = bpy.context.evaluated_depsgraph_get()
targets = [1, 34]
for f in range(1, max(targets) + 1):
    sc.frame_set(f)
    dg.update()
    if f not in targets:
        continue
    for vn in VIEWS:
        loc = VIEW[vn]
        cam.location = Vector(loc)
        cam.rotation_euler = (tgt - cam.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(outd, "%s_f%02d_%s.png" % (tag, f, vn))
        bpy.ops.render.render(write_still=True)
        print("TEXSHOT", sc.render.filepath)
