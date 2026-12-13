import math, os, sys
import bpy, numpy as np
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree
import bmesh
WELD = float(os.environ.get("WELD", "5e-5"))
# 超阈点数的门限（mm）：裙穿透验收线 ≤10mm / ≤20 点。原文件漏了这一行，THRESH 全程 F821。
THRESH = float(os.environ.get("PEN_THRESH_MM", "10"))


def _closed_tree(vi, fi, h, d):
    me = bpy.data.meshes.new("tmp")
    me.from_pydata([tuple(x) for x in vi], [], [list(map(int, t)) for t in fi])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=WELD)
    hv, dv = Vector(tuple(h)), Vector(tuple(d))
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co - hv).dot(dv) < 0], context="VERTS")
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    VV = [v.co.copy() for v in bm.verts]
    FF = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    bpy.data.meshes.remove(me)
    return BVHTree.FromPolygons(VV, FF, all_triangles=False)


def _depth(trees, p):
    votes = 0
    for dv in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        d = Vector(dv)
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for t in trees:
                hh = t.ray_cast(o + d * cur, d, 60.0 - cur)
                if hh[0] is not None and (best is None or hh[3] < best[3]):
                    best = hh
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < 1.5:
        return 0.0
    dep = None
    for t in trees:
        hh = t.find_nearest(Vector(p))
        if hh[3] is not None:
            dep = hh[3] if dep is None else min(dep, hh[3])
    return dep or 0.0


DEG = 90.0
AXIS = 'hip'
MEASURE = 0
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")

SKIRT_OBJS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEG_OBJS = [bpy.data.objects[n] for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
BAND_Z = 0.545

if False:
    arm.animation_data_clear()          # 求解期完全脱离动画系统，姿态只由脚本驱动
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    try:
        arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
    except Exception:
        pass
    KEYS = [(1, 0.0), (12, 0.0), (34, DEG), (52, DEG), (60, 0.0)]
    TH = arm.pose.bones["L_Thigh"]
    TH.rotation_mode = "QUATERNION"
    _M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
    HIP_AX = (_M.inverted() @ Vector((0, -1, 0))).normalized() if AXIS == "hip" else Vector((1, 0, 0))

    def set_thigh(f):
        ang = KEYS[-1][1]
        for (f0, a0), (f1, a1) in zip(KEYS, KEYS[1:]):
            if f0 <= f <= f1:
                ang = a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
                break
        TH.rotation_quaternion = Quaternion(HIP_AX, math.radians(ang))
sc.frame_start, sc.frame_end = 1, 60

# 裙骨关节（不含 SKIRT-ROOT）
CHAIN = [pb for pb in arm.pose.bones if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"]
for pb in CHAIN:
    pb.rotation_mode = "QUATERNION"

# 顶点 → 主导裙骨（一次性）
GRP = {}
for ob in SKIRT_OBJS:
    gi = {g.index: g.name for g in ob.vertex_groups}
    mw = ob.matrix_world
    tbl = []
    for v in ob.data.vertices:
        best, bw = None, 0.0
        for g in v.groups:
            nm = gi[g.group]
            if nm in {pb.name for pb in CHAIN} and g.weight > bw:
                best, bw = nm, g.weight
        p = mw @ v.co
        tbl.append((best, bw, p.z))
    GRP[ob.name] = tbl
CAND = [(ob, [i for i, (b, w, z) in enumerate(GRP[ob.name]) if b and z < 0.56 and w > 0.05])
        for ob in SKIRT_OBJS]

LEGNAMES = ["L_Thigh", "L_ThighTwist01", "L_ThighTwist02", "L_CalfTwist01", "L_CalfTwist02"]


def leg_segments():
    segs = []
    for nm in LEGNAMES:
        pb = arm.pose.bones.get(nm)
        if pb:
            segs.append((np.array((arm.matrix_world @ pb.head)[:]), np.array((arm.matrix_world @ pb.tail)[:])))
    return segs


def radial_dir(p, segs):
    best, bd = None, 1e9
    for h, t in segs:
        u = t - h
        L = np.linalg.norm(u)
        if L < 1e-9:
            continue
        u = u / L
        s = float(np.clip((p - h) @ u, 0, L))
        q = h + u * s
        d = p - q
        nd = np.linalg.norm(d)
        if nd < bd:
            bd, best = nd, (d / max(nd, 1e-9))
    return best if best is not None else np.array([0.0, 0.0, -1.0])


def snap():
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    skirt = []
    for ob, cand in CAND:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        V = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
        ev.to_mesh_clear()
        skirt.append(V)
    legs = []
    for ob in LEG_OBJS:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        V = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
        F = np.array([[v for v in p.vertices] for p in me.polygons], dtype=np.int64)
        ev.to_mesh_clear()
        legs.append((V, F))
    return skirt, legs


def hip_plane(segs):
    h = segs[0][0]
    d = (segs[0][1] - segs[0][0])
    d = d / max(np.linalg.norm(d), 1e-9)
    return h, d


def depths(skirt, legs):
    segs = leg_segments()
    hp = hip_plane(segs)
    trees = [_closed_tree(V, F, hp[0], hp[1]) for V, F in legs]
    out = []
    for k, (ob, cand) in enumerate(CAND):
        V = skirt[k]
        d = np.zeros(len(V))
        for i in cand:
            d[i] = _depth(trees, Vector(V[i])) * 1000.0
        out.append(d)
    return out


def report(tag, ds):
    mx = max((d.max() if len(d) else 0) for d in ds)
    n = sum(int((d > THRESH).sum()) for d in ds)
    print("%s max=%.2fmm n=%d" % (tag, mx, n))
    return mx, n


if MEASURE:
    rows = []
    for f in range(1, 61):
        sc.frame_set(f)
        skirt, legs = snap()
        ds = depths(skirt, legs)
        mx = max((d.max() if len(d) else 0) for d in ds)
        n = sum(int((d > THRESH).sum()) for d in ds)
        rows.append((f, mx, n))
    R = np.array(rows)
    print("FIXMEAS max=%.2fmm @f%d  超阈点数(f%d)=%d  全帧超阈点合计=%d"
          % (R[:, 1].max(), int(R[R[:, 1].argmax(), 0]), int(R[R[:, 1].argmax(), 0]),
             int(R[R[:, 1].argmax(), 2]), int(R[:, 2].sum())))
    raise SystemExit(0)

