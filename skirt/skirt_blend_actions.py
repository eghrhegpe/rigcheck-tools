"""Blend two baked skirt-correction actions per frame (quaternion slerp, weight w).

Used to walk the trade-off line between two accepted/rejected builds without re-solving:
w=0 -> build A, w=1 -> build B. Geometry/weights/rig untouched.

usage: blender -b <A.blend> -P skirt_blend_actions.py -- <out.blend> <B.blend> <w>
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-14）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import bpy, sys    # noqa: E402
from skirt_action_util import fcurves_of  # noqa: E402  唯一实现（2026-12-14）
from mathutils import Quaternion

argv = sys.argv[sys.argv.index('--') + 1:]
OUT, BB, W = argv[0], argv[1], float(argv[2])




def act_of():
    for o in bpy.data.objects:
        ad = o.animation_data
        if ad and ad.action and ad.action.name.startswith('skirt_correction'):
            return ad.action
    raise SystemExit('no action')


# A = current file
actA = act_of()
fcsA = fcurves_of(actA)
A = {(f.data_path, f.array_index): [k.co[1] for k in f.keyframe_points] for f in fcsA}
FA = {(f.data_path, f.array_index): [round(k.co[0], 4) for k in f.keyframe_points] for f in fcsA}

bpy.ops.wm.open_mainfile(filepath=BB)
actB = act_of()
fcsB = fcurves_of(actB)
B = {(f.data_path, f.array_index): [k.co[1] for k in f.keyframe_points] for f in fcsB}
FB = {(f.data_path, f.array_index): [round(k.co[0], 4) for k in f.keyframe_points] for f in fcsB}

paths = {}
for (p, i) in A:
    paths.setdefault(p, []).append(i)

written = 0
for p, idxs in paths.items():
    if p.endswith('rotation_quaternion'):
        n = min(len(A[(p, 0)]), len(B[(p, 0)]))
        for k in range(n):
            qa = Quaternion([A[(p, i)][k] for i in range(4)])
            qb = Quaternion([B[(p, i)][k] for i in range(4)])
            if qa.dot(qb) < 0:
                qb = Quaternion([-x for x in qb])
            q = qa.slerp(qb, W)
            for i in range(4):
                key = (p, i)
                if key not in A or k >= len(A[key]):
                    continue
                fc = None
                for f in fcsB:
                    if f.data_path == p and f.array_index == i:
                        fc = f
                        break
                if fc is None:
                    continue
                for kp in fc.keyframe_points:
                    if abs(kp.co[0] - FA[key][k]) < 1e-4:
                        kp.co[1] = kp.handle_left[1] = kp.handle_right[1] = q[i]
                        written += 1
                        break
    elif p.endswith('location') or p.endswith('scale'):
        for i in idxs:
            key = (p, i)
            if key not in A or key not in B:
                continue
            n = min(len(A[key]), len(B[key]))
            for k in range(n):
                v = A[key][k] * (1 - W) + B[key][k] * W
                fc = None
                for f in fcsB:
                    if f.data_path == p and f.array_index == i:
                        fc = f
                        break
                if fc is None:
                    continue
                for kp in fc.keyframe_points:
                    if abs(kp.co[0] - FA[key][k]) < 1e-4:
                        kp.co[1] = kp.handle_left[1] = kp.handle_right[1] = v
                        written += 1
                        break

for fc in fcsB:
    for kp in fc.keyframe_points:
        kp.interpolation = 'BEZIER'
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print('ABLEND_SAVED %s w=%.2f keys=%d' % (OUT, W, written))
