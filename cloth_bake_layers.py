# AI生成
"""cloth_bake_layers.py — 双层顺序烘焙：裙身(part_4)+荷叶边(part_7) 同场解算，按 CC/iC 顺序把内层当外层碰撞体

之前只烤 part_7（荷叶边），part_4（连衣裙本体）从来不参与，所以它那 74 处 / 23.7mm 在六种
绑定下逐位相同——不是物理问题，是这块布根本没有裙骨。

做法：
  1. 两个布件都在同一个 Cloth 场里解算；part_4 额外挂 Collision，给 part_7 当碰撞体；
  2. part_4 只放开裙段（腰口 18mm 带以上全部钉死，上身不许动）；
  3. 两层各自按帧位移聚类配骨，part_4 的裙段重新绑到簇骨，上身保留原权重。

    blender -b --factory-startup -P cloth_bake_layers.py -- <blend> <outdir> ang=45 frames=90 k4=48 k7=64
"""
import math
import os
import sys

import addon_utils
import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
src, outdir = argv[0], argv[1]


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.cli import opt_auto  # noqa: E402  （name=value 解析唯一实现）
def arg(name, default):
    return opt_auto(argv, name, default)   # 唯一实现：core/cli.py（按字面量转 int/float）


ANG, FRAMES = arg("ang", 45), arg("frames", 90)
K4, K7 = arg("k4", 48), arg("k7", 64)
PASS = "inner"
for a in argv:
    if a.startswith("pass="):
        PASS = a.split("=")[1]
TENS4 = arg("tens4", 15)
BEND4 = arg("bend4", 0.5)
THICK = arg("thick", 0.006)
SEED = arg("seed", 0)
MAX_INFL = 4
LIFT, SETTLE0 = 12, 10
WAIST = 0.5337          # SKIRT-ROOT head z；以下的裙段才放开

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, FRAMES
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
sc.frame_set(1)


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
    centers /= cnt[:, None]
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

if PASS == "outer":
    p4 = bpy.data.objects["tripo_part_4"]
    p4.modifiers.new("Collision", "COLLISION")
    p4.collision.thickness_outer = THICK
    p4.collision.cloth_friction = 5.0
    p4.collision.damping = 0.5
    print("INNER 件已接管为碰撞体：", p4.name, [m.type for m in p4.modifiers])

