"""手区五条门禁（§二十.129 冻结口径）。G4 见 disp_metric4（DOMAIN-v1），此处不重算。
用法: blender -b -P _rigcheck/hand_gate.py -- <候选.blend> [<基线.blend>]
"""
import bpy, sys, math, bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

A = sys.argv[sys.argv.index("--") + 1:]
CAND = A[0]
BASE = A[1] if len(A) > 1 else None
FING_PRE = ("DEF-f_index.", "DEF-f_middle.", "DEF-f_ring.", "DEF-f_pinky.", "DEF-thumb.")
RAD, TMIN, RTOL = 0.65, 0.15, 0.55


def load(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    o = bpy.data.objects["Body"]
    rig = o.find_armature()
    gi = {g.index: g.name for g in o.vertex_groups}
    W = [{gi.get(ge.group, ""): ge.weight for ge in v.groups if ge.weight > 0} for v in o.data.vertices]
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    return o, rig, W, co


def chain_names(rig, side):
    out = {"DEF-hand." + side, "DEF-palm." + side}
    for b in rig.data.bones:
        n = b.name
        if n.startswith(FING_PRE) and n.endswith("." + side):
            out.add(n)
    return out


def palm_frame(rig, co, side):
    b = rig.data.bones["DEF-hand." + side]
    h = rig.matrix_world @ b.head_local
    t = rig.matrix_world @ b.tail_local
    L = (t - h).length
    u0 = (t - h) / L
    pts = []
    for c in co:
        d = c - h
        tc = min(max(d.dot(u0), 0.0), L)
        if tc / L >= TMIN and (d - u0 * tc).length <= RAD * L:
            pts.append(c)
    n = len(pts)
    c0 = sum(pts, Vector((0, 0, 0))) / max(1, n)
    M = [[0.0] * 3 for _ in range(3)]
    for q in pts:
        d = q - c0
        for a in range(3):
            for bb in range(3):
                M[a][bb] += d[a] * d[bb] / max(1, n)

    def jac(A0):
        A_ = [r[:] for r in A0]
        V = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
        for _ in range(60):
            if abs(A_[0][1]) + abs(A_[0][2]) + abs(A_[1][2]) < 1e-15:
                break
            for p_, q_ in ((0, 1), (0, 2), (1, 2)):
                if abs(A_[p_][q_]) < 1e-17:
                    continue
                th = (A_[q_][q_] - A_[p_][p_]) / (2 * A_[p_][q_])
                t_ = (1 if th >= 0 else -1) / (abs(th) + math.sqrt(th * th + 1))
                cc = 1 / math.sqrt(t_ * t_ + 1)
                ss = t_ * cc
                for k in range(3):
                    akp, akq = A_[k][p_], A_[k][q_]
                    A_[k][p_], A_[k][q_] = cc * akp - ss * akq, ss * akp + cc * akq
                for k in range(3):
                    apk, aqk = A_[p_][k], A_[q_][k]
                    A_[p_][k], A_[q_][k] = cc * apk - ss * aqk, ss * apk + cc * aqk
                for k in range(3):
                    vkp, vkq = V[k][p_], V[k][q_]
                    V[k][p_], V[k][q_] = cc * vkp - ss * vkq, ss * vkp + cc * vkq
        vals = [A_[i][i] for i in range(3)]
        vecs = [Vector((V[0][i], V[1][i], V[2][i])).normalized() for i in range(3)]
        idx = sorted(range(3), key=lambda i: -vals[i])
        return [vals[i] for i in idx], [vecs[i] for i in idx]

    vals, vecs = jac(M)
    u = vecs[0]
    if u.dot(u0) < 0:
        u = -u
    v = vecs[1]
    w = u.cross(v).normalized()
    return h, u, v, w, L, vals


def hull_dom(rig, co, side):
    pts = []
    for b in rig.data.bones:
        n = b.name
        if n == "DEF-hand." + side or n == "DEF-palm." + side or (n.startswith(FING_PRE) and n.endswith("." + side)):
            pts += [rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local]
    Lh = rig.data.bones["DEF-hand." + side].length
    bm = bmesh.new()
    for p in pts:
        bm.verts.new(p)
    bm.verts.ensure_lookup_table()
    bmesh.ops.convex_hull(bm, input=list(bm.verts))
    faces = [[v.index for v in f.verts] for f in bm.faces if f.is_valid]
    verts = [v.co.copy() for v in bm.verts]
    return BVHTree.FromPolygons(verts, faces, all_triangles=False), Lh


import json, os
MJ = None
mp = CAND + ".mask.json"
if os.path.exists(mp):
    MJ = json.load(open(mp))
o, rig, W, co = load(CAND)
res = {}
for side in "LR":
    h, u, v, w, L, vals = palm_frame(rig, co, side)
    bvh, Lh = hull_dom(rig, co, side)
    hk = "DEF-hand." + side
    ch = chain_names(rig, side)
    hv, t1, dom = [], 0, 0
    mset = set(MJ[side]) if MJ else None
    for i, c in enumerate(co):
        loc, nor, idx, d = bvh.find_nearest(c)
        if d is None or d > 0.8 * Lh:
            continue
        dom += 1
        if mset is not None:
            if i not in mset:
                continue
        else:
            dd = c - h
            tc = dd.dot(u)
            rad = (dd - u * tc).length
            if not (0.15 <= tc / L <= 1.0 and rad <= 0.55 * L):
                continue
        hv.append(W[i].get(hk, 0.0))
        top = max(W[i], key=W[i].get) if W[i] else ""
        if top in ch:
            t1 += 1
    hv.sort()
    p50 = hv[len(hv) // 2] if hv else 0.0
    p10 = hv[int(len(hv) * 0.1)] if hv else 0.0
    top1_ratio = t1 / max(1, dom)
    res[side] = dict(n=len(hv), p50=p50, p10=p10, mx=max(hv) if hv else 0.0, t1=top1_ratio)
    print("G  %s %s MASK-v1 n=%d p50=%.2f p10=%.2f max=%.2f top1_chain=%.3f" % (
        CAND.split("/")[-1][:22], side, len(hv), p50, p10, res[side]["mx"], top1_ratio))

g1 = all(res[s]["p50"] >= 0.3 for s in "LR")
g2 = abs(res["L"]["p10"] - res["R"]["p10"]) <= 0.1
g3 = all(res[s]["mx"] >= 0.6 and res[s]["t1"] >= 0.95 for s in "LR")

fing = [g for g in o.vertex_groups if g.name.startswith(FING_PRE)]
fmass = 0.0
for i in range(len(W)):
    fmass += sum(vv for k, vv in W[i].items() if k.startswith(FING_PRE))
nz = 0
for g in fing:
    idx = g.index
    if any(idx in [gg.group for gg in v.groups] for v in o.data.vertices):
        nz += 1
print("G  %s fingers=%d 有权重=%d 总质量=%.1f" % (CAND.split("/")[-1][:22], len(fing), nz, fmass))
g5 = len(fing) >= 24 and nz == len(fing)
if BASE:
    o2, rig2, W2, co2 = load(BASE)
    fm2 = sum(sum(vv for k, vv in W2[i].items() if k.startswith(FING_PRE)) for i in range(len(W2)))
    print("G  base fingers 总质量=%.1f" % fm2)
    g5 = g5 and fmass >= fm2
print("GATE %s G1=%s G2=%s G3=%s G5=%s" % (CAND.split("/")[-1][:22], g1, g2, g3, g5))
