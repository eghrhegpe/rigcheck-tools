"""v1 全身姿态渲染：rest / 综合动态 / 弯腰屈膝，前视 + 3/4 视。

只做"骨头摆出去、网格跟不跟"的形状取证，不跑弹簧物理（spring 由引擎侧解算）。
绕世界轴转 bone：q_local = M_rest^-1 · R_world · M_rest，避免猜骨局部轴。
"""
import math
import os
import sys

import bpy
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
outdir = argv[0]
tag = argv[1] if len(argv) > 1 else "v1"
os.makedirs(outdir, exist_ok=True)

arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
bpy.context.view_layer.objects.active = arm


def rot_world(name, axis, deg):
    pb = arm.pose.bones.get(name)
    if not pb:
        print("MISS", name)
        return
    pb.rotation_mode = "QUATERNION"
    R = Matrix.Rotation(math.radians(deg), 4, axis)
    Mr = pb.bone.matrix_local.to_3x3().to_4x4()
    pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()


def clear():
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)


sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"
sc.display.shading.color_type = "SINGLE"
sc.display.shading.single_color = (0.78, 0.78, 0.78)
sc.render.resolution_x, sc.render.resolution_y = 420, 900
sc.render.film_transparent = False
if sc.world:
    sc.world.color = (0.06, 0.06, 0.06)

cam_data = bpy.data.cameras.new("c")
cam_data.type = "ORTHO"
cam_data.ortho_scale = 1.08
cam = bpy.data.objects.new("c", cam_data)
sc.collection.objects.link(cam)
sc.camera = cam

POSES = {
    "rest": [],
    "dyn": [("Head", "Z", 28), ("DEF-upper_arm.L", "Y", 60), ("DEF-upper_arm.R", "Y", -60),
            ("DEF-thigh.L", "X", 40), ("DEF-shin.L", "X", -40)],
    "bend": [("DEF-spine", "X", 15), ("DEF-thigh.L", "X", 45), ("DEF-shin.L", "X", -60),
             ("DEF-thigh.R", "X", 45), ("DEF-shin.R", "X", -60)],
}
# 角色朝 +X（foot 骨尾 +X），所以"正面"相机在 +X 侧往 −X 看
VIEWS = {"f": (3.0, 0.0, 0.5, (math.pi / 2, 0, math.pi / 2)),
         "q": (2.1, -2.1, 0.5, (math.pi / 2, 0, math.pi / 4))}

for pname, ops in POSES.items():
    clear()
    for b, ax, dg in ops:
        rot_world(b, ax, dg)
    bpy.context.view_layer.update()
    for vname, (x, y, z, rot) in VIEWS.items():
        cam.location = (x, y, z)
        cam.rotation_euler = rot
        sc.render.filepath = os.path.join(outdir, f"{tag}_{pname}_{vname}.png")
        bpy.ops.render.render(write_still=True)
        print("RENDER", sc.render.filepath)
clear()
