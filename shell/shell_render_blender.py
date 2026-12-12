# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/uv_conncomp_20261202/shell_render_blender.py（绑定区清空，2026-12-10 抽入工具仓）
"""shell_render_blender.py — 按连通壳染色渲染（无 UV 的白模也能看），并输出逐壳的高度/面积表。

用法: blender -b --python shell_render_blender.py -- <obj> <outdir>
输出: <outdir>/shells_front.png（前后两视）、<outdir>/shells.json（逐壳 lo/hi/面积，便于与本地编号对齐）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import riglib
import sys, os, json, math
import bpy
import bmesh
import mathutils

argv = sys.argv[sys.argv.index("--")+1:]
obj, outdir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
os.makedirs(outdir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=obj)

import colorsys
from rigcheck_util import write_json  # noqa: E402
info = []
mats = []
for o in [x for x in bpy.context.scene.objects if x.type == 'MESH']:
    bm = bmesh.new(); bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    seen = set(); comps = []; face_rank = {}
    for f in bm.faces:
        if f.index in seen: continue
        stack = [f]; comp = []
        seen.add(f.index)
        while stack:
            cur = stack.pop(); comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); stack.append(nf)
        comps.append(comp)
    # 面积与高度
    rows = []
    for ci, comp in enumerate(comps):
        ar = sum(f.calc_area() for f in comp)
        zmin = min((o.matrix_world @ v.co).z for f in comp for v in f.verts)
        zmax = max((o.matrix_world @ v.co).z for f in comp for v in f.verts)
        rows.append((ci, ar, zmin, zmax, len(comp)))
    rows.sort(key=lambda r: -r[1])
    for rank, (ci, ar, zmin, zmax, nf) in enumerate(rows):
        h = (zmax-zmin)/max(1e-9, 1.0)
        r, g, b = colorsys.hsv_to_rgb((rank*0.137) % 1.0, 0.75, 0.95)
        mat = bpy.data.materials.new("c%d" % rank); mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (r, g, b, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
        mats.append(mat)
        for f in comps[ci]:
            f.material_index = rank
            face_rank[f.index] = rank
    bm.to_mesh(o.data)
    bm.free()
    for mat in mats:
        o.data.materials.append(mat)
    for poly in o.data.polygons:
        poly.material_index = face_rank.get(poly.index, 0)
        info.append({"rank": rank, "faces": nf, "area": round(ar, 6),
                     "zmin": round(zmin, 4), "zmax": round(zmax, 4)})
mn = mathutils.Vector((1e9,)*3); mx = mathutils.Vector((-1e9,)*3)
for o in [x for x in bpy.context.scene.objects if x.type == 'MESH']:
    for c in o.bound_box:
        w = o.matrix_world @ mathutils.Vector(c)
        for i in range(3):
            mn[i] = min(mn[i], w[i]); mx[i] = max(mx[i], w[i])
ext = [mx[i]-mn[i] for i in range(3)]
def _opt(f, d=None):
    return argv[argv.index(f)+1] if f in argv else d
UPARG = _opt("--up", None)     # 'X'/'Y'/'Z'：显式高度轴（Blender 导入 OBJ **不**做 Y-up→Z-up 转换，
                               # 文件轴=Blender 轴；头件这类"宽度>高度"的件不能靠 argmax 猜）
FWDARG = _opt("--fwd", None)
up = "XYZ".index(UPARG) if UPARG else int(max(range(3), key=lambda i: ext[i]))
H = ext[up]
fwd = "XYZ".index(FWDARG) if FWDARG else (0 if up != 0 else 1)
right = [a for a in range(3) if a != up and a != fwd][0]

cam_data = bpy.data.cameras.new("cam"); cam = bpy.data.objects.new("cam", cam_data)
bpy.context.scene.collection.objects.link(cam); bpy.context.scene.camera = cam
cam_data.type = 'ORTHO'; # 相机朝向由 up/fwd 轴推出（不写死旋转）：view=-e_fwd, up=e_up, right=view×up
_view = [0.0, 0.0, 0.0]; _view[fwd] = -1.0
_upv = [0.0, 0.0, 0.0]; _upv[up] = 1.0
_right = [_view[1]*_upv[2]-_view[2]*_upv[1], _view[2]*_upv[0]-_view[0]*_upv[2], _view[0]*_upv[1]-_view[1]*_upv[0]]
_back = [-_view[0], -_view[1], -_view[2]]
M = mathutils.Matrix(((_right[0], _upv[0], _back[0], 0.0),
                      (_right[1], _upv[1], _back[1], 0.0),
                      (_right[2], _upv[2], _back[2], 0.0),
                      (0.0, 0.0, 0.0, 1.0)))
cam.rotation_euler = M.to_euler()
cam.location = (mx[fwd]+3.0, (mn[1]+mx[1])/2, (mn[up]+mx[up])/2)
cam_data.ortho_scale = ext[right]*1.12
ld = bpy.data.lights.new("sun", 'SUN'); ld.energy = 3.0
lo = bpy.data.objects.new("sun", ld); bpy.context.scene.collection.objects.link(lo)
lo.rotation_euler = (math.radians(50), 0, math.radians(120))
w = bpy.data.worlds.new("w"); bpy.context.scene.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.15, 0.15, 0.18, 1)
sc = bpy.context.scene
sc.render.resolution_x = 1200; sc.render.resolution_y = 1200
sc.render.image_settings.file_format = 'PNG'
sc.render.engine = 'BLENDER_EEVEE'
sc.view_settings.view_transform = 'Standard'

def shoot(path):
    riglib.render_and_save(sc, path)

shoot(os.path.join(outdir, "shells_front.png"))
cam.location = (mx[fwd]+3.0, (mn[1]+mx[1])/2, mx[up]-0.10*H)
cam_data.ortho_scale = 0.30*H
shoot(os.path.join(outdir, "shells_head.png"))

write_json(os.path.join(outdir, 'shells.json'), {'file': os.path.basename(obj), 'H': H, 'up': 'XYZ'[up], 'bbox': [list(mn), list(mx)], 'shells': info}, indent=1)
print("json →", os.path.join(outdir, "shells.json"))
