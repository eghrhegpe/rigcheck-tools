"""翻转面可见性判定：对指定面做双向射线，判断是否被其他几何包住。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_flip_visible.py -- <f> <obj>:<face>[,<obj>:<face>...]

对每个面：从质心沿法线 +n / -n 各打一条射线，统计 3mm 内命中其他面的情况。
  both_hit  -> 被夹层包住（内部面，投影不可见）
  one_hit   -> 单侧贴合（贴在另一侧布面上）
  none      -> 两侧通透（真实可见）
"""
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ARGS = sys.argv[sys.argv.index("--") + 1:]
F = int(ARGS[0])
TARGETS = [t.split(":") for t in ARGS[1].split(",")]

bpy.context.scene.frame_set(F)
dg = bpy.context.evaluated_depsgraph_get()

verts, tris = [], []
for ob in bpy.data.objects:
    if ob.type != "MESH":
        continue
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    M = np.array(mw.to_3x3())
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ M.T + np.array(mw.translation)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    base = len(verts)
    verts.extend([Vector(p) for p in co])
    tris.extend([(base + int(a), base + int(b), base + int(c)) for a, b, c in tri.reshape(-1, 3)])
    ev.to_mesh_clear()

bvh = BVHTree.FromPolygons(verts, tris, all_triangles=True)

for obj, fi in TARGETS:
    ob = bpy.data.objects[obj]
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    M = np.array(mw.to_3x3())
    me.calc_loop_triangles()
    lt = me.loop_triangles[int(fi)]
    vs = [mw @ me.vertices[i].co for i in lt.vertices]
    ev.to_mesh_clear()
    cen = (vs[0] + vs[1] + vs[2]) / 3
    n = (vs[1] - vs[0]).cross(vs[2] - vs[0]).normalized()
    area = (vs[1] - vs[0]).cross(vs[2] - vs[0]).length * 0.5 * 1e6
    res = []
    for s in (1, -1):
        hit = bvh.ray_cast(cen + n * s * 1e-5, n * s, 0.003)
        res.append(hit[0] is not None)
    tag = "both_hit" if all(res) else ("one_hit" if any(res) else "none")
    print("VIS %s face=%s area=%.2fmm2 at f%d -> %s" % (obj, fi, area, F, tag))
