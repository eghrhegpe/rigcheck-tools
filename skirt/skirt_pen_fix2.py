"""skirt_pen_fix2.py — 逐帧坐标下降式手工修正（authored correction）求解器

    blender -b <in.blend> --factory-startup -P skirt/skirt_pen_fix2.py -- <out.blend> [DEG=90] [STEPS=14] [ANG=2.0] [LOC=2.0]

与 fix1 的区别：不靠几何反解方向（高角度时那个方向是错的），而是对「拥有穿透点的那几根骨」
逐个试 ±旋转 / ±位移，用真测的 (max深度, 超标点数) 当目标函数，只接受严格变好的动作。

产物：<out.blend> 带 action，裙链每帧关键帧 + 大腿角度关键帧；弹簧被关掉
（烘焙路线的前提：运行时不能由 SpringBone 覆写这些旋转）。
"""
import math
import os
import sys

import addon_utils
import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import skirt_pen_core as core  # noqa: E402  几何核唯一实现（2026-12-14 收敛）

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
DEG = float(argv[1]) if len(argv) > 1 else 90.0
STEPS = int(argv[2]) if len(argv) > 2 else 14
STEP_ANG = float(argv[3]) if len(argv) > 3 else 2.0
STEP_LOC = float(argv[4]) if len(argv) > 4 else 2.0
THRESH = float(os.environ.get("THRESH", "1.0"))
NBONE = int(os.environ.get("NBONE", "6"))
WELD = float(os.environ.get("WELD", "5e-5"))

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")

SKIRT_OBJS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEG_OBJS = [bpy.data.objects[n] for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
LEGNAMES = ["L_Thigh", "L_ThighTwist01", "L_ThighTwist02", "L_CalfTwist01", "L_CalfTwist02"]
KEYS = [(1, 0.0), (12, 0.0), (34, DEG), (52, DEG), (60, 0.0)]


arm.animation_data_clear()
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
try:
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
except Exception:
    pass

TH = arm.pose.bones["L_Thigh"]
TH.rotation_mode = "QUATERNION"
_M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
HIP_AX = (_M.inverted() @ Vector((0, -1, 0))).normalized()


def set_thigh(f):
    core.set_thigh(arm, "L_Thigh", HIP_AX, KEYS, f)


sc.frame_start, sc.frame_end = 1, 60

CHAIN = [pb for pb in arm.pose.bones if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"]
for pb in CHAIN:
    pb.rotation_mode = "QUATERNION"

GRP = core.bone_vertex_table(SKIRT_OBJS, [pb.name for pb in CHAIN])
CAND = core.candidate_table(SKIRT_OBJS, GRP)
GRPIDX = {ob.name: [i for i, _ in enumerate(GRP[ob.name])] for ob in SKIRT_OBJS}
EIDX = [np.array([list(e.vertices) for e in ob.data.edges], dtype=np.int64) for ob in SKIRT_OBJS]
REST_E = [np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices]) for ob in SKIRT_OBJS]


def measure():
    skirt = core.snap([ob for ob, _ in CAND])
    legs = core.legs_snapshot(LEG_OBJS)
    hp, hd = core.hip_plane(core.leg_segments(arm, LEGNAMES))
    trees = [core.closed_tree(V, F, hp, hd, WELD) for V, F in legs]
    mx, n = 0.0, 0
    per_bone = {}
    for k, (ob, cand) in enumerate(CAND):
        V = skirt[k]
        for i in cand:
            pv = Vector(V[i])
            near = min((t.find_nearest(pv)[3] or 9.9) for t in trees)
            if near > 0.045:
                continue
            d = core.depth(trees, pv) * 1000.0
            if d > THRESH:
                n += 1
                mx = max(mx, d)
                b = GRP[ob.name][i][0]
                per_bone[b] = per_bone.get(b, 0) + 1
    # 边拉伸（相对 bind）
    st_max, e150 = 1.0, 0
    for k, _ in enumerate(CAND):
        V = skirt[k]
        e = EIDX[k]
        l0 = np.linalg.norm(REST_E[k][e[:, 0]] - REST_E[k][e[:, 1]], axis=1)
        l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
        r = np.where(l0 > 1e-6, l1 / np.maximum(l0, 1e-6), 1.0)
        st_max = max(st_max, float(r.max()))
        e150 += int((r > 1.5).sum())
    SW = float(os.environ.get('SW', '8'))
    sc_ = max(0.0, mx - 9.0) + 0.05 * n + SW * max(0.0, st_max - 1.6) + 0.1 * e150
    return sc_, mx, n, per_bone, st_max, e150


