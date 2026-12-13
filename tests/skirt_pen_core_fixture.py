"""skirt_pen_core_fixture.py — 合成场景下验 `skirt_pen_core` 的口径（真 Blender 跑）

回答四件事：
  1) 闭合体 + 三轴射线：体内点量到最近面距、体外点为 0、髋平面以上被切掉；
  2) `bone_vertex_table` / `candidate_table`：只认 SKIRT-* 骨、z<0.56、w>0.05；
  3) `set_thigh` 按关键帧表线性插值（f=34 落满、f=60 回零）；
  4) `skirt_pen_fix_lib` 的 `snap`/`depths` 与直接调 core 逐位相同（旧 `L.*` API 没漂）。

退出码 0 = 全过；1 = 任一条 FAIL。`tests/test_skirt_pen_core.py` 用 blender 子进程调它。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/skirt")

import bpy
import numpy as np
from mathutils import Vector

import skirt_pen_core as core

FAIL = []


def ck(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + extra if extra else ""))
    if not cond:
        FAIL.append(name)


def clear():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)


def box(name, cx, levels=(0.45, 0.80, 0.95), r=0.05):
    verts, faces = [], []
    for z in levels:
        for dx, dy in ((-r, -r), (r, -r), (r, r), (-r, r)):
            verts.append((cx + dx, dy, z))
    faces = [(0, 1, 2, 3)[::-1]]
    for l in range(len(levels) - 1):
        b0, b1 = l * 4, (l + 1) * 4
        for i in range(4):
            faces.append((b0 + i, b0 + (i + 1) % 4, b1 + (i + 1) % 4, b1 + i))
    top = (len(levels) - 1) * 4
    faces.append((top, top + 1, top + 2, top + 3))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def panel(name, y, z0, z1, bones):
    verts, faces = [], []
    nx, nz = 6, 4
    for iz in range(nz):
        for ix in range(nx):
            verts.append((-0.24 + 0.48 * ix / (nx - 1), y, z0 + (z1 - z0) * iz / (nz - 1)))
    for iz in range(nz - 1):
        for ix in range(nx - 1):
            a = iz * nx + ix
            faces.append((a, a + 1, a + nx + 1, a + nx))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    gs = {b: (ob.vertex_groups.get(b) or ob.vertex_groups.new(name=b)) for b in set(bones)}
    for iz in range(nz):
        gs[bones[iz]].add(list(range(iz * nx, (iz + 1) * nx)), 1.0, "REPLACE")
    return ob


def build():
    clear()
    sc = bpy.context.scene
    adata = bpy.data.armatures.new("A")
    arm = bpy.data.objects.new("Rig", adata)
    sc.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = adata.edit_bones
    pelvis = eb.new("pelvis"); pelvis.head = (0, 0, 0.95); pelvis.tail = (0, 0, 1.02)
    th = eb.new("L_Thigh"); th.head = (0.09, 0, 0.92); th.tail = (0.09, 0, 0.50); th.parent = pelvis
    rt = eb.new("R_Thigh"); rt.head = (-0.09, 0, 0.92); rt.tail = (-0.09, 0, 0.50); rt.parent = pelvis
    root = eb.new("SKIRT-ROOT"); root.head = (0, 0, 0.95); root.tail = (0, 0, 0.90); root.parent = pelvis
    for i, z in enumerate((0.85, 0.72, 0.59)):
        b = eb.new("SKIRT-%02d" % (i + 1))
        b.head = (0, 0, z + 0.05); b.tail = (0, 0, z - 0.04); b.parent = root
    bpy.ops.object.mode_set(mode="OBJECT")

    box("tripo_part_1", 0.09)
    box("tripo_part_2", -0.09)
    panel("tripo_part_7", 0.02, 0.50, 0.86, ["SKIRT-03", "SKIRT-02", "SKIRT-01", "SKIRT-01"])
    panel("tripo_part_4", -0.02, 0.50, 0.86, ["SKIRT-03", "SKIRT-02", "SKIRT-01", "SKIRT-01"])

    arm.pose.bones["L_Thigh"].rotation_mode = "XYZ"
    arm.pose.bones["L_Thigh"].rotation_euler = (math.radians(45), 0, 0)
    bpy.context.view_layer.update()
    return arm


# ---- 1) 闭合体 + 深度
arm = build()
V, F = core.legs_snapshot([bpy.data.objects["tripo_part_1"]])[0]
h, d = np.array((0.09, 0.0, 0.92)), np.array((0.0, 0.0, -1.0))
tree = core.closed_tree(V, F, h, d)
ck("inside_center_5cm", abs(core.depth([tree], Vector((0.09, 0.0, 0.70))) - 0.05) < 1e-4,
   "%.5f" % core.depth([tree], Vector((0.09, 0.0, 0.70))))
ck("outside_zero", core.depth([tree], Vector((0.30, 0.0, 0.70))) == 0.0)
ck("above_plane_cut", core.depth([tree], Vector((0.09, 0.0, 1.10))) == 0.0)

# ---- 2) 权重表 / 候选表
chain = [pb.name for pb in arm.pose.bones if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"]
grp = core.bone_vertex_table([bpy.data.objects["tripo_part_7"]], chain)
ck("grp_has_bone", all(b is not None for b, w, z in grp["tripo_part_7"]))
cand = core.candidate_table([bpy.data.objects["tripo_part_7"]], grp)
ck("cand_z_lt_056", all(grp["tripo_part_7"][i][2] < 0.56 for i in cand[0][1]),
   "%d 点" % len(cand[0][1]))

# ---- 3) 大腿插值
axis = Vector((1, 0, 0))
pb = arm.pose.bones["L_Thigh"]
core.set_thigh(arm, "L_Thigh", axis, [(1, 0.0), (34, 90.0), (60, 0.0)], 34)
ck("thigh_full", abs(pb.rotation_quaternion.angle - math.radians(90)) < 1e-4,
   "%.4f" % pb.rotation_quaternion.angle)
core.set_thigh(arm, "L_Thigh", axis, [(1, 0.0), (34, 90.0), (60, 0.0)], 60)
ck("thigh_back_zero", abs(pb.rotation_quaternion.angle) < 1e-5)

# ---- 4) lib API 与 core 逐位相同
import skirt_pen_fix_lib as L  # 场景就绪后才能 import（要 ARMATURE）
sk_l, lg = L.snap()
sk_c = core.snap(L.SKIRT_OBJS)
ck("snap_parity", len(sk_l) == len(sk_c) and all(np.array_equal(a, b) for a, b in zip(sk_l, sk_c)))
d_l = L.depths(sk_l, lg)
d_c = core.depths(L.CAND, sk_c, lg, L.arm, L.LEGNAMES, L.WELD)
ck("depths_parity", all(np.array_equal(a, b) for a, b in zip(d_l, d_c)))
ck("depths_has_hit", max(float(x.max()) for x in d_l) > 1.0, "%.2fmm" % max(float(x.max()) for x in d_l))

# ---- 5) 径向
segs = [(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))]
rd = core.radial_dir(np.array([0.30, 0.0, 0.50]), segs)
ck("radial_plus_x", abs(rd[0] - 1.0) < 1e-6 and abs(rd[1]) < 1e-6,
   "%s" % np.round(rd, 4))
segs = core.leg_segments(arm, L.LEGNAMES)
ck("leg_segments_only_existing", len(segs) == 1, "%d（夹具只建了 L_Thigh）" % len(segs))

# ---- 6) 名字层：改名后重建候选集，读数不塌
import skirt_name_override as NO
_before = [len(c) for _, c in L.CAND]
bpy.data.objects["tripo_part_7"].name = "cloth_long"
bpy.data.objects["tripo_part_4"].name = "cloth_top"
bpy.data.objects["tripo_part_1"].name = "leg_L"
bpy.data.objects["tripo_part_2"].name = "leg_R"
chain, cand = NO.apply(L, bpy, ["cloth_long", "cloth_top"], ["leg_L", "leg_R"], ["L_Thigh"])
ck("names_rebuild_same", cand == _before, "%s vs %s" % (cand, _before))
_opts, _tag, _kv = NO.parse_argv(["TAGX", "THRESH=2.5", "--objs", "a,b"], ("--objs", "--legs"))
ck("parse_argv", _tag == "TAGX" and _kv["THRESH"] == "2.5" and _opts["--objs"] == "a,b" and _opts["--legs"] is None)
_keep, _fo = NO.pop_flags(["/tmp/o.blend", "45", "3", "3", "1", "--legs", "leg_L,leg_R"])
ck("pop_flags", _keep == ["/tmp/o.blend", "45", "3", "3", "1"] and _fo["--legs"] == "leg_L,leg_R")

print("RESULT", "PASS" if not FAIL else "FAIL", len(FAIL))
sys.exit(0 if not FAIL else 1)
