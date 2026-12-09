"""gap_offset.py — 单层壳的安全间隙预补偿（不引入碰撞/解算）

为什么：巫女服是**单层壳**，裙面与腿在同一空间，静止不穿是因为刚好贴着；
一摆姿势就 z-fight / 穿出。工业做法是给非零间隙：布件沿径向外推 3mm、
腿沿径向内缩 1.5mm → 4.5mm 净空，零成本、纯几何、可复现。

用法：blender -b x_geo_parts.blend --python gap_offset.py -- --out y.blend
      [--cloth 0.003] [--leg 0.0015] [--above 0.60]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bpy
import numpy as np
from mathutils import Vector
from rigcheck_util import parse_kv_argv

o = parse_kv_argv()
out = Path(o.get("out") or (bpy.data.filepath and bpy.data.filepath.replace(".blend", "_gap.blend")) or "gap.blend").resolve()
cloth_d = float(o.get("cloth", 0.003))
leg_d = float(o.get("leg", 0.0015))
above = float(o.get("above", 0.60))     # 相对身高：只处理腰线以下，别把胸/腰推开

meshes = [x for x in bpy.context.scene.objects if x.type == "MESH"]
co_all = np.concatenate([np.array([(x.matrix_world @ v.co)[:] for v in x.data.vertices])
                         for x in meshes])
z0, z1 = co_all[:, 2].min(), co_all[:, 2].max()
H = max(1e-9, z1 - z0)
cut = z0 + above * H
moved = {"cloth": 0, "leg": 0}
for ob in meshes:
    name = ob.name.split(".")[0]
    if not (name.startswith("cloth_long") or name.startswith("leg_") or name == "leg"):
        continue
    sign = 1.0 if name.startswith("cloth_long") else -1.0
    dist = cloth_d if sign > 0 else leg_d
    mw = ob.matrix_world
    for v in ob.data.vertices:
        w = mw @ v.co
        if w.z > cut:
            continue
        r = np.array([w.x, w.y, 0.0])
        n = float(np.linalg.norm(r))
        if n < 1e-6:
            continue
        d = sign * dist * (r / n)
        v.co += mw.inverted().to_3x3() @ Vector((float(d[0]), float(d[1]), 0.0))
        moved["cloth" if sign > 0 else "leg"] += 1
    ob.data.update()
bpy.ops.wm.save_as_mainfile(filepath=str(out))
print(f"GAP cloth=+{cloth_d*1000:.1f}mm leg=-{leg_d*1000:.1f}mm moved={moved}")
