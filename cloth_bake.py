# AI生成
"""cloth_bake.py — 布料解算当求解器，把结果烘回裙骨，交付「不依赖运行时物理」的裙动画

为什么做：VRM 弹簧骨没有体积碰撞（45° 保持 5s 位移 4.2mm）；MMD 侧我们 0 刚体 0 关节，
重新 author 是另一条大工程。布料仿真已经证明同一张网格能被腿顶起来（陷腿 0、贴合 8.9mm），
所以走第三条路：让布料当求解器算一遍，把每帧的裙面形状用 Kabsch 拟合回 SKIRT-*-* 三节骨，
产物是普通骨骼动画，VRM / Unity / MMD 都能直接播。

为什么能对得上：布料件是 part_7 复制后按位置聚类焊点，聚类时保留「原顶点 → 焊后顶点」映射，
于是每个焊后顶点仍能拿到原网格的裙骨权重，拟合时按权重取点。

    blender -b --factory-startup -P cloth_bake.py -- <blend> <outdir> [ang=45] [frames=140] [render=1]

产物：<outdir>/baked_s45.blend（含烘焙骨动画、布料件已删）+ bake_45.json（每帧残差/链间隙/陷腿数）+ 渲染帧
"""
import json
import math
import os
import sys

import addon_utils
import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, outdir = argv[0], argv[1]
os.makedirs(outdir, exist_ok=True)


def arg(name, default):
    for a in argv:
        if a.startswith(name + "="):
            return type(default)(a.split("=", 1)[1])
    return default


ANG = arg("ang", 45.0)
FRAMES = arg("frames", 140)
RENDER = arg("render", 1)
LIFT, SETTLE0 = 12, 10
W_MIN = 0.25

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, FRAMES
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
sc.frame_set(1)

SKIRT_BONES = [b.name for b in arm.data.bones if b.name.startswith("SKIRT-") and b.name != "SKIRT-ROOT"]
SRC = bpy.data.objects["tripo_part_7"]


# ---------- 焊点 + 权重映射（自己聚类，保留对应关系）----------
def weld_with_map(ob, tol=5e-5):
    me = ob.data
    co = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
    key = np.round(co / tol).astype(np.int64)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    n = len(first)
    centers = np.zeros((n, 3))
    cnt = np.zeros(n)
    np.add.at(centers, inv, co)
    np.add.at(cnt, inv, 1.0)
    centers /= cnt[:, None]
    members = [[] for _ in range(n)]
    for vi, wi in enumerate(inv):
        members[wi].append(vi)
    faces = []
    for p in me.polygons:
        f = [int(inv[i]) for i in p.vertices]
        if len(set(f)) >= 3:
            faces.append(f)
    newme = bpy.data.meshes.new(ob.name + "_weld")
    newme.from_pydata([tuple(c) for c in centers], [], faces)
    newme.update()
    new = bpy.data.objects.new(ob.name + "_WELD", newme)
    new.matrix_world = ob.matrix_world.copy()
    sc.collection.objects.link(new)
    # 权重聚合
    gidx = {g.index: g.name for g in ob.vertex_groups}
    W = {b: np.zeros(n) for b in SKIRT_BONES}
    bidx = {g.name: g.index for g in ob.vertex_groups if g.name in W}
    for vi, v in enumerate(me.vertices):
        w = int(inv[vi])
        for g in v.groups:
            nm = gidx.get(g.group)
            if nm in W and g.weight > W[nm][w]:
                W[nm][w] = g.weight
    return new, centers, W, {k: v for k, v in bidx.items()}


cloth, REST, WMAP, _ = weld_with_map(SRC)
ME = cloth.data
zmax = max(v.co.z for v in ME.vertices)
vg = cloth.vertex_groups.new(name="PIN")
vg.add([v.index for v in ME.vertices if v.co.z > zmax - 0.018], 1.0, "REPLACE")


def add_cloth(ob, pinname, quality, mass, bend):
    for m in list(ob.modifiers):
        ob.modifiers.remove(m)
    c = ob.modifiers.new("Cloth", "CLOTH")
    s = c.settings
    s.quality, s.mass, s.air_damping = quality, mass, 1.0
    s.tension_stiffness = s.compression_stiffness = 15
    s.shear_stiffness = 5
    s.bending_stiffness = bend
    s.vertex_group_mass = pinname
    s.pin_stiffness = 1.0
    c.collision_settings.use_collision = True
    c.collision_settings.distance_min = 0.004
    c.collision_settings.use_self_collision = False
    s.effector_weights.gravity = 1.0
    return c


add_cloth(cloth, "PIN", 8, 0.25, 0.5)

# ---------- 腿：碰撞体 + 闭合体（判陷腿）----------
legs = []
for nm in ("tripo_part_1", "tripo_part_2"):
    ob = bpy.data.objects[nm]
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    lg = bpy.data.objects.new("COLL_" + nm, me)
    lg.matrix_world = ob.matrix_world.copy()
    sc.collection.objects.link(lg)
    for m in list(lg.modifiers):
        lg.modifiers.remove(m)
    lg.modifiers.new("Armature", "ARMATURE").object = arm
    lg.modifiers.new("Collision", "COLLISION")
    lg.collision.thickness_outer = 0.006
    lg.collision.cloth_friction = 5.0
    lg.collision.damping = 0.5
    ob.hide_render = ob.hide_viewport = True
    legs.append((ob, lg))


