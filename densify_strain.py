"""densify_strain.py：按应变自适应补环线——只补「抬脚后真的被拉长」的那几圈面。

为什么要有这支：`densify_band.py` 是按 z 带整段切（+18.6% 顶点）。实际上热区只占带内一小片，
按 z 切会连没应变的边一起切。这里先摆 40mm 抬脚姿态，量每条边的绝对增量（mm），只选超过
阈值的边（再向外扩 N 环，避免密度突变），切完恢复静止姿态再存盘。

用法：blender -b --factory-startup -P densify_strain.py -- <blend> <out.blend> \
        --side L --mm 40 --thresh 1.0 [--rings 1] [--cuts 1] [--xsign -1]
输出：DENSIFY_STRAIN {edges_hot, edges_sel, verts_before/after, faces_before/after, max_inc_mm}
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core import cli
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）
import bmesh
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


opt = cli.opt_in(argv)


SIDE = opt("--side", "L")
MM = opt("--mm", 40.0)
TH = opt("--thresh", 1.0)
RINGS = opt("--rings", 1)
CUTS = opt("--cuts", 1)
XSIGN = opt("--xsign", 0.0)  # 0 = 按本侧脚骨顶点自动定号

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == "MESH"
      and (o.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

PAR = [n for n in ("thigh_parent.L", "thigh_parent.R") if arm.pose.bones.get(n)]
stored = {n: arm.pose.bones[n].get("IK_FK") for n in PAR}
for n in PAR:
    arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



REST = snap()
ik = arm.pose.bones.get(f"foot_ik.{SIDE}")
if ik and MM:
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
bpy.context.view_layer.update()
CUR = snap()
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()

# 选网格：本侧脚/胫权重最多
target, best = None, -1
for m in ms:
    gi = {g.index for g in m.vertex_groups if g.name in (f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}")}
    if not gi:
        continue
    n = sum(1 for v in m.data.vertices if any(g.group in gi and g.weight > 0.2 for g in v.groups))
    if n > best:
        target, best = m, n
if target is None:
    print("NO_TARGET_MESH", file=sys.stderr)
    raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
mesh = target
me = mesh.data
eidx = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
l0 = np.linalg.norm(REST[mesh.name][eidx[:, 0]] - REST[mesh.name][eidx[:, 1]], axis=1)
l1 = np.linalg.norm(CUR[mesh.name][eidx[:, 0]] - CUR[mesh.name][eidx[:, 1]], axis=1)
inc = (l1 - l0) * 1000.0
mz = mesh.matrix_world
xs = np.array([(mz @ v.co).x for v in me.vertices])
if not XSIGN:
    # 自动定号：本侧脚骨权重>0.5 顶点的平均 x 符号（各件左右符号不一致，别硬编码）
    gi_foot = {g.index for g in mesh.vertex_groups if g.name == f"DEF-foot.{SIDE}"}
    fv = [v for v in me.vertices
          if any(g.group in gi_foot and g.weight > 0.5 for g in v.groups)]
    import strain_pick
    picked = strain_pick.pick_xsign(xs, [v.index for v in fv])
    XSIGN = picked["xsign"]
    if XSIGN is None:
        print("NO_FOOT_VERTS_CANNOT_PICK_SIDE", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    print(f"XSIGN_AUTO {SIDE} footn={picked['n']} pos={picked['pos']} neg={picked['neg']} "
          f"meanx={picked['mean']:.1f}mm xsign={XSIGN:+.0f}")
side_ok = (xs * XSIGN) > 0
hot = (inc >= TH) & side_ok[eidx[:, 0]] & side_ok[eidx[:, 1]]
sel = hot.copy()
# 外扩 N 环（按顶点邻接）
for _ in range(int(RINGS)):
    nb = np.zeros(len(me.vertices), dtype=bool)
    nb[eidx[sel, 0]] = True
    nb[eidx[sel, 1]] = True
    add = (nb[eidx[:, 0]] | nb[eidx[:, 1]]) & side_ok[eidx[:, 0]] & side_ok[eidx[:, 1]]
    sel = sel | add

vb, fb = len(me.vertices), len(me.polygons)
bpy.context.view_layer.objects.active = mesh
for o in bpy.data.objects:
    if o.select_get() and o != mesh and o.type == "MESH":
        o.select_set(False)
mesh.select_set(True)
bpy.context.tool_settings.mesh_select_mode = (False, True, False)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="DESELECT")
bm = bmesh.from_edit_mesh(me)
bm.edges.ensure_lookup_table()
for i, e in enumerate(bm.edges):
    e.select = bool(sel[i])
bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
bpy.ops.mesh.subdivide(number_cuts=CUTS, smoothness=0.0)
bpy.ops.object.mode_set(mode="OBJECT")

for n in PAR:
    if stored.get(n) is not None:
        arm.pose.bones[n]["IK_FK"] = stored[n]
bpy.ops.wm.save_as_mainfile(filepath=OUT)
rec = {"src": os.path.basename(SRC), "mesh": mesh.name, "side": SIDE, "xsign": XSIGN, "mm": MM, "thresh_mm": TH,
       "rings": RINGS, "cuts": CUTS, "edges_total": int(len(eidx)), "edges_hot": int(hot.sum()),
       "edges_sel": int(sel.sum()), "max_inc_mm": round(float(inc[side_ok[eidx[:, 0]]].max()), 2),
       "verts_before": vb, "verts_after": len(me.vertices),
       "faces_before": fb, "faces_after": len(me.polygons)}
print("DENSIFY_STRAIN", json.dumps(rec, ensure_ascii=False))
