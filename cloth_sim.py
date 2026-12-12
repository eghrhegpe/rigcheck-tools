# AI生成
"""cloth_sim.py — 真·布料仿真：裙子自由落体 + 腿做碰撞体，看腿能不能把布顶起来而不是穿过去

为什么做：VRM 弹簧骨没有体积碰撞，腿抬起时裙完全不动（45° 保持 5s，位移 4.2mm）。
Blender 的 Cloth 是真网格碰撞（有厚度、有自碰撞），能回答「布能不能贴合腿而不穿模」这个题。

做法：
- 裙：复制 part_7（+part_4 裙区可选）→ 应用当前形变 → 焊点（UV 缝重复点会让布在缝上裂开）
  → Cloth 修改器，腰口一圈钉住（PIN 顶点组）
- 腿：复制 part_1/part_2 → 应用形变 → Collision 修改器（thickness 6mm）
- 骨架：从 T-pose 起，腿在前 12 帧摆到目标角度（animate）或一上来就摆好（static）
- 逐帧推进让布料自己算，期间用「焊成闭合体的腿」做奇偶判定，数陷进腿里的布顶点

    blender -b --factory-startup -P cloth_sim.py -- <blend> <outdir> [ang=45] [mode=animate|static] [frames=140] [render=1]
"""
import json
import math
import os
import sys

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from units_contract import waist_z  # noqa: E402
import bmesh
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util as ru  # noqa: E402
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, outdir = argv[0], argv[1]
os.makedirs(outdir, exist_ok=True)


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


ANG = arg("ang", 45.0)
MODE = arg("mode", "animate")
FRAMES = arg("frames", 140)
RENDER = arg("render", 1)
LIFT = 12          # 抬腿用几帧
SETTLE0 = 10       # 抬腿前先让布在重力下静一静

import addon_utils  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, FRAMES
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
sb = arm.data.vrm_addon_extension.spring_bone1
sb.enable_animation = False          # 关掉弹簧骨，避免和布料打架

for pb in arm.pose.bones:
    pb.matrix_basis.identity()
sc.frame_set(1)


def bake_copy(name, newname, weld=None):
    """复制一件并应用当前形变（脱离骨架），返回新物体。"""
    ob = bpy.data.objects[name]
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    new = bpy.data.objects.new(newname, me)
    new.matrix_world = ob.matrix_world
    sc.collection.objects.link(new)
    if weld:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
        bm.to_mesh(me)
        bm.free()
        me.update()
    ob.hide_render = True
    ob.hide_viewport = True
    return new


# ---- 布：第一层（part_7，蓝荷叶边）----
skirt = bake_copy("tripo_part_7", "CLOTH_skirt", weld=2e-5)
me = skirt.data
zmax = max(v.co.z for v in me.vertices)
vg = skirt.vertex_groups.new(name="PIN")
pin = [v.index for v in me.vertices if v.co.z > zmax - 0.018]
vg.add(pin, 1.0, "REPLACE")

for m in list(skirt.modifiers):
    skirt.modifiers.remove(m)
cloth = skirt.modifiers.new("Cloth", "CLOTH")
cs = cloth.settings
cs.quality = 8
cs.mass = 0.25
cs.air_damping = 1.0
cs.tension_stiffness = 15
cs.compression_stiffness = 15
cs.shear_stiffness = 5
cs.bending_stiffness = 0.5
cs.vertex_group_mass = "PIN"
cs.pin_stiffness = 1.0
cloth.collision_settings.use_collision = (arg("nocoll", 0) == 0)
cloth.collision_settings.distance_min = 0.004
cloth.collision_settings.use_self_collision = (arg("selfcol", 0) == 1)
cs.effector_weights.gravity = 1.0

LAYER2 = arg("layer2", 1)
skirt2 = None
if LAYER2:
    skirt2 = bake_copy("tripo_part_4", "CLOTH_dress", weld=2e-5)
    me2 = skirt2.data
    vg2 = skirt2.vertex_groups.new(name="PIN")
    _W = waist_z()   # 腰口切面走统一常量（0.545 @ 身高 0.8177）
    pin2 = [v.index for v in me2.vertices if v.co.z > _W]   # 上半身钉死，只有裙段自由
    vg2.add(pin2, 1.0, "REPLACE")
    for m in list(skirt2.modifiers):
        skirt2.modifiers.remove(m)
    c2 = skirt2.modifiers.new("Cloth", "CLOTH")
    s2 = c2.settings
    s2.quality = 6
    s2.mass = 0.3
    s2.air_damping = 1.0
    s2.tension_stiffness = 15
    s2.compression_stiffness = 15
    s2.shear_stiffness = 5
    s2.bending_stiffness = 1.0
    s2.vertex_group_mass = "PIN"
    s2.pin_stiffness = 1.0
    c2.collision_settings.use_collision = (arg("nocoll", 0) == 0)
    c2.collision_settings.distance_min = 0.004
    c2.collision_settings.use_self_collision = (arg("selfcol", 0) == 1)

# ---- 碰撞体：两条腿 ----
legs = []
for nm in ("tripo_part_1", "tripo_part_2"):
    lg = bake_copy(nm, "COLL_" + nm, weld=2e-5)
    for m in list(lg.modifiers):
        lg.modifiers.remove(m)
    lg.modifiers.new("Collision", "COLLISION")
    lg.collision.thickness_outer = 0.006
    lg.collision.cloth_friction = 5.0
    lg.collision.damping = 0.5
    legs.append(lg)

