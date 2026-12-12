"""skirt_leg_gradient.py — 按「方位 × 高度」做渐变跟随腿骨（不撕布的前提是渐变足够宽）

    blender -b <in.blend> --factory-startup -P skirt_leg_gradient.py -- <out.blend> [ZLO=0.44] [ZHI=0.545] [FMAX=0.9]

思路：漏点不在「离腿太近」，而在「布只跟了 52%、腿走了 100%」，布被拖进腿里。
把跟随做成宽渐变：腰口 0 → z=ZLO 处 FMAX，方位按 y 平滑分侧（+y 跟 L_Thigh，−y 跟 R_Thigh），
避免此前 W=0.45/1.0 那种「一小圈硬焊 → 27–54 倍拉伸」。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
out = a[0]
ZLO = float(a[1]) if len(a) > 1 else 0.44
ZHI = float(a[2]) if len(a) > 2 else 0.545
FMAX = float(a[3]) if len(a) > 3 else 0.9
YSPLIT = float(os.environ.get("YSPLIT", "0.035"))   # 左右过渡半宽
TOPBAND = float(os.environ.get("TOPBAND", "0.0"))   # >0 时 ZHI 以上再留 TOPBAND 米不跟


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
TH = {}
for side, nm in (("L", "L_Thigh"), ("R", "R_Thigh")):
    b = arm.data.bones.get(nm)
    if b:
        TH[side] = (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)

touched = 0
for nm in ("tripo_part_7", "tripo_part_4"):
    ob = bpy.data.objects.get(nm)
    if not ob:
        continue
    mw = ob.matrix_world
    for side, bn in (("L", "L_Thigh"), ("R", "R_Thigh")):
        if bn not in ob.vertex_groups:
            ob.vertex_groups.new(name=bn)
    for v in ob.data.vertices:
        p = mw @ v.co
        if not (ZLO <= p.z <= ZHI):
            continue
        h = smooth((ZHI - p.z) / max(1e-6, ZHI - ZLO))
        sL = smooth((p.y + YSPLIT) / (2 * YSPLIT))
        sR = 1.0 - sL
        fL = FMAX * h * sL
        fR = FMAX * h * sR
        if fL + fR < 1e-4:
            continue
        keep = 1.0 - (fL + fR)
        for g in list(v.groups):
            ob.vertex_groups[g.group].add([v.index], g.weight * keep, "REPLACE")
        ob.vertex_groups["L_Thigh"].add([v.index], fL, "REPLACE")
        ob.vertex_groups["R_Thigh"].add([v.index], fR, "REPLACE")
        touched += 1
print("GRAD touched=%d z=[%.3f,%.3f] FMAX=%.2f YSPLIT=%.3f" % (touched, ZLO, ZHI, FMAX, YSPLIT))
bpy.ops.wm.save_as_mainfile(filepath=out)
