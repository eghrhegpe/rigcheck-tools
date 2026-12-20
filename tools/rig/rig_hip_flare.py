import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
# 髋圈径向外扩：把 z 带内的裙顶点沿「离开腿轴的水平方向」推出去 d 米
# 用法: blender -b <in> --factory-startup -P tools/rig/rig_hip_flare.py -- <out> ZLO ZHI D_MM [BONE]
import sys, os
import bpy
import numpy as np
from mathutils import Vector

argv = _argv()
out = argv[0]
zlo, zhi = float(argv[1]), float(argv[2])
d = float(argv[3]) / 1000.0
bone = argv[4] if len(argv) > 4 else "L_Thigh"
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
b = arm.data.bones[bone]
head = (arm.matrix_world @ b.head_local)
tail = (arm.matrix_world @ b.tail_local)
axis = (tail - head).normalized()
names = [x for x in (os.environ.get("PARTS") or "tripo_part_4,tripo_part_7").split(",") if x]
tot = 0
for nm in names:
    ob = bpy.data.objects.get(nm)
    if not ob:
        continue
    mw = ob.matrix_world
    for v in ob.data.vertices:
        p = mw @ v.co
        if not (zlo <= p.z <= zhi):
            continue
        rel = p - head
        t = max(0.0, min(1.0, rel.dot(axis) / (tail - head).length))
        radial = rel - axis * rel.dot(axis)
        if radial.length < 1e-5:
            continue
        # 中央带最强，两端衰减，避免出现台阶
        _m = os.environ.get("MODE", "mid")
        if _m == "flat":
            w = 1.0
        elif _m == "top":          # 越靠上越外扩：把腰口做成 A 字的起点
            w = max(0.0, (p.z - zlo) / max(1e-6, zhi - zlo))
        else:                       # mid：中间最强、两端衰减
            w = max(0.0, 1.0 - abs((p.z - 0.5 * (zlo + zhi)) / (0.5 * (zhi - zlo))))
        _ax = os.environ.get("AXIS", "radial")
        if _ax in ("x", "y"):
            # 沿世界轴「左右加宽」：以身体中线为界向外
            _c = 0.0
            _dir = Vector((1.0, 0.0, 0.0)) if _ax == "x" else Vector((0.0, 1.0, 0.0))
            _sgn = 1.0 if ((p - Vector((0, 0, 0))).dot(_dir) - _c) >= 0 else -1.0
            v.co = v.co + mw.inverted().to_3x3() @ (_dir * _sgn * d * w)
            tot += 1
            continue
        v.co = v.co + mw.inverted().to_3x3() @ (radial.normalized() * d * w)
        tot += 1
print("HIP_FLARE pushed=%d d=%.1fmm band=[%.3f,%.3f]" % (tot, d * 1000, zlo, zhi))
bpy.ops.wm.save_as_mainfile(filepath=out)
