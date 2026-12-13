"""skirt_fix_smooth.py — 对已烘焙的裙骨关键帧做跨链平滑（压撕边）

    blender -b <baked.blend> --factory-startup -P skirt/skirt_fix_smooth.py -- <out.blend> [ALPHA=0.4] [ITERS=1]

撕裂发生在相邻链之间：一根骨被拉走、隔壁没动，中间那排边就被拉长。
这里把同一层（-0/-1/-2）上相邻链的修正量做环向平均，再按 alpha 混回去。
    q_new = slerp(q_old, avg(q_{k-1}, q_k, q_{k+1}), alpha)
修完必须重测：摊平会把布往外带，深度可能回升。
"""
import math
import os
import sys

import bpy
from mathutils import Quaternion

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
ALPHA = float(argv[1]) if len(argv) > 1 else 0.4
ITERS = int(argv[2]) if len(argv) > 2 else 1

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
act = arm.animation_data.action


def fcurves(a):
    try:
        return list(a.fcurves)
    except AttributeError:
        pass
    res = []
    for lay in a.layers:
        for st in lay.strips:
            for sl in a.slots:
                cb = st.channelbag(sl)
                if cb:
                    res += list(cb.fcurves)
    return res


FCS = fcurves(act)
# data_path: 'pose.bones["SKIRT-1-0"].rotation_quaternion'
data = {}
for fc in FCS:
    if not fc.data_path.endswith("rotation_quaternion"):
        continue
    name = fc.data_path.split('"')[1]
    if not name.startswith("SKIRT-") or name == "SKIRT-ROOT":
        continue
    d = data.setdefault(name, {})
    for kp in fc.keyframe_points:
        d.setdefault(int(round(kp.co[0])), [0.0, 0.0, 0.0, 0.0])[fc.array_index] = kp.co[1]

LEVELS = {}
for name in data:
    parts = name.split("-")
    if len(parts) != 3:
        continue
    LEVELS.setdefault(parts[2], []).append(name)
for j in LEVELS:
    LEVELS[j].sort(key=lambda n: int(n.split("-")[1]))
print("SMOOTH levels", {k: v for k, v in LEVELS.items()}, flush=True)


def q_of(name, f):
    v = data[name][f]
    q = Quaternion((v[0], v[1], v[2], v[3]))
    q.normalize()
    return q


for it in range(ITERS):
    for f in sorted(next(iter(data.values())).keys()):
        for j, names in LEVELS.items():
            if len(names) < 3:
                continue
            cur = {n: q_of(n, f) for n in names}
            new = {}
            for idx, n in enumerate(names):
                nb = [cur[n], cur[names[idx - 1]], cur[names[(idx + 1) % len(names)]]]
                # 用旋转向量平均（小角度足够），再和原值 slerp
                acc = [0.0, 0.0, 0.0]
                for q in nb:
                    ax, an = q.to_axis_angle()
                    acc[0] += ax.x * an
                    acc[1] += ax.y * an
                    acc[2] += ax.z * an
                acc = [x / len(nb) for x in acc]
                ang = math.sqrt(sum(x * x for x in acc))
                if ang < 1e-9:
                    avg = Quaternion((1, 0, 0, 0))
                else:
                    avg = Quaternion((acc[0] / ang, acc[1] / ang, acc[2] / ang), ang)
                new[n] = cur[n].slerp(avg, ALPHA)
            for n, q in new.items():
                data[n][f] = [q.w, q.x, q.y, q.z]

for fc in FCS:
    if not fc.data_path.endswith("rotation_quaternion"):
        continue
    name = fc.data_path.split('"')[1]
    if name not in data:
        continue
    for kp in fc.keyframe_points:
        f = int(round(kp.co[0]))
        if f in data[name]:
            kp.co[1] = data[name][f][fc.array_index]
            kp.handle_left[1] = kp.co[1]
            kp.handle_right[1] = kp.co[1]
    fc.update()

bpy.ops.wm.save_as_mainfile(filepath=out)
print("SMOOTH_SAVED", out, flush=True)
