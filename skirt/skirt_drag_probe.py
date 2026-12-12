# -*- coding: utf-8 -*-
"""skirt_drag_probe.py — 「抬腿把裙子拖走多少」的逐顶点读数（blend 侧，不分 GBL）

为什么要有它（2026-12-11）：`skirt_collide.py` 只吃 GLB，而本仓的裙骨实验产物是 .blend；
而 `skirt_ab_qa.py` 要人工选点文件。要比较「原件 / 8 链裙骨 / 单链裙骨」同一个抬腿角下的
差别，只需要一件事：**裙顶点被腿带走了多少毫米**。

口径：
  - 只转一根腿骨（默认 L_Thigh），角度由参数给；不转骨盆 → 位移全部来自腿的带动；
  - 分带：把裙按 z 三等分（腰 0–1/3、中 1/3–2/3、摆 2/3–1），各带报 max/p50；
  - 位移用 evaluated mesh，含 armature 与其它 modifier；
  - 顺带出一张 workbench 侧视/正视拼图（抬腿姿态），便于肉眼复核。

用法:
  blender -b --factory-startup <blend> -P skirt_drag_probe.py -- <part> [bone] [deg] [out.png]
"""
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
part = argv[0] if argv else "tripo_part_7"
bone = argv[1] if len(argv) > 1 else "L_Thigh"
deg = float(argv[2]) if len(argv) > 2 else 70.0
out_png = argv[3] if len(argv) > 3 else None

ob = bpy.data.objects[part]
arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
sc = bpy.context.scene


def snapshot():
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = ob.evaluated_get(dg)
    m = ev.to_mesh()
    co = np.array([tuple(ob.matrix_world @ v.co) for v in m.vertices])
    ev.to_mesh_clear()
    return co


rest = snapshot()
_edges = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges], int)
_rest_len = np.linalg.norm(rest[_edges[:, 0]] - rest[_edges[:, 1]], axis=1)
_eok = _rest_len > 1e-6
z = rest[:, 2]
lo, hi = z.min(), z.max()
bands = [("腰", 0.0, 1 / 3), ("中", 1 / 3, 2 / 3), ("摆", 2 / 3, 1.0)]

import math  # noqa: E402

pb = arm.pose.bones[bone]
pb.rotation_mode = "XYZ"
pb.rotation_euler[0] = math.radians(deg)
bpy.context.view_layer.update()
posed = snapshot()
d = np.linalg.norm(posed - rest, axis=1) * 1000.0

print("DRAG part=%s bone=%s deg=%.0f verts=%d" % (part, bone, deg, len(d)))
print("DRAG all  max %.1fmm  p50 %.1fmm  mean %.1fmm" % (d.max(), np.percentile(d, 50), d.mean()))
for nm, a, b in bands:
    m = (z >= lo + (hi - lo) * a) & (z < lo + (hi - lo) * b + (1e-9 if b == 1.0 else 0))
    if m.any():
        print("DRAG band %s n=%d max %.1fmm p50 %.1fmm" % (nm, m.sum(), d[m].max(), np.percentile(d[m], 50)))

_pl = np.linalg.norm(posed[_edges[:, 0]] - posed[_edges[:, 1]], axis=1)[_eok] / _rest_len[_eok]
print("DRAG stretch p99 %.3fx  max %.3fx  (裙内边长伸长，>1.5 视为撕)" % (np.percentile(_pl, 99), _pl.max()))

if out_png:
    # 仅保留裙 + 腿壳，侧视出图（两格：rest / posed）
    keep = (part, "tripo_part_1", "tripo_part_2", "tripo_part_4")
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name not in keep:
            o.hide_render = True
    for o in keep:
        if o in bpy.data.objects:
            bpy.data.objects[o].hide_render = False
            bpy.data.objects[o].color = (0.62, 0.74, 0.88, 1) if o != part else (0.95, 0.80, 0.55, 1)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "OBJECT"
    sc.display.shading.show_cavity = True
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.97, 0.97, 0.98)
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_x, sc.render.resolution_y = 520, 640
    cam_d = bpy.data.cameras.new("C")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 0.62
    cam = bpy.data.objects.new("C", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.location = (1.2, 0, 0.42)
    cam.rotation_euler = (math.pi / 2, 0, math.pi / 2)
    bpy.ops.render.render(write_still=False)
    sc.render.filepath = out_png.replace(".png", "_posed.png")
    bpy.ops.render.render(write_still=True)
    pb.rotation_euler[0] = 0.0
    bpy.context.view_layer.update()
    sc.render.filepath = out_png.replace(".png", "_rest.png")
    bpy.ops.render.render(write_still=True)
    print("DRAG_PNG %s" % out_png.replace(".png", "_{rest,posed}.png"))
