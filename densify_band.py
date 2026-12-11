"""densify_band.py：给小腿带补环线（接缝峰值软化靠网格密度，不靠继续压权重）。

为什么要这支：`koharu_sym` 压到 2.37mm 后灰模侧视的硬折痕仍在——该带边长只有 10–12mm、
环数少，权重梯度再平滑也只能落在几根长边上。补环线的作用是让同一段位移摊到更多、更短的
边上，折痕才真正变软。

Edit-mode subdivide 会**自动插值顶点组权重**（这是 bmesh.ops 做不到的：新点没权重会掉到
地面），所以走 `bpy.ops.mesh.subdivide`。

用法：blender -b --factory-startup -P densify_band.py -- <blend> <out.blend> \
        --side L --zmin <mm> --zmax <mm> [--xsign -1|1] [--cuts 1]
输出：DENSIFY {verts_before, verts_after, faces_sub, zmin, zmax}
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core import cli
import json
import os
import sys

import bpy
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


opt = cli.opt_in(argv)


SIDE = opt("--side", "L")
ZMIN = opt("--zmin", 40.0)
ZMAX = opt("--zmax", 80.0)
XSIGN = opt("--xsign", -1.0)
CUTS = opt("--cuts", 1)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == "MESH"
      and (o.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

ankle = None
for bn in (f"ORG-foot.{SIDE}", f"DEF-foot.{SIDE}"):
    b = arm.data.bones.get(bn)
    if b:
        ankle = (arm.matrix_world @ b.head_local).z
        break
if ankle is None:
    print("NO_ANKLE", file=sys.stderr)
    raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
lo, hi = (ankle + ZMIN / 1000.0), (ankle + ZMAX / 1000.0)

# 只挑「本侧 + 本带」的网格
target = None
for m in ms:
    if m.vertex_groups.get(f"DEF-foot.{SIDE}") is None and m.vertex_groups.get(f"DEF-shin.{SIDE}") is None:
        continue
    gi = {g.index for g in m.vertex_groups if g.name in (f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}")}
    n = sum(1 for v in m.data.vertices
            if any(g.group in gi and g.weight > 0.2 for g in v.groups)
            and lo <= (m.matrix_world @ v.co).z <= hi
            and (m.matrix_world @ v.co).x * XSIGN > 0)
    if n and (target is None or n > target[1]):
        target = (m, n)
if target is None:
    print("NO_BAND_VERTS", file=sys.stderr)
    raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
mesh, n_band = target
mz = mesh.matrix_world
vb, fb = len(mesh.data.vertices), len(mesh.data.polygons)

bpy.context.view_layer.objects.active = mesh
for o in bpy.data.objects:
    if o.select_get() and o != mesh and o.type == "MESH":
        o.select_set(False)
mesh.select_set(True)
bpy.context.tool_settings.mesh_select_mode = (False, True, False)   # EDGE 模式：subdivide 认边选中
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="DESELECT")
import bmesh  # noqa: E402
bm = bmesh.from_edit_mesh(mesh.data)
for v in bm.verts:
    co = mz @ v.co
    v.select = (lo <= co.z <= hi) and (co.x * XSIGN) > 0
ANY = "--any" in argv     # 默认只切「两端都在带内」的边；--any 连跨带边一起切（峰值常骑在跨带边上）
for e in bm.edges:
    e.select = any(v.select for v in e.verts) if ANY else all(v.select for v in e.verts)
for f in bm.faces:
    f.select = all(v.select for v in f.verts)
bmesh.update_edit_mesh(mesh.data, loop_triangles=False, destructive=False)
bpy.ops.mesh.subdivide(number_cuts=CUTS, smoothness=0.0)
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.wm.save_as_mainfile(filepath=OUT)
rec = {"src": os.path.basename(SRC), "out": os.path.basename(OUT), "mesh": mesh.name,
       "side": SIDE, "zmin_mm": ZMIN, "zmax_mm": ZMAX, "ankle_z_mm": round(ankle * 1000, 1),
       "band_verts_sel": int(n_band), "verts_before": vb, "verts_after": len(mesh.data.vertices),
       "faces_before": fb, "faces_after": len(mesh.data.polygons), "cuts": CUTS, "any": ANY}
print("DENSIFY", json.dumps(rec, ensure_ascii=False))
