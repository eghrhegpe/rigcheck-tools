"""局部特写渲染：正交相机对准指定点，Workbench 实体着色（法线异常会显成暗斑）。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_render_zoom.py -- <outdir> <tag> <frames> [CX CY CZ] [SCALE]
"""
import os
import sys

import bpy
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1:]
OUTDIR, TAG, FRAMES = ARGS[0], ARGS[1], [int(x) for x in ARGS[2].split(",")]
C = Vector([float(x) for x in ARGS[3].split(",")]) if len(ARGS) > 3 else Vector((0.10, 0.05, 0.52))
SCALE = float(ARGS[4]) if len(ARGS) > 4 else 0.16
os.makedirs(OUTDIR, exist_ok=True)

cam_data = bpy.data.cameras.new("ZCAM")
cam_data.type = "ORTHO"
cam_data.ortho_scale = SCALE
cam = bpy.data.objects.new("ZCAM", cam_data)
bpy.context.scene.collection.objects.link(cam)
# 右前 45°，略高于目标
d = Vector((0.62, -0.72, 0.30))
cam.location = C + d * 0.8
direction = (C - cam.location).normalized()
cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
bpy.context.scene.camera = cam

sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"
sc.display.shading.color_type = "SINGLE"
sc.display.shading.single_color = (0.78, 0.78, 0.80)
sc.display.shading.show_shadows = False
sc.display.shading.show_cavity = True
sc.render.resolution_x = 700
sc.render.resolution_y = 700
sc.render.film_transparent = False
if sc.world is None:
    sc.world = bpy.data.worlds.new("ZW")
sc.world.color = (0.05, 0.05, 0.05)

for f in FRAMES:
    sc.frame_set(f)
    sc.render.filepath = os.path.join(OUTDIR, "%s_f%02d_zoom.png" % (TAG, f))
    bpy.ops.render.render(write_still=True)
    print("ZOOM", sc.render.filepath)
