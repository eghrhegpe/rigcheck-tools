# 摘自 rigcheck-binding/千恋万花-丛雨/绑定过程石山/asprobe/export_obj_solid.py（绑定区清空，2026-12-10 抽入工具仓）
# -*- coding: utf-8 -*-
"""把原版 obj 做成实心体：补洞 → 统一法线 → 体素重网格，导出 D。"""
# architecture: 工具下沉到 tools/glb 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import bpy, bmesh, numpy as np, math, os, json

SRC = r"D:\GameDev\assets-3d-model\千恋万花-丛雨\生成源（tripo3d-p2）\智能网格\丛雨-和服1.obj"
OUT = r"D:\GameDev\assets-3d-model\千恋万花-丛雨\.work\asprobe"

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=SRC)
objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
if len(objs) > 1:
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs: o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
o = bpy.context.scene.objects[0]
bpy.context.view_layer.objects.active = o

# 补洞 + 统一法线
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.fill_holes(sides=0)
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode='OBJECT')

bm = bmesh.new(); bm.from_mesh(o.data)
print("### after fill: verts", len(bm.verts), "faces", len(bm.faces),
      "boundary", sum(1 for e in bm.edges if len(e.link_faces) == 1),
      "volume %.5f m3" % bm.calc_volume(signed=True))
bm.free()

o.data.remesh_voxel_size = 0.010
o.data.remesh_voxel_adaptivity = 0.0
o.data.use_remesh_preserve_volume = True
bpy.ops.object.voxel_remesh()
bpy.context.view_layer.update()

bm = bmesh.new(); bm.from_mesh(o.data)
bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
bmesh.ops.triangulate(bm, faces=bm.faces[:])
mw = np.array(o.matrix_world, dtype=np.float64)
co = np.array([v.co[:] for v in bm.verts], dtype=np.float64)
co = (np.hstack([co, np.ones((len(co), 1))]) @ mw.T)[:, :3]
tris = np.array([[v.index for v in f.verts] for f in bm.faces], dtype=np.int32)
edges = np.array([[e.verts[0].index, e.verts[1].index] for e in bm.edges], dtype=np.int64)
vol = bm.calc_volume(signed=True)
bd = sum(1 for e in bm.edges if len(e.link_faces) == 1)
bm.free()

print("### solid: verts", len(co), "tris", len(tris), "boundary", bd, "volume %.5f m3" % vol)
print("### bbox", co.min(0).round(3), co.max(0).round(3))

# 统一转到骨架坐标系（绕 Z 90°）
th = math.radians(90)
R = np.array([[math.cos(th), -math.sin(th), 0], [math.sin(th), math.cos(th), 0], [0, 0, 1]])
co = co @ R.T
np.savez(os.path.join(OUT, "obj_D_solid.npz"), verts=co.astype(np.float32),
         tris=tris, edges=edges)
print("### saved, rotated bbox", co.min(0).round(3), co.max(0).round(3))
