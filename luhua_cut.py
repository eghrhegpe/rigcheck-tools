"""luhua_cut：验证「胯下跨侧桥边」是不是芦花 43–45mm 峰值的唯一根因。
沿 X=0 中轴 bisect，再把落在切面上的边 split_edges 撕开 → 左右腿彻底分开成两个壳。
只用于实验验证：切口不补面（薄壳会露内面），不写回源资产。
用法：blender -b --factory-startup -P luhua_cut.py -- <blend> <out.blend>
"""
import bpy
import bmesh
import sys
import numpy as np
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = a[0], a[1]
bpy.ops.wm.open_mainfile(filepath=SRC)
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
n0, f0 = len(me.vertices), len(me.polygons)

MW = ob.matrix_world.copy()
MWi = MW.inverted()
# 世界 X=0 平面换到局部空间（物件本身带旋转/缩放，直接给 (1,0,0) 会切歪）
pco = MWi @ Vector((0.0, 0.0, 0.0))
pno = (MWi.to_3x3() @ Vector((1.0, 0.0, 0.0))).normalized()
bm = bmesh.new()
bm.from_mesh(me)
bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                       plane_co=pco, plane_no=pno,
                       clear_inner=False, clear_outer=False)
seam = [e for e in bm.edges if all(abs((MW @ v.co).x) < 1e-4 for v in e.verts)]
bmesh.ops.split_edges(bm, edges=seam)
bm.to_mesh(me)
bm.free()
me.update()

# 连通壳计数：切前 1 个，切后应 >= 2
adj = [[] for _ in range(len(me.vertices))]
for e in me.edges:
    u, v = e.vertices
    adj[u].append(v)
    adj[v].append(u)
seen = np.zeros(len(me.vertices), dtype=bool)
comp = 0
for s in range(len(me.vertices)):
    if seen[s]:
        continue
    comp += 1
    st = [s]
    seen[s] = True
    while st:
        x = st.pop()
        for y in adj[x]:
            if not seen[y]:
                seen[y] = True
                st.append(y)
print("CUT verts %d->%d faces %d->%d seam_edges %d shells %d" % (
    n0, len(me.vertices), f0, len(me.polygons), len(seam), comp))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
