"""位移热力渲染：按"相对基线件的顶点位移"着色，看布面被推出多少、推在哪。

用法: blender -b <blend> --factory-startup -P skirt/skirt_disp_heat.py -- <base.npz> <tag> <frame> <out.png> [CX CY CZ] [SCALE] [MAXMM]

色标：0mm 深蓝 → 3mm 青 → 8mm 绿 → 14mm 黄 → 20mm 橙 → ≥MAXMM 红
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:]
BASE_NPZ, TAG, FRAME, OUT = A[0], A[1], int(A[2]), A[3]
C = Vector([float(x) for x in A[4].split(",")]) if len(A) > 4 else Vector((0.10, 0.05, 0.52))
SCALE = float(A[5]) if len(A) > 5 else 0.16
MAXMM = float(A[6]) if len(A) > 6 else 22.0
base = np.load(BASE_NPZ)
OBJS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]

STOPS = [(0.0, (20, 30, 90)), (0.14, (0, 120, 170)), (0.36, (0, 175, 90)),
         (0.64, (240, 205, 40)), (0.9, (245, 130, 30)), (1.0, (225, 40, 40))]


def ramp(t):
    t = max(0.0, min(1.0, t))
    for i in range(len(STOPS) - 1):
        a, ca = STOPS[i]
        b, cb = STOPS[i + 1]
        if a <= t <= b:
            k = (t - a) / (b - a)
            return tuple(((ca[j] * (1 - k) + cb[j] * k) / 255.0) ** 2.2 for j in range(3))
    return tuple((c / 255.0) ** 2.2 for c in STOPS[-1][1])


sc = bpy.context.scene
sc.frame_set(FRAME)
dg = bpy.context.evaluated_depsgraph_get()
for n in OBJS:
    k = "%s_%d" % (n, FRAME)
    if k not in base:
        print("HEAT missing", k)
        continue
    ob = bpy.data.objects[n]
    me = ob.data
    lay = me.color_attributes.get("Col") or me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    ev = ob.evaluated_get(dg)
    co = np.empty(len(ev.data.vertices) * 3)
    ev.data.vertices.foreach_get("co", co)
    mw = ev.matrix_world
    M = np.array(mw.to_3x3())
    P = co.reshape(-1, 3) @ M.T + np.array(mw.translation)
    d = np.linalg.norm(P - base[k], axis=1) * 1000.0
    for i, dd in enumerate(d):
        c = ramp(dd / MAXMM)
        lay.data[i].color = (c[0], c[1], c[2], 1.0)

for ob in bpy.data.objects:
    if ob.type == "MESH" and ob.name not in OBJS:
        ob.hide_render = True

cam_data = bpy.data.cameras.new("HCAM")
cam_data.type = "ORTHO"
cam_data.ortho_scale = SCALE
cam = bpy.data.objects.new("HCAM", cam_data)
sc.collection.objects.link(cam)
d = Vector((0.62, -0.72, 0.30)).normalized()
cam.location = C + d * 0.8
cam.rotation_euler = (C - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
sc.camera = cam
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"
sc.display.shading.color_type = "VERTEX"
sc.display.shading.show_shadows = False
sc.display.shading.show_cavity = True
sc.render.resolution_x = 800
sc.render.resolution_y = 800
sc.render.film_transparent = False
if sc.world is None:
    sc.world = bpy.data.worlds.new("HW")
sc.world.color = (0.06, 0.06, 0.07)
sc.render.filepath = OUT
bpy.ops.render.render(write_still=True)
print("HEAT", OUT, flush=True)
