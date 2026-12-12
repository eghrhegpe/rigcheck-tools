"""skirt_panel_split.py — 把裙前一片拆成独立网格对象，并让它单独跟随同侧大腿

    blender -b <in.blend> --factory-startup -P skirt/skirt_panel_split.py -- <out.blend> [A0=-55] [A1=75] [F=1.0] [ZLO=0.43] [ZHI=0.545]

为什么：任何「部分权重」都会把相邻边拉长（27–893 条），因为边缝把不同权重的顶点绑在一起。
若把这片**几何上断开**（复制成独立对象、原体删掉这些面），片内可以 100% 跟腿而不会撕到邻居。
方位以 +X（角色正面）为 0，逆时针（+Y 侧，角色左）为正。

环境：OBJS=逗号分隔对象名（默认 tripo_part_4,tripo_part_7）；OFF=内缩米数；SIDE=L|R
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import math
import os
import sys

import bmesh
import bpy

a = sys.argv[sys.argv.index("--") + 1:]
out = a[0]
A0 = float(a[1]) if len(a) > 1 else -55.0
A1 = float(a[2]) if len(a) > 2 else 75.0
F = float(a[3]) if len(a) > 3 else 1.0
ZLO = float(a[4]) if len(a) > 4 else 0.43
ZHI = float(a[5]) if len(a) > 5 else 0.545
OFF = float(os.environ.get("OFF", "0.0015"))
SIDE = os.environ.get("SIDE", "L")
OBJS = [x for x in (os.environ.get("OBJS") or "tripo_part_4,tripo_part_7").split(",") if x]
BONE = "L_Thigh" if SIDE == "L" else "R_Thigh"


def split_one(ob):
    mw = ob.matrix_world

    def pick(f):
        c = mw @ f.calc_center_median()
        if not (ZLO <= c.z <= ZHI):
            return False
        an = math.degrees(math.atan2(c.y, c.x))
        return A0 <= an <= A1

    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    sel = [f for f in bm.faces if pick(f)]
    if not sel:
        bm.free()
        return None
    idx = {f.index for f in sel}
    bm2 = bm.copy()
    bm2.faces.ensure_lookup_table()
    bmesh.ops.delete(bm2, geom=[f for f in bm2.faces if f.index not in idx], context="FACES")
    bmesh.ops.delete(bm2, geom=[v for v in bm2.verts if not v.link_faces], context="VERTS")
    name = ob.name + "_panel"
    me2 = bpy.data.meshes.new(name)
    bm2.to_mesh(me2)
    bm2.free()
    pan = bpy.data.objects.new(name, me2)
    pan.matrix_world = mw
    bpy.context.scene.collection.objects.link(pan)
    for m in ob.data.materials:
        me2.materials.append(m)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    md = pan.modifiers.new("Armature", "ARMATURE")
    md.object = arm
    md.use_vertex_groups = True
    # 不要挂父级：父级+父逆矩阵会把片位移；Armature 修改器本身已足够
    vb = pan.vertex_groups.new(name=BONE)
    vb.add(list(range(len(me2.vertices))), F, "REPLACE")
    if F < 1.0:
        vr = pan.vertex_groups.new(name="SKIRT-ROOT")
        vr.add(list(range(len(me2.vertices))), 1.0 - F, "REPLACE")
    b2 = bmesh.new()
    b2.from_mesh(me2)
    b2.normal_update()
    for v in b2.verts:
        v.co -= v.normal * OFF
    b2.to_mesh(me2)
    b2.free()
    bmesh.ops.delete(bm, geom=sel, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()
    print("PANEL %s → %s faces=%d verts=%d 余 %d 面"
          % (ob.name, name, len(me2.polygons), len(me2.vertices), len(ob.data.polygons)))
    return name


names = []
for nm in OBJS:
    ob = bpy.data.objects.get(nm)
    if ob:
        n = split_one(ob)
        if n:
            names.append(n)
print("PANEL_TOTAL %s a=[%.0f,%.0f] F=%.2f z=[%.3f,%.3f] side=%s"
      % (names, A0, A1, F, ZLO, ZHI, SIDE))
bpy.ops.wm.save_as_mainfile(filepath=out)
