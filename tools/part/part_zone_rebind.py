"""part_zone_rebind.py — 只对指定件按白名单重算距离权重（历史件 A/B 取证用）

    blender -b x.blend --python part_zone_rebind.py -- --part obi_bow_01 \
        --bones DEF-spine.001,DEF-spine.002,DEF-pelvis.L,DEF-pelvis.R --out y.blend
"""
import sys
from pathlib import Path
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools.weight import weight_rebind as wr
from rigcheck_util import parse_kv_argv
from core.scene_boot import pick_largest_armature  # noqa: E402

o = parse_kv_argv()
part = o.get("part", "obi_bow_01")
names = [b.strip() for b in o["bones"].split(",") if b.strip()]
out = o.get("out", "")
arm = pick_largest_armature()
mw = arm.matrix_world
seg = {b.name: (mw @ b.head_local, mw @ b.tail_local) for b in arm.data.bones}
ob = bpy.data.objects[part]
pts = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices], dtype=float)
plan = wr.plan_part(pts, names, seg, k=min(4, len(names)), power=4.0)
for g in list(ob.vertex_groups):
    ob.vertex_groups.remove(g)
groups = {}
for vi, lst in enumerate(plan):
    for n, w in lst:
        if w <= 0: continue
        if n not in groups: groups[n] = ob.vertex_groups.new(name=n)
        groups[n].add([vi], float(w), "REPLACE")
print("ZONEFIX", part, "verts", len(pts), "bones", names, "groups", len(groups))
if out:
    bpy.ops.wm.save_as_mainfile(filepath=out)