# ---- 腿的闭合体（用于穿模计数）----
def closed_bvh_of(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-5)
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bm.faces.ensure_lookup_table()
    V = [v.co.copy() for v in bm.verts]
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return BVHTree.FromPolygons(V, F, all_triangles=False), V


def inside(bvh, p, dirs=None):
    dirs = dirs or [Vector((1, 0, 0)), Vector((0.37, 0.93, 0.11)), Vector((-0.62, 0.28, 0.73))]
    votes = 0
    for dv in dirs:
        d = dv.normalized()
        o = Vector(p)
        n = 0
        cur = 0.0
        for _ in range(48):
            hit = bvh.ray_cast(o + d * cur, d, 60.0 - cur)
            if hit[0] is None:
                break
            n += 1
            cur += hit[3] + 1e-5
        votes += (n % 2)
    return votes >= len(dirs) / 2.0


leg_bvhs = [closed_bvh_of(l) for l in legs]

# ---- 抬腿动画 ----
th = arm.pose.bones["L_Thigh"]
cf = arm.pose.bones["L_Calf"]
th.rotation_mode = cf.rotation_mode = "XYZ"
if MODE == "animate":
    for f, a in ((1, 0.0), (SETTLE0, 0.0), (SETTLE0 + LIFT, ANG)):
        sc.frame_set(f)
        th.rotation_euler[0] = math.radians(a)
        if a >= 60:
            cf.rotation_euler[0] = math.radians(a * 0.55)
        th.keyframe_insert("rotation_euler", index=0, frame=f)
        cf.keyframe_insert("rotation_euler", index=0, frame=f)
else:
    th.rotation_euler[0] = math.radians(ANG)
    if ANG >= 60:
        cf.rotation_euler[0] = math.radians(ANG * 0.55)

# ---- 推进仿真 + 每帧量穿模 ----
# 注意：碰撞体是骨架摆位后的网格，这里让腿的复制件跟随骨架（父子关系 + 骨架变形）
# 简化：直接把腿复制件挂到骨架父亲的变换上——用 Armature 修改器保留形变
for nm, lg in zip(("tripo_part_1", "tripo_part_2"), legs):
    lg.modifiers.new("Armature", "ARMATURE").object = arm

rows = []
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = skirt.evaluated_get(dg)
    m = ev.to_mesh()
    P = [skirt.matrix_world @ v.co for v in m.vertices]
    n_pen = 0
    for p in P:
        for bvh, _V in leg_bvhs:
            if inside(bvh, p):
                n_pen += 1
                break
    ev.to_mesh_clear()
    # 贴合度：布顶点到腿面的最近距离（应为碰撞厚度 6mm 量级）
    gaps = []
    for p in P[::3]:
        best = 1e9
        for _bvh, _V in leg_bvhs:
            for b_, _n, _i, d_ in [_bvh.find_nearest(p)]:
                if d_ is not None:
                    best = min(best, d_)
        if best < 0.2:
            gaps.append(best)
    gap_min = min(gaps) * 1000 if gaps else -1
    n_pen2 = 0
    P2 = []
    if skirt2 is not None:
        ev2 = skirt2.evaluated_get(dg)
        m2 = ev2.to_mesh()
        P2 = [skirt2.matrix_world @ v.co for v in m2.vertices]
        for p in P2:
            for bvh, _V in leg_bvhs:
                if inside(bvh, p):
                    n_pen2 += 1
                    break
        ev2.to_mesh_clear()
    zlow = min(v.z for v in P)
    zmean = sum(v.z for v in P) / len(P)
    if f % 10 == 0 or f in (1, SETTLE0, SETTLE0 + LIFT, FRAMES):
        rows.append({"f": f, "pen_verts": n_pen, "hem_z_min": round((zlow - 0.0) * 1000, 1),
                     "z_mean": round(zmean * 1000, 1)})
        print("CLOTH f=%3d  蓝荷叶边陷腿=%3d  白裙陷腿=%3d  最近贴合=%.1fmm  最低 z=%.1fmm"
              % (f, n_pen, n_pen2, gap_min, zlow * 1000))

if RENDER:
    sc.render.engine = "BLENDER_EEVEE"
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    sc.world = w
    ld = bpy.data.lights.new("k", "AREA")
    ld.energy = 140
    ld.size = 2.0
    lo = bpy.data.objects.new("k", ld)
    sc.collection.objects.link(lo)
    lo.location = (-1.2, -1.4, 1.7)
    e = bpy.data.objects.new("e", None)
    e.location = (0, 0, 0.48)
    sc.collection.objects.link(e)
    c2 = lo.constraints.new("TRACK_TO")
    c2.target = e
    c2.track_axis = "TRACK_NEGATIVE_Z"
    c2.up_axis = "UP_Y"
    cam_d = bpy.data.cameras.new("c")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 0.34
    cam = bpy.data.objects.new("c", cam_d)
    sc.collection.objects.link(cam)
    tgt = bpy.data.objects.new("t", None)
    tgt.location = (0, 0, 0.475)
    sc.collection.objects.link(tgt)
    c = cam.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    cam.location = (0, -1.2, 0.475)
    sc.camera = cam
    sc.render.resolution_x = 560
    sc.render.resolution_y = 620
    for f in (1, SETTLE0 + LIFT, FRAMES):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(outdir, "cloth_%s_%g_f%03d.png" % (MODE, ANG, f))
        bpy.ops.render.render(write_still=True)
        print("SHOT", sc.render.filepath)

write_json(os.path.join(outdir, 'cloth_%s_%g.json' % (MODE, ANG)), rows, indent=1)
print("CLOTH_JSON", os.path.join(outdir, "cloth_%s_%g.json" % (MODE, ANG)))
