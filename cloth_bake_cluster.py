# AI生成
"""cloth_bake_cluster.py — 布料解算 → 骨骼：先按运动聚类配骨，再解刚体变换

为什么和 cloth_bake_ssd 不同：SSD 在「画出来的裙骨链」上做最小二乘，一个顶点被多根骨混合，
加权 Kabsch 解不出唯一变换，45° 重建误差反而 190–220mm。BoneBake 的第一步是「把运动同步的顶点聚成簇、
每簇配一根骨」，骨的位置是从运动里长出来的，不是画出来的。这一步补上。

    blender -b --factory-startup -P cloth_bake_cluster.py -- <blend> <outdir> [ang=45] [frames=90] [k=64]

产物：<outdir>/cluster_s45_k64.blend + cluster_45_k64.json（gap / 陷腿 / 每簇点数）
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
FRAMES = arg("frames", 90)
KCL = arg("k", 64)
MAX_INFL = 4
LIFT, SETTLE0 = 12, 10
SEED = arg("seed", 0)
THICK = arg("thick", 0.006)      # 碰撞厚度：6mm 时贴边会炸，3mm 试稳定

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, FRAMES
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
sc.frame_set(1)
SRC = bpy.data.objects["tripo_part_7"]
ROOTB = "SKIRT-ROOT"


def weld(ob, tol=5e-5):
    me = ob.data
    co = np.array([v.co[:] for v in me.vertices])
    key = np.round(co / tol).astype(np.int64)
    _u, _first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    centers = np.zeros((len(_first), 3))
    np.add.at(centers, inv, co)
    cnt = np.zeros(len(_first))
    np.add.at(cnt, inv, 1.0)
    centers /= cnt[:, None]          # 除以成员数（漏了这步会把坐标放大到成员数倍：z 从 0.53 变成 4.19）
    faces = []
    for p in me.polygons:
        f = [int(inv[i]) for i in p.vertices]
        if len(set(f)) >= 3:
            faces.append(f)
    nm = bpy.data.meshes.new(ob.name + "_weld")
    nm.from_pydata([tuple(c) for c in centers], [], faces)
    nm.update()
    new = bpy.data.objects.new(ob.name + "_WELD", nm)
    new.matrix_world = ob.matrix_world.copy()
    sc.collection.objects.link(new)
    return new, centers


cloth, REST = weld(SRC)
ME = cloth.data
vg = cloth.vertex_groups.new(name="PIN")
zmax = max(v.co.z for v in ME.vertices)
_pin = [v.index for v in ME.vertices if v.co.z > zmax - 0.018]      # 只钉腰口那一圈（顶边 18mm 带）
if len(_pin) < 12:                                                  # 兜底：取最高的 3%
    _pin = [int(x) for x in np.argsort([-v.co.z for v in ME.vertices])[:max(12, len(ME.vertices) // 30)]]
_d = np.array([np.linalg.norm(np.array(ME.vertices[i].co[:]) - np.array(arm.data.bones["SKIRT-ROOT"].head_local[:])) for i in _pin])
vg.add(_pin, 1.0, "ADD")
print("PIN 腰口顶点=%d / %d  距裙根 max=%.1fmm" % (len(_pin), len(ME.vertices), (float(_d.max()) if len(_d) else 0) * 1000))
for m in list(cloth.modifiers):
    cloth.modifiers.remove(m)
cmod = cloth.modifiers.new("Cloth", "CLOTH")
cs = cmod.settings
cs.quality, cs.mass, cs.air_damping = 8, 0.25, 1.0
cs.tension_stiffness = cs.compression_stiffness = 15
cs.shear_stiffness = 5
cs.bending_stiffness = 0.5
cs.vertex_group_mass = "PIN"
cs.pin_stiffness = 1.0
cmod.collision_settings.use_collision = True
cmod.collision_settings.distance_min = 0.004
cs.effector_weights.gravity = 1.0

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
    lg.collision.thickness_outer = THICK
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


def inside_depth(p):
    votes = 0
    for dv in DIRS:
        d = dv.normalized()
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for b in LEGBVH:
                h = b.ray_cast(o + d * cur, d, 60.0 - cur)
                if h[0] is not None and (best is None or h[3] < best[3]):
                    best = h
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < len(DIRS) / 2.0:
        return 0.0
    dep = 0.0
    for b in LEGBVH:
        h = b.find_nearest(Vector(p))
        if h[3] is not None:
            dep = max(dep, h[3])
    return dep


th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
th.rotation_mode = cf.rotation_mode = "XYZ"
for f, a in ((1, 0.0), (SETTLE0, 0.0), (SETTLE0 + LIFT, ANG)):
    sc.frame_set(f)
    th.rotation_euler[0] = math.radians(a)
    if a >= 60:
        cf.rotation_euler[0] = math.radians(a * 0.55)
    th.keyframe_insert("rotation_euler", index=0, frame=f)
    cf.keyframe_insert("rotation_euler", index=0, frame=f)

_g = cloth.vertex_groups["PIN"].index
_pin_n = sum(1 for v in ME.vertices for g in v.groups if g.group == _g and g.weight > 0.5)
print("PIN 顶点=%d  组名=%s  mass_group=%r pin_stiff=%.2f" % (
    _pin_n, cloth.vertex_groups["PIN"].name, cmod.settings.vertex_group_mass, cmod.settings.pin_stiffness))
print("SIM %d 帧 k=%d" % (FRAMES, KCL))
P = np.zeros((FRAMES + 1, len(REST), 3))
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = cloth.evaluated_get(dg)
    m = ev.to_mesh()
    P[f] = np.array([(cloth.matrix_world @ v.co)[:] for v in m.vertices])
    ev.to_mesh_clear()
    if f in (1, 10, 12, 16, 20, 22, 30):
        print("  SIM f=%d 布面位移=%.1fmm" % (f, float(np.linalg.norm(P[f] - REST, axis=1).mean()) * 1000))
print("SIM done  P1.mean=%s REST.mean=%s  |P1-REST| mean=%.1fmm" % (np.round(P[1].mean(0),3), np.round(REST.mean(0),3), float(np.linalg.norm(P[1]-REST,axis=1).mean())*1000))

# ---------- 运动聚类 ----------
STEP = max(1, FRAMES // 18)
D = (P[1::STEP] - REST).transpose(1, 0, 2).reshape(len(REST), -1)   # 每顶点帧间位移（按顶点优先）
D = D / (np.linalg.norm(D, axis=1, keepdims=True) + 1e-9) * 0.06
FEA = np.concatenate([D, REST], axis=1)                # 运动 + 空间（保证簇是连片的）
rng = np.random.default_rng(SEED)
cen = FEA[rng.choice(len(FEA), KCL, replace=False)]
for _ in range(40):
    d2 = ((FEA[:, None, :] - cen[None]) ** 2).sum(-1)
    lab = d2.argmin(1)
    for k in range(KCL):
        msk = lab == k
        if msk.any():
            cen[k] = FEA[msk].mean(0)
sizes = np.bincount(lab, minlength=KCL)
print("CLUSTER 簇=%d 点数 min/med/max=%d/%d/%d 空簇=%d" % (
    KCL, sizes.min(), int(np.median(sizes)), sizes.max(), int((sizes == 0).sum())))

# ---------- 每簇配一根骨 ----------
names, segs = [], []
for k in range(KCL):
    idx = np.where(lab == k)[0]
    if len(idx) < 3:
        continue
    pts = REST[idx]
    c = pts.mean(0)
    Q = pts - c
    w_, V_ = np.linalg.eigh(Q.T @ Q)
    a = V_[:, int(np.argmax(w_))]
    ln = max(float(np.sqrt(max(w_.max(), 1e-8)) * 2.0), 0.008)
    h, t = c - a * ln / 2, c + a * ln / 2
    names.append("CLS_%03d" % k)
    segs.append((h, t))
print("BONES", len(names))

for o in bpy.context.view_layer.objects:
    o.select_set(o is arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
for nm, (h, t) in zip(names, segs):
    b = eb.new(nm)
    b.head = Vector(h)
    b.tail = Vector(t)
    b.parent = eb[ROOTB]
    b.use_connect = False
bpy.ops.object.mode_set(mode="OBJECT")


def seg_dist(p, h, t):
    ax = t - h
    u = max(0.0, min(1.0, (np.dot(p - h, ax)) / max(ax @ ax, 1e-12)))
    return np.linalg.norm(p - (h + ax * u))


# ---------- 权重重绑 part_7（≤4 影响，按位置算，焊前焊后同一套）----------
for g in list(SRC.vertex_groups):
    SRC.vertex_groups.remove(g)
G = {nm: SRC.vertex_groups.new(name=nm) for nm in names}


def weights_at(p):
    ds = sorted(((seg_dist(p, np.array(h), np.array(t)), nm) for nm, (h, t) in zip(names, segs)))[:MAX_INFL]
    w = np.array([1.0 / max(d * d, 1e-8) for d, _n in ds])
    w /= w.sum()
    return [(nm, float(ww)) for (_d, nm), ww in zip(ds, w)]


for vi, v in enumerate(SRC.data.vertices):
    for nm, ww in weights_at(np.array(v.co[:])):
        if ww > 1e-4:
            G[nm].add([vi], ww, "ADD")

# ---------- 逐帧解每骨刚体变换 ----------
RESTM = {nm: arm.data.bones[nm].matrix_local.copy() for nm in names}
RESTP = np.array(REST)


def solve(Wd, Pf):
    out = []
    for j, nm in enumerate(names):
        w = Wd[:, j]
        sel = w > 1e-4
        if sel.sum() < 5:
            out.append((np.eye(3), np.zeros(3)))
            continue
        p, s, ww = RESTP[sel], Pf[sel], w[sel]
        ww = ww / ww.sum()
        cp = (p * ww[:, None]).sum(0)
        csx = (s * ww[:, None]).sum(0)
        H = ((p - cp) * ww[:, None]).T @ (s - csx)
        U, _sv, Vt = np.linalg.svd(H)
        dd = np.sign(np.linalg.det(Vt.T @ U.T))
        R = Vt.T @ np.diag([1.0, 1.0, dd]) @ U.T
        out.append((R, csx - R @ cp))
    return out


Wd = np.zeros((len(RESTP), len(names)))
IDX = {nm: j for j, nm in enumerate(names)}
for vi in range(len(RESTP)):
    for nm, ww in weights_at(RESTP[vi]):
        Wd[vi, IDX[nm]] = ww

FITT = {}
rec = 0.0
for f in range(1, FRAMES + 1):
    T = solve(Wd, P[f])
    FITT[f] = T
    acc = sum((RESTP @ T[j][0].T + T[j][1]) * Wd[:, j][:, None] for j in range(len(names)))
    rec += float(np.linalg.norm(acc - P[f], axis=1).mean())
print("重建 mean=%.2fmm" % (rec / FRAMES * 1000))
for _f in (1, 22, 45, FRAMES):
    _amp = float(np.linalg.norm(P[_f] - REST, axis=1).mean()) * 1000
    _acc = sum((RESTP @ FITT[_f][j][0].T + FITT[_f][j][1]) * Wd[:, j][:, None] for j in range(len(names)))
    _err = float(np.linalg.norm(_acc - P[_f], axis=1).mean()) * 1000
    print("  f=%d 布面位移=%.1fmm 重建=%.1fmm" % (_f, _amp, _err))

for nm in names:
    arm.pose.bones[nm].rotation_mode = "QUATERNION"
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    for j, nm in enumerate(names):
        R, t = FITT[f][j]
        M = Matrix(([R[0][0], R[0][1], R[0][2], t[0]],
                    [R[1][0], R[1][1], R[1][2], t[1]],
                    [R[2][0], R[2][1], R[2][2], t[2]], [0, 0, 0, 1]))
        pb = arm.pose.bones[nm]
        pb.matrix = M @ RESTM[nm]
        pb.keyframe_insert("location", frame=f)
        pb.keyframe_insert("rotation_quaternion", frame=f)
    bpy.context.view_layer.update()

# ---------- 量 gap 与陷腿 ----------
from mathutils.kdtree import KDTree
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import write_json  # noqa: E402
res = {"gap": {}, "pen": {}}
for f in [x for x in (1, 22, 45, 60, FRAMES) if x <= FRAMES]:
    sc.frame_set(f)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = SRC.evaluated_get(dg)
    m2 = ev.to_mesh()
    pts = [(SRC.matrix_world @ v.co).copy() for v in m2.vertices]
    ev.to_mesh_clear()
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    ds = np.array([kd.find(Vector(p))[2] for p in P[f][::3]])
    deps = [inside_depth(Vector(p)) for p in P[f]]
    deps = [d for d in deps if d > 0]
    res["gap"][f] = (round(float(ds.mean()) * 1000, 2), round(float(np.percentile(ds, 95)) * 1000, 2))
    res["pen"][f] = (len(deps), round(float(np.median(deps)) * 1000, 1) if deps else 0.0,
                     round(float(np.max(deps)) * 1000, 1) if deps else 0.0)
    print("f=%3d gap mean=%.1f p95=%.1f | 陷腿=%d 深中位=%.1f max=%.1f" % (
        f, res["gap"][f][0], res["gap"][f][1], *res["pen"][f]))

for o in [cloth] + [lg for _o, lg in legs]:
    bpy.data.objects.remove(o, do_unlink=True)
for o, _lg in legs:
    o.hide_render = o.hide_viewport = False
out = os.path.join(outdir, "cluster_s%g_k%d.blend" % (ANG, KCL))
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BAKED", out)
write_json(os.path.join(outdir, "cluster_%g_k%d.json" % (ANG, KCL)), {"ang": ANG, "k": KCL, "bones": len(names), "cluster_sizes": [int(x) for x in sizes],
           "gap": {str(k): v for k, v in res["gap"].items()}, "pen": {str(k): v for k, v in res["pen"].items()}}, indent=1)
