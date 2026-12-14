"""Penetration-repair bridge: taper the correction onto the frames adjacent to
the repaired block so the clip does not enter/leave the corrected range with a
velocity step.

Only the frames that actually penetrate get moved by the solver, so the first and
last corrected frames sit next to untouched ones -> a local velocity/acceleration
step at the block edges. This writes a partial copy (weight w) of the correction
onto the neighbour frame. Geometry, weights, rig and spring params untouched.

usage: blender -b <base.blend> -P skirt_bridge_edges.py -- <out.blend> <corr.blend> "b:n:w,b:n:w,..."
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-14）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import bpy, sys    # noqa: E402
from skirt_action_util import fcurves_of  # noqa: E402  唯一实现（2026-12-14）
from mathutils import Quaternion

argv = sys.argv[sys.argv.index('--') + 1:]
OUT, CORR, SPEC = argv[0], argv[1], argv[2]
PAIRS = [tuple(int(x) if i < 2 else float(x) for i, x in enumerate(it.split(':')))
         for it in SPEC.split(',')]




def get_action():
    for o in bpy.data.objects:
        ad = o.animation_data
        if ad and ad.action and ad.action.name.startswith('skirt_correction'):
            return o, ad.action
    raise SystemExit('no skirt_correction action')


def snap(fcs, frame):
    return {(fc.data_path, fc.array_index): fc.evaluate(frame) for fc in fcs}


# pass 1: base
bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)
obj, act = get_action()
base_fcs = fcurves_of(act)
need = sorted({f for b, n, w in PAIRS for f in (b, n)})
base = {f: snap(base_fcs, f) for f in need}

# pass 2: corrected
bpy.ops.wm.open_mainfile(filepath=CORR)
obj, act = get_action()
corr_fcs = fcurves_of(act)
cur = {f: snap(corr_fcs, f) for f in need}
path_fc = {}
for fc in corr_fcs:
    path_fc[(fc.data_path, fc.array_index)] = fc


def put(path, idx, frame, val):
    fc = path_fc[(path, idx)]
    for k in fc.keyframe_points:
        if abs(k.co[0] - frame) < 1e-4:
            k.co[1] = k.handle_left[1] = k.handle_right[1] = val
            return
    fc.keyframe_points.insert(frame, val, options={'FAST'})
    return


written = 0
paths = {}
for (path, idx) in base[need[0]]:
    paths.setdefault(path, []).append(idx)

for b, n, w in PAIRS:
    for path, idxs in paths.items():
        if path.endswith('rotation_quaternion'):
            dq = [cur[b][(path, i)] - base[b][(path, i)] for i in range(4)]
            if max(abs(x) for x in dq) < 1e-7:
                continue
            qb_base = Quaternion([base[b][(path, i)] for i in range(4)])
            qb_corr = Quaternion([cur[b][(path, i)] for i in range(4)])
            if qb_corr.dot(qb_base) < 0:
                qb_corr = Quaternion([-x for x in qb_corr])
            part = Quaternion().slerp(qb_base.rotation_difference(qb_corr), w)
            q_new = Quaternion([base[n][(path, i)] for i in range(4)]) @ part
            for i in range(4):
                put(path, i, n, q_new[i])
                written += 1
        elif path.endswith('location'):
            for i in idxs:
                d = cur[b][(path, i)] - base[b][(path, i)]
                if abs(d) < 1e-7:
                    continue
                put(path, i, n, base[n][(path, i)] + w * d)
                written += 1

bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print('BRIDGE_SAVED %s pairs=%d keys=%d' % (OUT, len(PAIRS), written))
