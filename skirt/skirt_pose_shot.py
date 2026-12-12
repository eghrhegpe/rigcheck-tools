"""skirt_pose_shot.py — 把裙摆固定姿势下（弹簧跑到稳态）的正面/侧面/斜前方打成图

    blender -b --factory-startup -P skirt_pose_shot.py -- <spring.blend> <outdir> [DEG=45] [TAG=x] [SPRING=1] [SETTLE=40]

用途：判定"露腿"到底是下摆露（看得见）还是腰线内穿（看不见）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
src, outd = argv[0], argv[1]


def arg(name, default):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, name, default, eq=True)


DEG = arg("DEG", 45.0)
TAG = arg("TAG", "s")
SPRING = arg("SPRING", 1)
SETTLE = arg("SETTLE", 40)
os.makedirs(outd, exist_ok=True)

if SPRING:
    import addon_utils
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
if SPRING:
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = True

th = arm.pose.bones["L_Thigh"]
th.rotation_mode = "XYZ"
th.rotation_euler[0] = math.radians(DEG)
for f in range(1, 34 + SETTLE + 1):
    sc.frame_set(f)

sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"
sh.color_type = "OBJECT"
sh.show_shadows = True
sh.show_cavity = True
sc.render.resolution_x, sc.render.resolution_y = 640, 860
sc.render.film_transparent = False
COL = {"tripo_part_7": (0.93, 0.42, 0.46, 1), "tripo_part_4": (0.80, 0.84, 0.92, 1),
       "tripo_part_1": (0.72, 0.68, 0.66, 1), "tripo_part_2": (0.72, 0.68, 0.66, 1),
       "tripo_part_3": (0.90, 0.86, 0.84, 1)}
for nm, c in COL.items():
    if nm in bpy.data.objects:
        bpy.data.objects[nm].color = c
for o in bpy.data.objects:
    if o.type == "MESH":
        o.hide_render = o.name not in COL

cam_d = bpy.data.cameras.new("c")
cam_d.type = "ORTHO"
cam_d.ortho_scale = 0.80
cam = bpy.data.objects.new("c", cam_d)
sc.collection.objects.link(cam)
sc.camera = cam
VIEWS = {"front": ((0, -2.0, 0.60), (math.pi / 2, 0, 0)),
         "side": ((2.0, 0, 0.60), (math.pi / 2, 0, math.pi / 2)),
         "q": ((-1.3, -1.5, 0.62), (math.pi / 2, 0, -0.72))}
for vn, (loc, rot) in VIEWS.items():
    cam.location = loc
    cam.rotation_euler = rot
    sc.render.filepath = os.path.join(outd, "%s_deg%d_%s.png" % (TAG, int(DEG), vn))
    bpy.ops.render.render(write_still=True)
print("SHOT_DONE %s deg=%d" % (TAG, DEG))
