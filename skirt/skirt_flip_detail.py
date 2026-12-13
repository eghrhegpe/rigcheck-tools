"""翻转面细节：定位哪些面在相邻帧间方向反转，输出面积/位置/邻域一致性。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_flip_detail.py -- <tag> <f0,f1,..> [OBJ]
"""
import sys

import bpy
import numpy as np

ARGS = sys.argv[sys.argv.index("--") + 1:]
TAG = ARGS[0]
FRAMES = [int(x) for x in ARGS[1].split(",")]
OBJS = ARGS[2:] or [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]


def frame(f, n):
    bpy.context.scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ob = bpy.data.objects[n]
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
    tri = tri.reshape(-1, 3)
    p0, p1, p2 = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    area = np.linalg.norm(cr, axis=1) * 0.5 * 1e6
    fn = cr / (np.linalg.norm(cr, axis=1, keepdims=True) + 1e-12)
    cen = (p0 + p1 + p2) / 3.0
    ev.to_mesh_clear()
    return dict(tri=tri, area=area, fn=fn, cen=cen)


def ang(a, b):
    return np.degrees(np.arccos(np.clip((a * b).sum(-1), -1, 1)))


for n in OBJS:
    print("== OBJ", n)
    seq = {f: frame(f, n) for f in sorted(set(FRAMES + [f - 1 for f in FRAMES]))}
    for f in FRAMES:
        a, b = seq[f - 1], seq[f]
        d = ang(a["fn"], b["fn"])
        idx = np.where(d > 90)[0]
        if not len(idx):
            continue
        print("-- f%02d flipped=%d" % (f, len(idx)))
        for i in idx[:8]:
            # 邻域一致性：共享顶点的其他面是否也翻了
            vs = b["tri"][i]
            nb = np.where(np.any(np.isin(b["tri"], vs), axis=1))[0]
            nb = nb[nb != i]
            print("   face %d area=%.3f->%.3f mm2  d=%.0f deg  cen=(%.3f,%.3f,%.3f)  ring_flip=%d/%d"
                  % (i, a["area"][i], b["area"][i], d[i],
                     b["cen"][i][0], b["cen"][i][1], b["cen"][i][2],
                     int((d[nb] > 90).sum()), len(nb)))
        print("   area stats flipped: min=%.3f max=%.3f mm2   all-mesh min=%.3f"
              % (b["area"][idx].min(), b["area"][idx].max(), b["area"].min()))
