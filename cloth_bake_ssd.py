# AI生成
"""cloth_bake_ssd.py  [EXPERIMENTAL / 未达标]

⚠ 2026-12-12 实测：按「旋转+平移+权重」交替最小二乘解不出可用结果——
45° 段重建误差 190–220mm（逐骨旋转拟合是 19mm），比被替代的方案更差。
根因：缺「按运动聚类再配骨」这一步，光有 Kabsch 和权重最小二乘不收敛。
保留作负向记录，不要当交付工具用。
 — 布料解算 → 骨骼动画，用 SSD（Smooth Skinning Decomposition）联合求解

为什么不用逐骨旋转拟合：逐骨 Kabsch 只解旋转、权重按距离猜，实测 48 骨仍有 19mm 平均误差；
业界同名工具（BoneBake）在 32 骨做到 12.7mm，做法是交替最小二乘解「每顶点权重」与「每骨每帧旋转+平移」。
算法出处：Le & Deng 2012, Smooth Skinning Decomposition with Rigid Bones（块坐标下降）。

    blender -b --factory-startup -P cloth_bake_ssd.py -- <blend> <outdir> [ang=45] [frames=140] [seg=2] [outer=3]

产物：<outdir>/ssd_s45.blend + ssd_45.json（gap 统计、每帧陷腿顶点）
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
SEG = arg("seg", 2)
OUTER = arg("outer", 3)
K_CAND = 6
MAX_INFL = 4                     # Unity 上限
LIFT, SETTLE0 = 12, 10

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


# ---------- 切链 ----------
def split_chains(arm, ob, seg):
    old = [b for b in arm.data.bones if b.name.startswith("SKIRT-") and b.name != "SKIRT-ROOT"]
    rest = {b.name: (Vector(b.head_local), Vector(b.tail_local)) for b in old}
    par = {b.name: (b.parent.name if b.parent else None) for b in old}
    for o in bpy.context.view_layer.objects:
        o.select_set(o is arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    made = []
    for b in old:
        h, t = rest[b.name]
        d = t - h
        prev = None
        for i in range(seg):
            nm = "%s-%d" % (b.name, i)
            nb = eb.new(nm)
            nb.head = h + d * (i / seg)
            nb.tail = h + d * ((i + 1) / seg)
            nb.align_roll(b.tail_local - b.head_local)
            if i == 0:
                nb.parent = eb[par[b.name]] if par[b.name] in eb else None
                nb.use_connect = False
            else:
                nb.parent = prev
                nb.use_connect = False      # 断开：SSD 需要平移自由度
            prev = nb
            made.append(nm)
    for b in old:
        eb.remove(eb[b.name])
    bpy.ops.object.mode_set(mode="OBJECT")
    gnames = {g.index: g.name for g in ob.vertex_groups}
    W = {}
    for v in ob.data.vertices:
        for g in v.groups:
            gn = gnames.get(g.group)
            if gn not in rest or g.weight <= 0:
                continue
            h, t = rest[gn]
            ax = t - h
            u = max(0.0, min(1.0, (v.co - h).dot(ax) / max(ax.length_squared, 1e-12)))
            for i in range(seg):
                lo, hi = i / seg, (i + 1) / seg
                c, span = (lo + hi) / 2.0, (hi - lo) / 2.0
                w = max(0.0, 1.0 - abs(u - c) / span)
                if w > 1e-4:
                    W.setdefault("%s-%d" % (gn, i), []).append((v.index, g.weight * w))
    for gn in rest:
        if gn in ob.vertex_groups:
            ob.vertex_groups.remove(ob.vertex_groups[gn])
    for nm, pairs in W.items():
        vg2 = ob.vertex_groups.get(nm) or ob.vertex_groups.new(name=nm)
        for vi, w in pairs:
            vg2.add([vi], w, "ADD")
    print("SPLIT", len(old), "→", len(made))
    return made


BONES = split_chains(arm, SRC, SEG if SEG > 1 else 1)
print("BONES", len(BONES))


# ---------- 焊点 + 权重映射 ----------
def weld(ob, tol=5e-5):
    me = ob.data
    co = np.array([v.co[:] for v in me.vertices])
    key = np.round(co / tol).astype(np.int64)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    n = len(first)
    centers = np.zeros((n, 3))
    np.add.at(centers, inv, co)
    members = {}
    for vi, wi in enumerate(inv):
        members.setdefault(int(wi), []).append(vi)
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
    return new, centers, members


cloth, REST, MEMB = weld(SRC)
ME = cloth.data
vg = cloth.vertex_groups.new(name="PIN")
zmax = max(v.co.z for v in ME.vertices)
vg.add([v.index for v in ME.vertices if v.co.z > zmax - 0.018], 1.0, "REPLACE")
for m in list(cloth.modifiers):
    cloth.modifiers.remove(m)
cm = cloth.modifiers.new("Cloth", "CLOTH")
cs = cm.settings
cs.quality, cs.mass, cs.air_damping = 8, 0.25, 1.0
cs.tension_stiffness = cs.compression_stiffness = 15
cs.shear_stiffness = 5
cs.bending_stiffness = 0.5
cs.vertex_group_mass = "PIN"
cs.pin_stiffness = 1.0
cm.collision_settings.use_collision = True
cm.collision_settings.distance_min = 0.004
cm.collision_settings.use_self_collision = False
cs.effector_weights.gravity = 1.0

# ---------- 腿 ----------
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


def inside(p):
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

# ---------- 仿真 ----------
P = np.zeros((FRAMES + 1, len(REST), 3))
PEN = {}
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = cloth.evaluated_get(dg)
    m = ev.to_mesh()
    P[f] = np.array([(cloth.matrix_world @ v.co)[:] for v in m.vertices])
    ev.to_mesh_clear()
    PEN[f] = sum(1 for p in P[f][::2] if inside(Vector(p))) * 2
    if f % 30 == 0:
        print("SIM f=%3d 陷腿=%3d" % (f, PEN[f]))

# ---------- 候选骨（每顶点最近 K_CAND 条）----------
SEGS = []
for b in BONES:
    bb = arm.data.bones[b]
    SEGS.append((np.array(bb.head_local[:]), np.array(bb.tail_local[:])))
NB = len(BONES)


def seg_dists(Pts):
    d = np.zeros((len(Pts), NB))
    for j, (h, t) in enumerate(SEGS):
        ax = t - h
        u = ((Pts - h) @ ax) / max(ax @ ax, 1e-12)
        u = np.clip(u, 0, 1)
        d[:, j] = np.linalg.norm(Pts - (h + u[:, None] * ax), axis=1)
    return d


D = seg_dists(REST)
CAND = np.argsort(D, axis=1)[:, :K_CAND]                  # (n, K)
SUB = CAND
W0 = np.zeros((len(REST), NB))
for v in range(len(REST)):
    ds = D[v, CAND[v]] + 1e-6
    w = 1.0 / ds ** 2
    W0[v, CAND[v]] = w / w.sum()

REST0 = {b: arm.data.bones[b].matrix_local.copy() for b in BONES}
NB = len(BONES)


def solve_transforms(Wd, P_f):
    """给定权重（n,NB），解该帧每骨刚体运动 R,t（加权 Kabsch，含平移）。"""
    Rm = np.zeros((NB, 3, 3))
    Tv = np.zeros((NB, 3))
    for j in range(NB):
        w = Wd[:, j]
        sel = w > 1e-4
        if sel.sum() < 4:
            Rm[j] = np.eye(3)
            continue
        p, sv, ww = REST[sel], P_f[sel], w[sel]
        ww = ww / ww.sum()
        cp = (p * ww[:, None]).sum(0)
        csp = (sv * ww[:, None]).sum(0)
        H = ((p - cp) * ww[:, None]).T @ (sv - (sv * ww[:, None]).sum(0))
        U, _s, Vt = np.linalg.svd(H)
        d = np.sign(np.linalg.det(Vt.T @ U.T))
        R = Vt.T @ np.diag([1.0, 1.0, d]) @ U.T
        Rm[j] = R
        Tv[j] = csp - R @ cp
    return Rm, Tv


def cand_positions(Rm, Tv):
    """X[v,k] = R_{SUB[v,k]} p_v + t"""
    Rg = Rm[SUB]                                    # (n,K,3,3)
    Tg = Tv[SUB]                                    # (n,K,3)
    return np.einsum("nkij,nj->nki", Rg, REST) + Tg


def dense(Ws):
    Wd = np.zeros((len(REST), NB))
    rows = np.repeat(np.arange(len(REST)), K_CAND)
    Wd[rows, SUB.ravel()] = Ws.ravel()
    return Wd


def project_rows(Wq):
    Wq = np.clip(Wq, 0, None)
    ssum = Wq.sum(1, keepdims=True)
    empty = (ssum[:, 0] <= 0)
    if empty.any():
        Wq[empty] = 0.0
        Wq[empty, 0] = 1.0
        ssum = Wq.sum(1, keepdims=True)
    Wq = Wq / ssum
    # 保留前 MAX_INFL
    thresh = -np.sort(-Wq, axis=1)[:, MAX_INFL - 1:MAX_INFL]
    Wq = np.where(Wq >= thresh, Wq, 0.0)
    ssum = Wq.sum(1, keepdims=True)
    ssum[ssum <= 0] = 1.0
    return Wq / ssum


Wsub = np.zeros((len(REST), K_CAND))
D0 = seg_dists(REST)
for v in range(len(REST)):
    ds = D0[v, CAND[v]] + 1e-6
    w = 1.0 / ds ** 2
    Wsub[v] = w / w.sum()

print("SSD：骨=%d 顶点=%d 帧=%d outer=%d" % (NB, len(REST), FRAMES, OUTER))
for it in range(OUTER + 1):
    Wd = dense(Wsub)
    RMs, TVs = {}, {}
    rec_err = 0.0
    for f in range(1, FRAMES + 1):
        Rm, Tv = solve_transforms(Wd, P[f])
        RMs[f], TVs[f] = Rm, Tv
        acc = sum((REST @ Rm[j].T + Tv[j]) * Wd[:, j][:, None] for j in range(NB))
        rec_err += float(np.linalg.norm(acc - P[f], axis=1).mean())
    for _f in range(1, 2):
        acc2 = sum((REST @ RMs[_f][j].T + TVs[_f][j]) * Wd[:, j][:, None] for j in range(NB))
        print("   DBG f=%d err=%.1fmm  P.mean=%s REST.mean=%s" % (
            _f, float(np.linalg.norm(acc2 - P[_f], axis=1).mean()) * 1000,
            np.round(P[_f].mean(0), 3), np.round(REST.mean(0), 3)))
    _pe = []
    for _f in (5, 30, 60, FRAMES):
        if _f > FRAMES:
            continue
        _acc = sum((REST @ RMs[_f][j].T + TVs[_f][j]) * Wd[:, j][:, None] for j in range(NB))
        _pe.append((_f, round(float(np.linalg.norm(_acc - P[_f], axis=1).mean()) * 1000, 1)))
    print("  iter %d 重建 mean=%.2fmm  单帧=%s" % (it, rec_err / FRAMES * 1000, _pe))
    if it == OUTER:
        break
    # 权重更新（simplex + ≤MAX_INFL），跨帧最小二乘
    X = np.stack([cand_positions(RMs[f], TVs[f]) for f in range(1, FRAMES + 1)])   # (F,n,K,3)
    AtA = np.einsum("fnki,fnli->nkl", X, X)
    Atb = np.einsum("fnki,fni->nk", X, P[1:])
    w = Wsub.copy()
    AtA = AtA + 1e-9 * np.eye(K_CAND)[None]
    for _ in range(60):
        g = np.einsum("nkl,nl->nk", AtA, w) - Atb
        w = project_rows(w - 0.01 * g)
    Wsub = w
    print("  iter %d 权重：非零影响均值 %.2f" % (it, (Wsub > 1e-4).sum(1).mean()))

W = dense(Wsub)
FITT = {f: solve_transforms(W, P[f]) for f in range(1, FRAMES + 1)}

# ---------- 烘焙 ----------
for b in BONES:
    arm.pose.bones[b].rotation_mode = "QUATERNION"
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    for b in BONES:
        R, t = FITT[f][b]
        T = Matrix(([R[0][0], R[0][1], R[0][2], t[0]],
                    [R[1][0], R[1][1], R[1][2], t[1]],
                    [R[2][0], R[2][1], R[2][2], t[2]], [0, 0, 0, 1]))
        pb = arm.pose.bones[b]
        pb.matrix = T @ REST0[b]
        pb.keyframe_insert("location", frame=f)
        pb.keyframe_insert("rotation_quaternion", frame=f)
    bpy.context.view_layer.update()

# ---------- 量 gap：交付网格 vs 仿真布面 ----------
from mathutils.kdtree import KDTree
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import write_json  # noqa: E402
gaps = {}
for f in range(1, FRAMES + 1, 10):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = SRC.evaluated_get(dg)
    m2 = ev.to_mesh()
    pts = [SRC.matrix_world @ v.co for v in m2.vertices]
    ev.to_mesh_clear()
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    ds = np.array([kd.find(Vector(p))[2] for p in P[f][::3]])
    gaps[f] = (round(float(ds.mean()) * 1000, 2), round(float(np.percentile(ds, 95)) * 1000, 2))
    print("GAP f=%3d mean=%.1fmm p95=%.1fmm" % (f, gaps[f][0], gaps[f][1]))

for o in [cloth] + [lg for _o, lg in legs]:
    bpy.data.objects.remove(o, do_unlink=True)
for o, _lg in legs:
    o.hide_render = o.hide_viewport = False
out = os.path.join(outdir, "ssd_s%g.blend" % ANG)
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BAKED", out)
write_json(os.path.join(outdir, "ssd_%g.json" % ANG), {"ang": ANG, "bones": NB, "gap": {str(k): v for k, v in gaps.items()},
           "pen_sim": {str(k): v for k, v in PEN.items()}}, indent=1)
