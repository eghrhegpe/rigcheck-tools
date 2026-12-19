# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/uv_conncomp_20261202/tex_render_blender.py（绑定区清空，2026-12-10 抽入工具仓）
"""tex_render_blender.py — Blender 贴图渲染（正交全身 + 头部特写），用于目视判定贴图在模型上的表现。

用法: blender -b --python tex_render_blender.py -- <obj> <outdir> [--head]
注意：Blender 的 OBJ 导入把 Y-up 转成 Z-up，所以本脚本在 **Blender 空间** 里判断高度轴。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core.cli import payload as _argv  # noqa: E402

import riglib
import sys, os, math
import bpy
import mathutils

argv = _argv()
obj, outdir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
HEAD = "--head" in argv
def _opt(f, d=None):
    return argv[argv.index(f)+1] if f in argv else d
FOCUS = float(_opt("--focus", "0"))     # 高度分数 0=脚 1=头
ZOOM = float(_opt("--zoom", "0"))       # 视野 = ZOOM * H
os.makedirs(outdir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=obj)

objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
mn = mathutils.Vector((1e9,)*3); mx = mathutils.Vector((-1e9,)*3)
for o in objs:
    for c in o.bound_box:
        w = o.matrix_world @ mathutils.Vector(c)
        for i in range(3):
            mn[i] = min(mn[i], w[i]); mx[i] = max(mx[i], w[i])
ext = [mx[i]-mn[i] for i in range(3)]
up = int(max(range(3), key=lambda i: ext[i]))       # 高度轴（Blender 空间）
H = ext[up]
fwd = 0 if up != 0 else 1                            # 面朝轴：按「X 为正面」拍
right = [a for a in range(3) if a != up and a != fwd][0]
print("BBOX", list(mn), list(mx), "up_axis", "XYZ"[up], "H", H)

cam_data = bpy.data.cameras.new("cam")
cam = bpy.data.objects.new("cam", cam_data)
bpy.context.scene.collection.objects.link(cam)
bpy.context.scene.camera = cam
cam_data.type = 'ORTHO'
cam.rotation_euler = (math.radians(90), 0, math.radians(90))
cam.location = (mx[fwd]+3.0, (mn[1]+mx[1])/2, (mn[up]+mx[up])/2)
cam_data.ortho_scale = ext[right]*1.12

ld = bpy.data.lights.new("sun", 'SUN'); ld.energy = 3.0
lo = bpy.data.objects.new("sun", ld); bpy.context.scene.collection.objects.link(lo)
lo.rotation_euler = (math.radians(50), 0, math.radians(120))
w = bpy.data.worlds.new("w"); bpy.context.scene.world = w
w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.9, 0.9, 1)

sc = bpy.context.scene
sc.render.resolution_x = 1100; sc.render.resolution_y = 1100
sc.render.image_settings.file_format = 'PNG'
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = 16
sc.view_settings.view_transform = 'Standard'

def shoot(path):
    riglib.render_and_save(sc, path)

shoot(os.path.join(outdir, "blender_front.png"))

if ZOOM > 0:
    cam_data.ortho_scale = ZOOM*H
    cam.location = (mx[fwd]+3.0, (mn[1]+mx[1])/2, mn[up]+FOCUS*H)
    shoot(os.path.join(outdir, "blender_zoom.png"))

if HEAD:
    cam_data.ortho_scale = 0.34*H
    cam.location = (mx[fwd]+3.0, (mn[1]+mx[1])/2, mx[up]-0.12*H)
    shoot(os.path.join(outdir, "blender_head.png"))
