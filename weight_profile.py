"""weight_profile：量踝部「脚骨权重过渡带」宽度（mm），量化权重台阶。

做法：按 z 每 2mm 分箱，统计箱内脚骨权重均值 w；在 w=0.5 的穿越点附近
取 w 首次 ≤0.1 与 ≥0.9 的箱间距，即过渡带宽。带越窄，抬脚时接缝越陡。
用法：blender -b --factory-startup -P weight_profile.py -- <blend> [<out.json>]
"""
import json
import re
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
OUT = argv[1] if len(argv) > 1 else None
BIN = 2.0  # mm
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)]
FOOT = re.compile(r"(DEF-foot|foot\.|足首)")
res = {"file": SRC.split("/")[-1]}
for m in meshes:
    fg = [g.index for g in m.vertex_groups if FOOT.search(g.name)]
    if not fg:
        continue
    fset = set(fg)
    wm = arm.matrix_world.inverted() @ m.matrix_world
    for side, sign in (("L", 1), ("R", -1)):
        bins = {}
        arm_w = sum((arm.matrix_world @ b.head_local).x for b in arm.data.bones if FOOT.search(b.name)) or 1
        for v in m.data.vertices:
            p = wm @ v.co
            if p.x * sign < 0:
                continue
            w = sum(g.weight for g in v.groups if g.group in fset)
            if w <= 0:
                continue
            b = int((p.z * 1000) // BIN)
            bins.setdefault(b, []).append(w)
        if not bins:
            continue
        prof = [(b, sum(v) / len(v), len(v)) for b, v in sorted(bins.items()) if len(v) >= 3]
        cross = [i for i, (b, w, n) in enumerate(prof) if w >= 0.5]
        if not cross:
            res[side] = {"cross": None, "bins": len(prof)}
            continue
        ci = cross[0]
        lo = hi = ci
        while lo - 1 >= 0 and prof[lo - 1][1] > 0.1:
            lo -= 1
        while hi + 1 < len(prof) and prof[hi + 1][1] < 0.9:
            hi += 1
        res[side] = {"cross_z_mm": round(prof[ci][0] * BIN, 1),
                     "band_mm": round((prof[hi][0] - prof[lo][0] + 1) * BIN, 1),
                     "bins": len(prof),
                     "profile": [[round(p[0] * BIN, 1), round(p[1], 3)] for p in prof]}
print("WPROF", json.dumps(res, ensure_ascii=False))
if OUT:
    open(OUT, "w").write(json.dumps(res, ensure_ascii=False, indent=1))
