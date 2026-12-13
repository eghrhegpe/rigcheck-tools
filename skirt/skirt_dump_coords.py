"""导出指定帧的裙件世界坐标（npz），供跨版本比对。

用法: blender -b <blend> --factory-startup -P skirt/skirt_dump_coords.py -- <out.npz> <frames>
"""
import sys
import bpy, numpy as np
A = sys.argv[sys.argv.index("--")+1:]
OUT, FR = A[0], [int(x) for x in A[1].split(",")]
OBJS = [n for n in ("tripo_part_7","tripo_part_4") if n in bpy.data.objects]
d = {}
for f in FR:
    bpy.context.scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    for n in OBJS:
        ob = bpy.data.objects[n]; ev = ob.evaluated_get(dg); me = ev.to_mesh()
        mw = ev.matrix_world; M = np.array(mw.to_3x3())
        co = np.empty(len(me.vertices)*3); me.vertices.foreach_get("co", co)
        d["%s_%d" % (n, f)] = co.reshape(-1,3) @ M.T + np.array(mw.translation)
        ev.to_mesh_clear()
np.savez_compressed(OUT, **d)
print("DUMP", OUT, len(d))