def closed_bvh(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=5e-5)
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bm.faces.ensure_lookup_table()
    V = [v.co.copy() for v in bm.verts]
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return BVHTree.FromPolygons(V, F, all_triangles=False)


LEGBVH = [closed_bvh(lg) for _o, lg in legs]
DIRS = [Vector((1, 0, 0)), Vector((0.37, 0.93, 0.11)), Vector((-0.62, 0.28, 0.73))]


def cast(o, d, dist):
    best = None
    for b in LEGBVH:
        h = b.ray_cast(o, d, dist)
        if h[0] is not None and (best is None or h[3] < best[3]):
            best = h
    return best


def inside(p):
    votes = 0
    for dv in DIRS:
        d = dv.normalized()
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            h = cast(o + d * cur, d, 60.0 - cur)
            if h is None:
                break
            n += 1
            cur += h[3] + 1e-5
        votes += (n % 2)
    return votes >= len(DIRS) / 2.0


# ---------- 抬腿 ----------
th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
th.rotation_mode = cf.rotation_mode = "XYZ"
for f, a in ((1, 0.0), (SETTLE0, 0.0), (SETTLE0 + LIFT, ANG)):
    sc.frame_set(f)
    th.rotation_euler[0] = math.radians(a)
    if a >= 60:
        cf.rotation_euler[0] = math.radians(a * 0.55)
    th.keyframe_insert("rotation_euler", index=0, frame=f)
    cf.keyframe_insert("rotation_euler", index=0, frame=f)

# ---------- 仿真一遍，逐帧录形 ----------
P = {}
PEN = {}
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = cloth.evaluated_get(dg)
    m = ev.to_mesh()
    A = np.array([(cloth.matrix_world @ v.co)[:] for v in m.vertices])
    ev.to_mesh_clear()
    P[f] = A
    PEN[f] = sum(1 for p in A[::2] if inside(Vector(p))) * 2
    if f % 30 == 0 or f in (1, SETTLE0 + LIFT, FRAMES):
        print("SIM f=%3d 陷腿=%3d 最低z=%.1fmm" % (f, PEN[f], A[:, 2].min() * 1000))

# ---------- Kabsch 拟合回骨 ----------
def kabsch(R, S):
    cr, cs = R.mean(0), S.mean(0)
    H = (R - cr).T @ (S - cs)
    U, _s, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1.0, 1.0, d])
    Rm = Vt.T @ D @ U.T
    t = cs - Rm @ cr
    return Rm, t


SETS = {}
for b in SKIRT_BONES:
    idx = np.where(WMAP[b] >= W_MIN)[0]
    if len(idx) < 12:
        idx = np.argsort(-WMAP[b])[:24]
    SETS[b] = idx
    print("SET %-11s 点数=%d" % (b, len(idx)))

RESTW = {b: arm.data.bones[b].matrix_local.copy() for b in SKIRT_BONES}

for b in SKIRT_BONES:          # 只碰裙骨，别动 L_Thigh 的 rotation_mode（euler 键会失效 → 腿被冻在 45°）
    arm.pose.bones[b].rotation_mode = "QUATERNION"

resid, gap = {}, {}
CHAIN = {}
for b in SKIRT_BONES:
    CHAIN.setdefault(b.rsplit("-", 1)[0], []).append(b)
for k in CHAIN:
    CHAIN[k].sort()

FIT = arg("fit", "dir")
USECONN = {b: arm.data.bones[b].use_connect for b in SKIRT_BONES}


def pca_dir(P_f, idx):
    Q = P_f[idx] - P_f[idx].mean(0)
    w, V = np.linalg.eigh(Q.T @ Q)
    return Vector(V[:, int(np.argmax(w))]).normalized()


