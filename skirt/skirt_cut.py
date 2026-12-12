"""skirt_cut.py — 程序化裁短/开衩：删掉裙面下半截或某个扇区，再把裙子重新挂到骨上

    blender -b <in.blend> --factory-startup -P skirt_cut.py -- <out.blend> ZCUT [VENT_DEG] [VENT_ZHI]
"""
import os
import sys
import math

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bmesh
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = argv[0]
zcut = float(argv[1])
vent = float(argv[2]) if len(argv) > 2 else 0.0
vzhi = float(argv[3]) if len(argv) > 3 else 0.545
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
head = arm.matrix_world @ arm.data.bones["L_Thigh"].head_local

for nm in ("tripo_part_7", "tripo_part_4"):
    ob = bpy.data.objects.get(nm)
    if not ob:
        continue
    mw = ob.matrix_world
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    kill = []
    for f in bm.faces:
        c = mw @ f.calc_center_median()
        if c.z < zcut:
            kill.append(f)
            continue
        if vent > 0 and c.z < vzhi:
            dx, dy = c.x - head.x, c.y - head.y
            # 单侧：只切 x>0（L_Thigh 侧）；0=正前，90=正侧，180=正后
            ang = math.degrees(math.atan2(dx, max(1e-6, dy)))
            lo = float(os.environ.get("VENT_LO", "0"))
            hi = float(os.environ.get("VENT_HI", "180"))
            if lo <= ang <= vent and ang <= hi:
                kill.append(f)
    if kill:
        bmesh.ops.delete(bm, geom=kill, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(me)
    bm.free()
    print("CUT %s faces_killed=%d left=%d" % (nm, len(kill), len(me.polygons)))
bpy.ops.wm.save_as_mainfile(filepath=out)