def upd():
    bpy.context.view_layer.update()



BAKED = {}
PREV_Q, PREV_L = {}, {}
IDQ = {pb.name: Quaternion((1, 0, 0, 0)) for pb in CHAIN}
IDL = {pb.name: Vector((0, 0, 0)) for pb in CHAIN}


def apply_pose(q, l):
    for nm in q:
        pb = arm.pose.bones[nm]
        pb.rotation_quaternion = q[nm]
        pb.location = l[nm]
    upd()


def solve_from(budget):
    """当前姿态即起点；返回 (q, l, mx, n, stE, e150, score)"""
    cur_q = {pb.name: pb.rotation_quaternion.copy() for pb in CHAIN}
    cur_l = {pb.name: pb.location.copy() for pb in CHAIN}
    s0, mx0, n0, _, st0, e0 = measure()
    best = s0
    for step in range(budget):
        _, _, _, per_bone, _st, _e = measure()
        if not per_bone:
            break
        bones = [b for b, _ in sorted(per_bone.items(), key=lambda x: -x[1])][:NBONE]
        for b in list(bones):
            pb = arm.pose.bones.get(b)
            if pb and pb.parent and pb.parent.name.startswith("SKIRT-") and pb.parent.name != "SKIRT-ROOT":
                if pb.parent.name not in bones:
                    bones.append(pb.parent.name)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        segs = []
        for nm in ("L_Thigh", "L_ThighTwist01", "L_ThighTwist02", "L_CalfTwist01"):
            pb2 = arm.pose.bones.get(nm)
            if pb2:
                segs.append((np.array((arm.matrix_world @ pb2.head)[:]),
                             np.array((arm.matrix_world @ pb2.tail)[:])))
        VS = []
        for ob, cand in CAND:
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            mw = ev.matrix_world
            VS.append(np.array([(mw @ v.co)[:] for v in me.vertices]))
            ev.to_mesh_clear()
        moves = []
        for bone in bones:
            acc_r = np.zeros(3)
            acc_t = np.zeros(3)
            cnt = 0
            for k, (ob, cand) in enumerate(CAND):
                V = VS[k]
                for i in cand:
                    if GRP[ob.name][i][0] != bone:
                        continue
                    p0 = V[i]
                    rd, bd = np.zeros(3), 1e9
                    for h, t in segs:
                        u = t - h
                        Ln = np.linalg.norm(u)
                        if Ln < 1e-9:
                            continue
                        u = u / Ln
                        s_ = float(np.clip((p0 - h) @ u, 0, Ln))
                        q_ = h + u * s_
                        dv = p0 - q_
                        nd = np.linalg.norm(dv)
                        if nd < bd:
                            bd, rd = nd, dv / max(nd, 1e-9)
                    if bd > 0.06:
                        continue
                    pb = arm.pose.bones[bone]
                    head = np.array((arm.matrix_world @ pb.head)[:])
                    L2 = np.linalg.norm(p0 - head)
                    if L2 < 1e-6:
                        continue
                    want = rd * 0.004
                    ax = np.cross(p0 - head, want)
                    na = np.linalg.norm(ax)
                    if na > 1e-9:
                        acc_r += ax / na * min(0.05, np.linalg.norm(want) / L2)
                    acc_t += rd * 0.004
                    cnt += 1
            if cnt:
                moves.append((bone, "rot", acc_r / cnt))
                if STEP_LOC > 0:
                    moves.append((bone, "loc", acc_t / cnt))
        for bone in bones[:2]:
            for ax in range(3):
                for sg in (1, -1):
                    e = [0.0, 0.0, 0.0]
                    e[ax] = sg * math.radians(STEP_ANG)
                    moves.append((bone, "rotv", np.array(e)))
        best_move, best_val = None, best
        for (bone, kind, vec) in moves:
            pb = arm.pose.bones[bone]
            if kind == "rotv":
                axis = Vector(tuple(vec)).normalized()
                pb.rotation_quaternion = cur_q[bone] @ Quaternion(axis, float(np.linalg.norm(vec)))
            elif kind == "rot":
                nl = np.linalg.norm(vec)
                if nl < 1e-9:
                    continue
                M = (arm.matrix_world @ pb.matrix).to_3x3()
                axis_l = (M.inverted() @ Vector(tuple(vec / nl))).normalized()
                pb.rotation_quaternion = cur_q[bone] @ Quaternion(axis_l, nl)
            else:
                M = (arm.matrix_world @ pb.matrix).to_3x3()
                dv_l = (M.inverted() @ Vector(tuple(vec))).to_3d()
                pb.location = cur_l[bone] + dv_l
            upd()
            s1v = measure()[0]
            if s1v < best_val - 1e-9:
                best_val, best_move = s1v, (bone, kind, vec)
            pb.rotation_quaternion = cur_q[bone]
            pb.location = cur_l[bone]
            upd()
        if best_move is None:
            break
        bone, kind, vec = best_move
        pb = arm.pose.bones[bone]
        if kind == "rotv":
            axis = Vector(tuple(vec)).normalized()
            pb.rotation_quaternion = cur_q[bone] @ Quaternion(axis, float(np.linalg.norm(vec)))
        elif kind == "rot":
            nl = np.linalg.norm(vec)
            M = (arm.matrix_world @ pb.matrix).to_3x3()
            axis_l = (M.inverted() @ Vector(tuple(vec / nl))).normalized()
            pb.rotation_quaternion = cur_q[bone] @ Quaternion(axis_l, nl)
        else:
            M = (arm.matrix_world @ pb.matrix).to_3x3()
            dv_l = (M.inverted() @ Vector(tuple(vec))).to_3d()
            pb.location = cur_l[bone] + dv_l
        cur_q[bone] = pb.rotation_quaternion.copy()
        cur_l[bone] = pb.location.copy()
        best = best_val
        upd()
        if measure()[1] <= 0.8:
            break
    s1, mx1, n1, _, st1, e1 = measure()
    return cur_q, cur_l, mx1, n1, st1, e1, s1


