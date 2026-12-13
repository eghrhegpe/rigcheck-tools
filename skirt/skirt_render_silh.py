"""正交轮廓渲染（透明底、只留裙件），用于跨版本轮廓叠图。

用法: blender -b <blend> --factory-startup -P skirt/skirt_render_silh.py -- <outdir> <tag> <frame> [VIEW] [CX CY CZ] [SCALE]

VIEW: front（默认，-Y 看向 +Y）/ left（-X 看向 +X）/ right（+X 看向 -X）
"""
import os
import sys

import bpy
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1:]
OUTDIR, TAG, FRAME = ARGS[0], ARGS[1], int(ARGS[2])
VIEW = ARGS[3] if len(ARGS) > 3 else "front"
C = Vector([float(x) for x in ARGS[4].split(",")]) if len(ARGS) > 4 else Vector((0.10, 0.05, 0.52))
SCALE = float(ARGS[5]) if len(ARGS) > 5 else 0.24
os.makedirs(OUTDIR, exist_ok=True)

DIRS = {"front": Vector((0.0, -1.0, 0.08)), "left": Vector((-1.0, 0.0, 0.08)),
        "right": Vector((1.0, 0.0, 0.08)), "v34": Vector((0.62, -0.72, 0.30))}
d = DIRS[VIEW].normalized()

SKIRT = {"tripo_part_7", "tripo_part_4"}
for ob in bpy.data.objects:
    if ob.type == "MESH" and ob.name not in SKIRT:
        ob.hide_render = True

cam_data = bpy.data.cameras.new("SCAM")
cam_data.type = "ORTHO"
cam_data.ortho_scale = SCALE
cam = bpy.data.objects.new("SCAM", cam_data)
bpy.context.scene.collection.objects.link(cam)
cam.location = C + d * 0.8
cam.rotation_euler = (C - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
bpy.context.scene.camera = cam

sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "FLAT"
sc.display.shading.color_type = "SINGLE"
sc.display.shading.single_color = (1.0, 1.0, 1.0)
sc.display.shading.show_shadows = False
sc.render.resolution_x = 900
sc.render.resolution_y = 900
sc.render.film_transparent = True
sc.frame_set(FRAME)
sc.render.filepath = os.path.join(OUTDIR, "silh_%s_f%02d_%s.png" % (TAG, FRAME, VIEW))
bpy.ops.render.render(write_still=True)
print("SILH", sc.render.filepath)