# ---------- 待解算的布件 ----------
LAYERS = []
WANT = ["tripo_part_4"] if PASS == "inner" else ["tripo_part_7"]
for nm, k, pin_mode in [(n, (K4 if n.endswith("4") else K7), ("above" if n.endswith("4") else "band")) for n in WANT]:
    s = bpy.data.objects[nm]
    cl, rest = weld(s)
    me = cl.data
    vg = cl.vertex_groups.new(name="PIN")
    zmax = max(v.co.z for v in me.vertices)
    if pin_mode == "above":          # 裙身：腰口以上（含上身）全部钉死
        pin = [v.index for v in me.vertices if v.co.z > WAIST - 0.018]
    else:                            # 荷叶边：只钉顶边 18mm 带
        pin = [v.index for v in me.vertices if v.co.z > zmax - 0.018]
        if len(pin) < 12:
            pin = [int(x) for x in np.argsort([-v.co.z for v in me.vertices])[:max(12, len(me.vertices) // 30)]]
    vg.add(pin, 1.0, "ADD")
    for m in list(cl.modifiers):
        cl.modifiers.remove(m)
    cm = cl.modifiers.new("Cloth", "CLOTH")
    cs = cm.settings
    cs.quality, cs.mass, cs.air_damping = 8, 0.25, 1.0
    if nm.endswith("4"):
        cs.tension_stiffness = cs.compression_stiffness = TENS4
        cs.bending_stiffness = BEND4
    else:
        cs.tension_stiffness = cs.compression_stiffness = 15
        cs.bending_stiffness = 0.5
    cs.shear_stiffness = 5
    cs.vertex_group_mass = "PIN"
    cs.pin_stiffness = 1.0
    cm.collision_settings.use_collision = True
    cm.collision_settings.distance_min = 0.004
    cs.effector_weights.gravity = 1.0

    LAYERS.append({"name": nm, "src": s, "cloth": cl, "rest": rest, "pin": pin})
    print("LAYER %s 焊后点=%d 钉=%d (%s)" % (nm, len(me.vertices), len(pin), pin_mode))

th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
th.rotation_mode = cf.rotation_mode = "XYZ"
for f, a in ((1, 0.0), (SETTLE0, 0.0), (SETTLE0 + LIFT, ANG)):
    sc.frame_set(f)
    th.rotation_euler[0] = math.radians(a)
    if a >= 60:
        cf.rotation_euler[0] = math.radians(a * 0.55)
    th.keyframe_insert("rotation_euler", index=0, frame=f)
    cf.keyframe_insert("rotation_euler", index=0, frame=f)

print("SIM %d 帧 ang=%g k4=%d k7=%d" % (FRAMES, ANG, K4, K7))
for L in LAYERS:
    L["P"] = np.zeros((FRAMES + 1, len(L["rest"]), 3))
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    for L in LAYERS:
        ev = L["cloth"].evaluated_get(dg)
        m = ev.to_mesh()
        L["P"][f] = np.array([(L["cloth"].matrix_world @ v.co)[:] for v in m.vertices])
        ev.to_mesh_clear()
    if f in (1, 10, 12, 16, 20, 22, 30):
        print("  f=%d 位移 " % f + "  ".join(
            "%s=%.1fmm" % (L["name"].split("_")[-1], float(np.linalg.norm(L["P"][f] - L["rest"], axis=1).mean()) * 1000)
            for L in LAYERS))

# 边拉伸体检：布一软就会"垂下去"而不是"被腿顶起来"，用边长变化区分
for li, L in enumerate(LAYERS):
    me = L["cloth"].data
    E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges])
    L0 = np.linalg.norm(L["rest"][E[:, 0]] - L["rest"][E[:, 1]], axis=1)
    for f in (1, 22, FRAMES):
        Lf = np.linalg.norm(L["P"][f][E[:, 0]] - L["P"][f][E[:, 1]], axis=1)
        r = Lf / np.maximum(L0, 1e-9)
        print("STRETCH L%d f=%d 边长比 mean=%.3f p95=%.3f max=%.3f" % (li, f, r.mean(), np.percentile(r, 95), r.max()))

# ---------- 逐层聚类配骨 + 绑权重 ----------
ROOTB = "SKIRT-ROOT"
ALL = []


def seg_dist(p, h, t):
    ax = t - h
    u = max(0.0, min(1.0, np.dot(p - h, ax) / max(ax @ ax, 1e-12)))
    return float(np.linalg.norm(p - (h + ax * u)))


for li, L in enumerate(LAYERS):
    P, REST, K = L["P"], L["rest"], (K4 if L["name"].endswith("4") else K7)
    free = np.array([i for i in range(len(REST)) if i not in set(L["pin"])])
    STEP = max(1, FRAMES // 18)
    D = (P[1::STEP] - REST).transpose(1, 0, 2).reshape(len(REST), -1)
    D = D / (np.linalg.norm(D, axis=1, keepdims=True) + 1e-9) * 0.06
    FEA = np.concatenate([D, REST], axis=1)[free]
    rng = np.random.default_rng(SEED + li)
    cen = FEA[rng.choice(len(FEA), min(K, len(FEA)), replace=False)]
    for _ in range(40):
        d2 = ((FEA[:, None, :] - cen[None]) ** 2).sum(-1)
        lab = d2.argmin(1)
        for k in range(len(cen)):
            m2 = lab == k
            if m2.any():
                cen[k] = FEA[m2].mean(0)
    names, segs = [], []
    for k in range(len(cen)):
        idx = free[lab == k]
        if len(idx) < 3:
            continue
        pts = REST[idx]
        c = pts.mean(0)
        Q = pts - c
        w_, V_ = np.linalg.eigh(Q.T @ Q)
        a = V_[:, int(np.argmax(w_))]
        ln = max(float(np.sqrt(max(w_.max(), 1e-8)) * 2.0), 0.008)
        nm = "CLS%d_%03d" % (li, k)
        names.append(nm)
        segs.append((c - a * ln / 2, c + a * ln / 2))
    print("LAYER%d 簇骨=%d 空簇=%d" % (li, len(names), len(cen) - len(names)))

    for o in bpy.context.view_layer.objects:
        o.select_set(o is arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    for nm, (h, t) in zip(names, segs):
        b = eb.new(nm)
        b.head, b.tail, b.parent = Vector(h), Vector(t), eb[ROOTB]
        b.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")

    SRC = L["src"]
    keep = {}                                   # 原权重（上身 / 钉住的边）先存下来
    gname = {g.index: g.name for g in SRC.vertex_groups}
    for v in SRC.data.vertices:
        keep[v.index] = [(gname[g.group], g.weight) for g in v.groups if g.weight > 1e-4]
    for g in list(SRC.vertex_groups):
        SRC.vertex_groups.remove(g)
    G = {nm: SRC.vertex_groups.new(name=nm) for nm in names}
    keepG = {}

    def weights_at(p):
        ds = sorted(((seg_dist(p, np.array(h), np.array(t)), nm) for nm, (h, t) in zip(names, segs)))[:MAX_INFL]
        w = np.array([1.0 / max(d * d, 1e-8) for d, _n in ds])
        w /= w.sum()
        return [(nm, float(ww)) for (_d, nm), ww in zip(ds, w)]

    freeset = set(int(i) for i in free)
    for vi, v in enumerate(SRC.data.vertices):
        if vi in freeset:
            for nm, ww in weights_at(np.array(v.co[:])):
                if ww > 1e-4:
                    G[nm].add([vi], ww, "ADD")
        else:
            for nm, ww in keep[vi]:
                if nm not in keepG:
                    keepG[nm] = SRC.vertex_groups.new(name=nm)
                keepG[nm].add([vi], ww, "ADD")

    # 逐帧解每骨刚体
    RESTM = {nm: arm.data.bones[nm].matrix_local.copy() for nm in names}
    Wd = np.zeros((len(REST), len(names)))
    IDX = {nm: j for j, nm in enumerate(names)}
    for vi in freeset:
        for nm, ww in weights_at(REST[vi]):
            Wd[vi, IDX[nm]] = ww
    FITT = {}
    rec = 0.0
    for f in range(1, FRAMES + 1):
        T = []
        for j, nm in enumerate(names):
            w = Wd[:, j]
            sel = w > 1e-4
            if sel.sum() < 5:
                T.append((np.eye(3), np.zeros(3)))
                continue
            p, s, ww = REST[sel], P[f][sel], w[sel]
            ww = ww / ww.sum()
            cp = (p * ww[:, None]).sum(0)
            csx = (s * ww[:, None]).sum(0)
            H = ((p - cp) * ww[:, None]).T @ (s - csx)
            U, _sv, Vt = np.linalg.svd(H)
            dd = np.sign(np.linalg.det(Vt.T @ U.T))
            R = Vt.T @ np.diag([1.0, 1.0, dd]) @ U.T
            T.append((R, csx - R @ cp))
        FITT[f] = T
        acc = sum((REST @ T[j][0].T + T[j][1]) * Wd[:, j][:, None] for j in range(len(names)))
        rec += float(np.linalg.norm(acc - P[f], axis=1).mean())
    print("LAYER%d 重建 mean=%.2fmm" % (li, rec / FRAMES * 1000))

    for nm in names:
        arm.pose.bones[nm].rotation_mode = "QUATERNION"
        if arm.data.bones[nm].name not in RESTM:
            RESTM[nm] = arm.data.bones[nm].matrix_local.copy()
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
    L["bones"] = names
    ALL.append(names)
    if PASS == "outer":
        p4 = bpy.data.objects.get("tripo_part_4")
        if p4:
            for m in [m for m in p4.modifiers if m.type == "COLLISION"]:
                p4.modifiers.remove(m)

for o in [L["cloth"] for L in LAYERS] + [lg for _o, lg in legs]:
    bpy.data.objects.remove(o, do_unlink=True)
for o, _lg in legs:
    o.hide_render = o.hide_viewport = False
os.makedirs(outdir, exist_ok=True)
out = os.path.join(outdir, "%s_s%g.blend" % (PASS, ANG))
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BAKED", out, "骨数", len(ALL[0]), "+", len(ALL[1]))
