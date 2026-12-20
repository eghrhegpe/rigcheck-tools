import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.scene_boot import open_rig_pair  # noqa: E402
from core.weight import vertex_weight_dict  # noqa: E402
import os
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from riglib import clear_pose  # noqa: E402
# Blender 侧同一姿态的形变读数（按三角形边长，规避 GLB 顶点分裂导致的边集差异）
import bpy, sys, math, numpy as np
a = _argv()
SRC, BONE, DEG = a[0], a[1], float(a[2])
arm, ob = open_rig_pair(SRC)
# 约束（Rigify 的 Copy Transforms）会覆盖 rotation_euler，等价性测试须先全部静音，
# 让 DEF 骨退化成纯 FK 链——这才和 GLB 里「直接改节点局部旋转」是同一语义
muted = 0
for pb in arm.pose.bones:
    for c in pb.constraints:
        if not c.mute:
            c.mute = True; muted += 1
print("MUTED constraints %d" % muted)
if "bbone1" in a:  # BBONE1 消融：把 B-Bone 段数压成 1，模拟引擎单节点语义
    for b in arm.data.bones: b.bbone_segments = 1
    print("ABLATE bbone_segments -> 1")
clear_pose(arm, keep_mode=True)

def snap():

    return vert_array(ob)   # 唯一实现：core/eval.py


R = snap()
from mathutils import Matrix
pb = arm.pose.bones[BONE]
_head = (arm.matrix_world @ pb.head).copy()
pb.matrix = (Matrix.Translation(_head) @ Matrix.Rotation(math.radians(DEG), 4, 'X')
             @ Matrix.Translation(-_head) @ pb.matrix)   # 世界轴绕骨 head，与 GLB 侧 delta 同语义
bpy.context.view_layer.update()
C = snap()
me0 = ob.data
me0.calc_loop_triangles()
tris = np.array([list(t.vertices) for t in me0.loop_triangles])
print("BL tris %d verts %d" % (len(tris), len(ob.data.vertices)))
nzg = np.zeros(len(ob.data.vertices), dtype=int)
for v in ob.data.vertices:
    nzg[v.index] = sum(1 for g in v.groups if g.weight > 0)
counts = [int((nzg == k).sum()) for k in (1, 2, 3, 4)] + [int((nzg >= 5).sum())]
print("INFLUENCES 1:%d 2:%d 3:%d 4:%d 5+:%d" % tuple(counts))
d = np.linalg.norm(C - R, axis=1) * 1000
tgt = np.array([-95.9, 0.7, 120.4]) / 1000.0
i = int(np.argmin(np.linalg.norm(R - tgt, axis=1)))
print("DISPCHK max %.2f  p99 %.2f  | v%d disp %.2f mm at (%.1f,%.1f,%.1f) vec(%.2f,%.2f,%.2f)" % (
    d.max(), np.percentile(d, 99), i, d[i], R[i][0]*1000, R[i][1]*1000, R[i][2]*1000,
    (C[i][0]-R[i][0])*1000, (C[i][1]-R[i][1])*1000, (C[i][2]-R[i][2])*1000))
_dump_path = os.path.join(tempfile.gettempdir(), "bl_disp.npz")
np.savez(_dump_path, pos=R * 1000.0, disp=(C - R) * 1000.0, w=nzg)
print("DUMP %s verts %d" % (_dump_path, len(R)))
ntr = len(tris)
incs = []
for i in range(3):
    a0, b0 = tris[:, i], tris[:, (i + 1) % 3]
    l0 = np.linalg.norm(R[a0] - R[b0], axis=1) * 1000
    l1 = np.linalg.norm(C[a0] - C[b0], axis=1) * 1000
    inc = l1 - l0
    inc[l0 < 2.0] = -1e9
    incs.append(inc)
allinc = np.concatenate(incs)
base = np.concatenate([tris[:, 0]] * 1)
o = np.argsort(-allinc)[:8]
print("BLENDER worst:")
for i in o:
    k, t = divmod(i, ntr)
    a0 = tris[t, k]
    print("   E %.2f l0 %.1f  A(%.1f,%.1f,%.1f)" % (allinc[i], np.linalg.norm(R[a0]-R[tris[t,(k+1)%3]])*1000,
          R[a0][0]*1000, R[a0][1]*1000, R[a0][2]*1000))
    v = a0
    gs = list(vertex_weight_dict(ob.data.vertices[v], ob.vertex_groups, 1e-4, 3).items())
    print("        " + "  ".join("%s %.2f" % t for t in sorted(gs, key=lambda x: -x[1])))
print("BLENDER max %.2f  p99 %.2f  p90 %.2f  p50 %.2f  >1mm:%d  n=%d" % (
    allinc.max(), np.percentile(allinc[allinc > -1e8], 99), np.percentile(allinc[allinc > -1e8], 90),
    np.percentile(allinc[allinc > -1e8], 50), int((allinc > 1).sum()), int((allinc > -1e8).sum())))
