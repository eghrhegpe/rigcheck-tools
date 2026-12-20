"""穿透探针（薄壳，算法在 penetration_util.py）。

不查缝，查"两层互相穿过"：rest 下 A 顶点到 B 表面有向距离 ≈ 0，
摆姿势后同一材质点（rest 三角形重心坐标带过去）的有向距离变号 = 穿透。
判别力在 hair 类（好件 1 对 / 坏件 16–17 对），见 docs/1067。

用法：
  blender -b <blend> -P penetration_probe.py -- [--near 0.0015] [--json out.json]
"""
import os, sys, json
import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from core import mesh_penetration_util as pu      # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
NEAR = float(argv[argv.index("--near") + 1]) if "--near" in argv else 0.0015
OUT = argv[argv.index("--json") + 1] if "--json" in argv else None
PLAN = [("DEF-upper_arm.L", 60.0, 0.0), ("DEF-upper_arm.L", -60.0, 0.0),
        ("DEF-upper_arm.R", 60.0, 0.0), ("DEF-thigh.L", 45.0, 0.0)]

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
if arm is None:
    print("[pen] 无骨架"); sys.exit(1)

R, T = pu.rest_state(arm, meshes)
L = pu.build_links(R, T, NEAR)
print("[pen] 件数 %d｜rest 贴合点对 %d（≤%.1fmm）" % (len(meshes), len(L["A"]), NEAR * 1000))

rows = pu.cells(arm, meshes, L, T, PLAN)
for c in rows:
    b = c["by_klass"]
    print("[pen] %s x=%+.0f｜变号 %4d 对｜max %6.2fmm｜>1mm %3d｜hair %2d skin %2d cloth %2d｜最差 %s"
          % (c["bone"], c["x"], c["flips"], c["max_mm"], c["over1mm"],
             b["hair"], b["skin"], b["cloth"], " ↔ ".join(map(str, c["worst"][:2])) if c["worst"] else "-"))

v, s = pu.verdict(rows)
print("[pen] hair 类变号 %d 对（阈值 %d）→ %s｜总变号 %d" % (s["hair"], s["limit"], v, s["total"]))
if OUT:
    write_json(OUT, {"pairs": int(len(L["A"])), "verdict": v, **s}, indent=1)
