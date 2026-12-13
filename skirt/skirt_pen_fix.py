"""skirt_pen_fix.py — 逐帧反解裙骨旋转，把穿透点推出去，再烘焙成关键帧

    blender -b <in.blend> --factory-startup -P skirt/skirt_pen_fix.py -- <out.blend> [DEG=90] [ITERS=3] [MARGIN=3] [MEASURE=0]

思路：不靠弹簧、不靠改几何。每帧评估一次，量出被腿吞进去的裙顶点，
按它们的主导裙骨累积一个「把点推出去」的小旋转，迭代几次，然后把所有裙骨关节
在该帧打上关键帧。导出后这些骨就是普通动画骨，运行时不需要物理。

MEASURE=1 时不求解，只对已有动画逐帧量穿深与布面拉伸（验收用）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import math
import os
import sys

import addon_utils
import bpy
import numpy as np
from mathutils import Quaternion, Vector

import bmesh  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

WELD = float(os.environ.get("WELD", "5e-5"))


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

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
DEG = float(argv[1]) if len(argv) > 1 else 90.0
ITERS = int(argv[2]) if len(argv) > 2 else 3
MARGIN = float(argv[3]) if len(argv) > 3 else 3.0
MEASURE = int(argv[4]) if len(argv) > 4 else 0
THRESH = float(os.environ.get("THRESH", "1.0"))
MAXANG = float(os.environ.get("MAXANG", "5.0"))
AXIS = os.environ.get("AXIS", "hip")

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")

SKIRT_OBJS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEG_OBJS = [bpy.data.objects[n] for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
BAND_Z = 0.545

if not MEASURE:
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

# ── 求解：每步必须让 (max, n) 变好，否则回滚；姿态不经过动画系统 ──
def score(ds):
    mx = max((d.max() if len(d) else 0) for d in ds)
    n = sum(int((d > THRESH).sum()) for d in ds)
    return mx + 0.02 * n, mx, n


def upd():
    bpy.context.view_layer.update()


BAKED = {}
for f in range(1, 61):
    set_thigh(f)
    upd()
    base = {pb.name: pb.rotation_quaternion.copy() for pb in CHAIN}
    ds = depths(*snap())
    best, b_mx, b_n = score(ds)
    for it in range(ITERS):
        skirt, legs = snap()
        ds = depths(skirt, legs)
        segs = leg_segments()
        acc = {}
        for k, (ob, cand) in enumerate(CAND):
            V = skirt[k]
            d = ds[k]
            for i in cand:
                if d[i] <= THRESH:
                    continue
                bone = GRP[ob.name][i][0]
                if not bone:
                    continue
                p = V[i]
                rd = radial_dir(p, segs)
                pb = arm.pose.bones[bone]
                head = np.array((arm.matrix_world @ pb.head)[:])
                arm_len = np.linalg.norm(p - head)
                if arm_len < 1e-6:
                    continue
                want = rd * (d[i] + MARGIN) * 0.001
                axis = np.cross(p - head, want)
                nl = np.linalg.norm(axis)
                if nl < 1e-9:
                    continue
                ang = min(math.radians(MAXANG), math.asin(min(1.0, np.linalg.norm(want) / arm_len)))
                acc[bone] = acc.get(bone, np.zeros(3)) + axis / nl * ang * GRP[ob.name][i][1]
        if not acc:
            break
        moved = False
        for scale in (1.0, 0.5, 0.25):
            for bone, vec in acc.items():
                nl = np.linalg.norm(vec)
                if nl < 1e-9:
                    continue
                ang = min(nl, math.radians(MAXANG)) * scale
                pb = arm.pose.bones[bone]
                M = (arm.matrix_world @ pb.matrix).to_3x3()      # 当前姿态，而非 rest
                axis_l = (M.inverted() @ Vector(tuple(vec / nl))).normalized()
                pb.rotation_quaternion = base[bone] @ Quaternion(axis_l, ang)
            upd()
            sc2, mx2, n2 = score(depths(*snap()))
            if sc2 < best - 1e-9:
                best, b_mx, b_n = sc2, mx2, n2
                base = {pb.name: pb.rotation_quaternion.copy() for pb in CHAIN}
                moved = True
                break
            for pb in CHAIN:
                pb.rotation_quaternion = base[pb.name].copy()
            upd()
        if not moved:
            break
    BAKED[f] = {pb.name: pb.rotation_quaternion.copy() for pb in CHAIN}
    print("FIX f%02d after  max=%.2f n=%d" % (f, b_mx, b_n))

# ── 烘焙：先按帧写裙骨，再写大腿关键帧 ──
arm.animation_data_create()
act = bpy.data.actions.new("skirt_correction")
arm.animation_data.action = act
for f, qs in BAKED.items():
    for nm, q in qs.items():
        pb = arm.pose.bones[nm]
        pb.rotation_quaternion = q
        pb.keyframe_insert("rotation_quaternion", frame=f)
for f, a in KEYS:
    set_thigh(f)
    pb = arm.pose.bones["L_Thigh"]
    pb.rotation_quaternion = Quaternion(HIP_AX, math.radians(a))
    pb.keyframe_insert("rotation_quaternion", frame=f)

bpy.ops.wm.save_as_mainfile(filepath=out)
print("FIX_SAVED", out)
