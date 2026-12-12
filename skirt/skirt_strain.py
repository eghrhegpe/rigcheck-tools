"""skirt_strain.py — 布面应变：逐帧算裙区边长拉伸比 + 下摆位移（比"最大位移"更能识别撕布）

    blender -b <in.blend> --factory-startup -P skirt_strain.py -- <DEG> [local_x|hip]

输出 SKIRT_STRAIN max/p99.9/p99 拉伸、下摆最大位移、全裙最大位移、拉伸峰值帧。
"""
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import addon_utils
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
DEG = float(argv[0]) if argv else 90.0
AXIS = argv[1] if len(argv) > 1 else os.environ.get("AXIS", "hip")
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
arm.data.vrm_addon_extension.spring_bone1.enable_animation = True
th = arm.pose.bones["L_Thigh"]
KEYS = [(1, 0), (12, 0), (34, DEG), (52, DEG), (60, 0)]
if AXIS == "hip":
    from mathutils import Matrix, Vector
    M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
    ax = (M.inverted() @ Vector((0, -1, 0))).normalized()
    th.rotation_mode = "QUATERNION"
    for f, d in KEYS:
        th.rotation_quaternion = Matrix.Rotation(math.radians(d), 4, ax).to_quaternion()
        th.keyframe_insert("rotation_quaternion", frame=f)
else:
    th.rotation_mode = "XYZ"
    for f, d in KEYS:
        th.rotation_euler[0] = math.radians(d)
        th.keyframe_insert("rotation_euler", index=0, frame=f)
sc.frame_start, sc.frame_end = 1, 60
objs = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
dg = bpy.context.evaluated_depsgraph_get()


def snap():
    out = []
    for o in objs:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        out.append(np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64))
        ev.to_mesh_clear()
    return out


sc.frame_set(1)
dg.update()
V0 = snap()
E = []
for k, o in enumerate(objs):
    ok = V0[k][:, 2] <= 0.545
    for e in o.data.edges:
        a, b = e.vertices
        if ok[a] and ok[b]:
            E.append((k, a, b))
E = np.array(E)
L0 = np.array([np.linalg.norm(V0[k][b] - V0[k][a]) for k, a, b in E])
rows = []
for f in range(1, 61):
    sc.frame_set(f)
    dg.update()
    V = snap()
    r = np.array([np.linalg.norm(V[k][b] - V[k][a]) for k, a, b in E]) / np.maximum(L0, 1e-9)
    hem = [k for k in range(len(objs))]
    hm = np.concatenate([V[k][V0[k][:, 2] < 0.455] - V0[k][V0[k][:, 2] < 0.455] for k in hem])
    al = np.vstack([V[k] - V0[k] for k in hem])
    rows.append((f, r.max(), np.percentile(r, 99.9), np.percentile(r, 99),
                 np.linalg.norm(hm, axis=1).max() * 1000, np.linalg.norm(al, axis=1).max() * 1000,
                 (r > 1.5).sum(), (r > 2.0).sum()))
R = np.array(rows)
i = int(R[:, 1].argmax())
print("SKIRT_STRAIN edges=%d DEG=%.0f axis=%s max=%.2f p99.9=%.2f p99=%.2f 下摆=%.1fmm 全裙=%.1fmm 峰帧=%d"
      % (len(E), DEG, AXIS, R[i, 1], R[i, 2], R[i, 3], R[i, 4], R[i, 5], int(R[i, 0])))
print("SKIRT_STRAIN_E 峰帧 >1.5x 的边=%d   >2.0x 的边=%d  (总边 %d)" % (int(R[i, 6]), int(R[i, 7]), len(E)))