for b in SKIRT_BONES:
    pb = arm.pose.bones[b]
    pb.rotation_mode = "QUATERNION"
    a0 = (Vector(arm.data.bones[b].tail_local) - Vector(arm.data.bones[b].head_local)).normalized()
    for f in range(1, FRAMES + 1):
        sc.frame_set(f)
        idx = SETS[b]
        if FIT == "kabsch":
            Rm, t = kabsch(REST[idx], P[f][idx])
            T = Matrix(([Rm[0][0], Rm[0][1], Rm[0][2], t[0]],
                        [Rm[1][0], Rm[1][1], Rm[1][2], t[1]],
                        [Rm[2][0], Rm[2][1], Rm[2][2], t[2]], [0, 0, 0, 1]))
            pb.matrix = T @ RESTW[b]
        elif FIT == "kabsch_rot":
            Rm, _t = kabsch(REST[idx], P[f][idx])
            R3 = Matrix(([Rm[0][0], Rm[0][1], Rm[0][2]],
                         [Rm[1][0], Rm[1][1], Rm[1][2]],
                         [Rm[2][0], Rm[2][1], Rm[2][2]]))
            rest3 = RESTW[b].to_3x3()
            M = (R3 @ rest3).to_4x4()
            M.translation = pb.head.copy()
            pb.matrix = M
        else:
            d = pca_dir(P[f], idx)
            if d.dot(a0) < 0:
                d = -d
            head = pb.head.copy()
            zref = (pb.matrix.to_3x3() @ Vector((0, 0, 1)))
            if zref.length < 1e-6:
                zref = Vector((0, 0, 1))
            zref.normalize()
            x = zref.cross(d)
            if x.length < 1e-5:
                x = Vector((1, 0, 0)).cross(d)
            x.normalize()
            z = d.cross(x)
            M = Matrix((x, d, z)).transposed().to_4x4()
            M.translation = head
            pb.matrix = M
        bpy.context.view_layer.update()
        pb.keyframe_insert("rotation_quaternion", frame=f)
        if not USECONN[b]:
            pb.keyframe_insert("location", frame=f)

resid, gap = {}, {}
CHAIN = {}
for b in SKIRT_BONES:
    CHAIN.setdefault(b.rsplit("-", 1)[0], []).append(b)
for k in CHAIN:
    CHAIN[k].sort()

# 烘焙后的真实形状误差：仿真布面点 → 烘焙后 part_7 网格的最近距离（交付件真实形状）
from mathutils.kdtree import KDTree
SRC_OB = bpy.data.objects["tripo_part_7"]
shape_err = {}
for f in range(1, FRAMES + 1, 10):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = SRC_OB.evaluated_get(dg)
    m2 = ev.to_mesh()
    pts = [SRC_OB.matrix_world @ v.co for v in m2.vertices]
    ev.to_mesh_clear()
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    ds = [kd.find(Vector(p))[2] for p in P[f][::3]]
    shape_err[f] = (round(float(np.mean(ds)) * 1000, 2), round(float(np.percentile(ds, 95)) * 1000, 2))
    print("SHAPE f=%3d 布面→交付件 mean=%.1fmm p95=%.1fmm" % (f, shape_err[f][0], shape_err[f][1]))

for b in SKIRT_BONES:
    k, i = b.rsplit("-", 1)
    sibs = CHAIN[k]
    j = sibs.index(b)
    if j + 1 < len(sibs):
        pb = arm.pose.bones[b]
        nxt = arm.pose.bones[sibs[j + 1]]
        sc.frame_set(FRAMES)
        bpy.context.view_layer.update()
        gap[b] = round((pb.tail - nxt.head).length * 1000, 2)
    resid[b] = shape_err[max(shape_err)][0]

# ---------- 落盘：删布料，只留骨动画 ----------
for o in [cloth] + [lg for _o, lg in legs]:
    bpy.data.objects.remove(o, do_unlink=True)
for o, _lg in legs:
    o.hide_render = o.hide_viewport = False
for a in list(bpy.data.actions):
    pass

out = os.path.join(outdir, "baked_s%g.blend" % ANG)
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BAKED", out)

if RENDER:
    sc.render.engine = "BLENDER_EEVEE"
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    sc.world = w
    ld = bpy.data.lights.new("k", "AREA")
    ld.energy, ld.size = 140, 2.0
    lo = bpy.data.objects.new("k", ld)
    sc.collection.objects.link(lo)
    lo.location = (-1.2, -1.4, 1.7)
    e = bpy.data.objects.new("e", None)
    e.location = (0, 0, 0.48)
    sc.collection.objects.link(e)
    c2 = lo.constraints.new("TRACK_TO")
    c2.target, c2.track_axis, c2.up_axis = e, "TRACK_NEGATIVE_Z", "UP_Y"
    cd = bpy.data.cameras.new("c")
    cd.type, cd.ortho_scale = "ORTHO", 0.34
    cam = bpy.data.objects.new("c", cd)
    sc.collection.objects.link(cam)
    tgt = bpy.data.objects.new("t", None)
    tgt.location = (0, 0, 0.475)
    sc.collection.objects.link(tgt)
    c = cam.constraints.new("TRACK_TO")
    c.target, c.track_axis, c.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    cam.location = (0, -1.2, 0.475)
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 560, 620
    for f in (1, SETTLE0 + LIFT, 60, FRAMES):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(outdir, "baked_s%g_f%03d.png" % (ANG, f))
        bpy.ops.render.render(write_still=True)
        print("SHOT", sc.render.filepath)

print("RESID", json.dumps(resid, ensure_ascii=False))
print("GAP", json.dumps(gap, ensure_ascii=False))
print("PEN", json.dumps({str(k): v for k, v in PEN.items() if k % 10 == 0}, ensure_ascii=False))
json.dump({"ang": ANG, "fit": FIT, "shape_err": {str(k): v for k, v in shape_err.items()}, "gap_mm": gap,
           "pen_sim": {str(k): v for k, v in PEN.items()}},
          open(os.path.join(outdir, "bake_%g.json" % ANG), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