for f in range(1, 61):
    set_thigh(f)
    upd()
    apply_pose(IDQ, IDL)                       # 冷起点
    upd()
    # 冷起点只测一次，用于比较
    s_id, mx_id, n_id, _, st_id, e_id = measure()
    best_pack = (IDQ, IDL, mx_id, n_id, st_id, e_id, s_id)

    if PREV_Q:                                 # 热起点
        apply_pose(PREV_Q, PREV_L)
        upd()
        s_w, mx_w, n_w, _, st_w, e_w = measure()
        if s_w < s_id:
            q_w, l_w, mx_w, n_w, st_w, e_w, s_w = solve_from(STEPS)
            best_pack = (q_w, l_w, mx_w, n_w, st_w, e_w, s_w)

    # 没达标就用冷起点再解一遍，取更好的
    if best_pack[2] > 8.0 and (PREV_Q or STEPS > 0):
        apply_pose(IDQ, IDL)
        upd()
        q_c2, l_c2, mx_c2, n_c2, st_c2, e_c2, s_c2 = solve_from(STEPS)
        if s_c2 < best_pack[6]:
            best_pack = (q_c2, l_c2, mx_c2, n_c2, st_c2, e_c2, s_c2)

    q, l, mx1, n1, st1, e1, s1 = best_pack
    apply_pose(q, l)
    upd()
    BAKED[f] = ({k: v.copy() for k, v in q.items()}, {k: v.copy() for k, v in l.items()})
    PREV_Q, PREV_L = dict(q), dict(l)
    print("FIX2 f%02d id=%.1f/%d -> %.2f/%d/%.2fx/%d"
          % (f, mx_id, n_id, mx1, n1, st1, e1), flush=True)


arm.animation_data_create()
act = bpy.data.actions.new("skirt_correction")
arm.animation_data.action = act
for f, (qs, ls) in BAKED.items():
    for nm, q in qs.items():
        pb = arm.pose.bones[nm]
        pb.rotation_quaternion = q
        pb.location = ls[nm]
        pb.keyframe_insert("rotation_quaternion", frame=f)
        pb.keyframe_insert("location", frame=f)
for f, a in KEYS:
    set_thigh(f)
    pb = arm.pose.bones["L_Thigh"]
    pb.rotation_quaternion = Quaternion(HIP_AX, math.radians(a))
    pb.keyframe_insert("rotation_quaternion", frame=f)
def _fcurves(a):
    try:
        return list(a.fcurves)
    except AttributeError:
        pass
    out = []
    for lay in a.layers:
        for st in lay.strips:
            for sl in a.slots:
                cb = st.channelbag(sl)
                if cb:
                    out += list(cb.fcurves)
    return out


for fc in _fcurves(act):
    for kp in fc.keyframe_points:
        kp.interpolation = "LINEAR"

bpy.ops.wm.save_as_mainfile(filepath=out)
print("FIX2_SAVED", out)
