"""导出裙骨动画键值到 JSON（供跨版本逐帧插值 / 预算投影）。

用法: blender -b <blend> --factory-startup -P skirt/skirt_dump_keys.py -- <out.json> [F0] [F1]
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import json
import sys

import bpy

A = sys.argv[sys.argv.index("--") + 1:]
OUT = A[0]
F0 = int(A[1]) if len(A) > 1 else 1
F1 = int(A[2]) if len(A) > 2 else 60
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
act = arm.animation_data.action


def all_fcurves(a):
    if hasattr(a, "layers") and len(a.layers):
        for st in a.layers[0].strips:
            for sl in a.slots:
                cb = st.channelbag(sl)
                if cb:
                    for fc in cb.fcurves:
                        yield fc
        return
    for fc in a.fcurves:
        yield fc


BONES = {"SKIRT-%d-%d" % (k, j) for k in range(8) for j in range(3)}
out = {}
for fc in all_fcurves(act):
    if fc.data_path.split('"')[1] not in BONES:
        continue
    if not (fc.data_path.endswith("rotation_quaternion") or fc.data_path.endswith("location")):
        continue
    bone = fc.data_path.split('"')[1]
    prop = "q" if fc.data_path.endswith("rotation_quaternion") else "l"
    for kp in fc.keyframe_points:
        f = int(round(kp.co[0]))
        if not (F0 <= f <= F1):
            continue
        out.setdefault(str(f), {}).setdefault(bone, {"q": [1.0, 0.0, 0.0, 0.0], "l": [0.0, 0.0, 0.0]})
        out[str(f)][bone][prop][fc.array_index] = float(kp.co[1])
write_json(OUT, out, ensure_ascii=True)
print("KEYS", OUT, len(out), "frames", flush=True)
