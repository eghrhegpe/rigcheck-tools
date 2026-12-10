"""wgeo：测地参数化 + α 混合 + 软限幅的权重注入。

三处与 wprofile 不同：
1) 参数 s 用「踝关节到顶点的图上 Dijkstra 距离(mm)」，不用绝对 z——靴筒弯曲也能对上；
2) 不替换，混合：w = α·剖面 + (1-α)·现状，α = α_dist(s) × α_shell，默认 α_shell=1；
3) 限幅用 tanh 软夹：Δ' = Dmax·tanh(Δ/Dmax)，处处可导，不留平台折角。

用法：blender -b --factory-startup -P wgeo.py -- <blend> --side R|L|both
       --s0 5 --zc 28 --bw 85 --dmax 0.1 --alo 40 --ahi 120 [--save out.blend] [--dump α]
输出：GEO <json>
"""
import heapq
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]


def opt(n, d):
    return type(d)(argv[argv.index(n) + 1]) if n in argv else d


SIDES = ["R", "L"] if opt("--side", "both") == "both" else [opt("--side", "both")]
S0 = opt("--s0", 5.0); ZC = opt("--zc", 28.0); BW = opt("--bw", 85.0)
DMAX = opt("--dmax", 0.1); ALO = opt("--alo", 40.0); AHI = opt("--ahi", 120.0)
MM = opt("--mm", 40.0); BAND0 = opt("--band0", 8.0)
SAVE = opt("--save", "")
RAD = opt("--rad", 0.0)                 # 顶点到小腿骨段距离超过 RAD(mm) 视为外挂衣料，α=0

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False); o.hide_viewport = False
for n in ("thigh_parent.L", "thigh_parent.R"):
    if arm.pose.bones.get(n):
        arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def snap():
    out = {}
    for m in ms:
        e = m.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = e.to_mesh()
        out[m.name] = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices], dtype=np.float64)
        e.to_mesh_clear()
    return out


rest = snap()


def smoothstep(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


res = {}
for side in SIDES:
    best, n_best = None, -1
    for m in ms:
        gi = {g.name: g.index for g in m.vertex_groups}
        if not {f"DEF-foot.{side}", f"DEF-shin.{side}"} & set(gi):
            continue
        idx = {gi[n] for n in (f"DEF-foot.{side}", f"DEF-shin.{side}") if n in gi}
        cnt = sum(1 for v in m.data.vertices if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
        if cnt > n_best:
            best, n_best = m, cnt
    me = best.data
    vg = {g.name: g.index for g in best.vertex_groups}
    restv = rest[best.name]
    zmm = restv[:, 2] * 1000.0

    def wget(name):
        gi = vg.get(name, -1); w = np.zeros(len(me.vertices))
        if gi >= 0:
            for v in me.vertices:
                for g in v.groups:
                    if g.group == gi:
                        w[v.index] = g.weight
        return w

    Wf = wget(f"DEF-foot.{side}"); Ws = wget(f"DEF-shin.{side}"); Wt = wget(f"DEF-toe.{side}")
    fv = np.where(Wf > 0.5)[0]
    xsign = float(np.sign(sum(np.sign(restv[i, 0]) for i in fv)) or 1.0)
    knee_z = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].head).z * 1000.0
    inside = ((restv[:, 0] * xsign) > 0) & (zmm >= BAND0) & (zmm < knee_z - 30.0)

    # 邻接（边长 mm）：只在腿侧区域建图，避免 Dijkstra 绕全身把距离拉爆
    nv = len(me.vertices)
    zone = ((restv[:, 0] * xsign) > 0) & (zmm < knee_z - 25.0) & (zmm > 2.0)
    adj = [[] for _ in range(nv)]
    for e in me.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        if not (zone[a] and zone[b]):
            continue
        d = float(np.linalg.norm(restv[a] - restv[b])) * 1000.0
        adj[a].append((b, d)); adj[b].append((a, d))

    # 种子：踝关节（shin tail）附近 6mm 且本侧的顶点
    ankle = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].tail)
    d_ank = np.linalg.norm(restv - np.array(ankle[:]), axis=1) * 1000.0
    d_ank = np.where(zone, d_ank, np.inf)
    seed = np.where(d_ank < 8.0)[0]
    if len(seed) == 0:
        seed = np.array([int(np.argmin(d_ank))])
    dist = np.full(nv, np.inf)
    pq = []
    for s in seed:
        dist[s] = 0.0; heapq.heappush(pq, (0.0, int(s)))
    while pq:
        d0, v = heapq.heappop(pq)
        if d0 > dist[v]:
            continue
        for w2, wt in adj[v]:
            nd = d0 + wt
            if nd < dist[w2]:
                dist[w2] = nd; heapq.heappush(pq, (nd, w2))
    geo = np.where(np.isfinite(dist), dist, np.nan)

    def apply(s0, zc, bw, dmax, alo, ahi):
        sg = 0.5 * (1.0 + np.tanh((geo - zc) / bw))
        sg0 = 0.5 * (1.0 + np.tanh((s0 - zc) / bw))
        f = 1.0 - np.clip((sg - sg0) / max(1.0 - sg0, 1e-6), 0.0, 1.0)
        f = np.where(geo < s0, 1.0, f)
        f = np.where(np.isnan(geo), 1.0, f)          # NaN 顶点不注入，避免污染权重
        alpha = 1.0 - smoothstep(alo, ahi, geo)      # 踝附近强注入，向上衰减
        if RAD > 0:                                   # 离骨太远 = 裙摆/外套，不注入
            h = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].head)[:]
            t = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].tail)[:]
            hv = np.array(h); tv = np.array(t); seg = tv - hv
            Pv = restv
            u = np.clip(((Pv - hv) @ seg) / max(seg @ seg, 1e-9), 0.0, 1.0)
            dseg = np.linalg.norm(Pv - (hv + u[:, None] * seg), axis=1) * 1000.0
            alpha = np.where(dseg > RAD, 0.0, alpha)
        alpha = np.where(np.isnan(geo), 0.0, alpha) * (1.0 if True else 1.0)
        free = np.clip(1.0 - Wt, 0.0, 1.0)
        tgt_f = free * f; tgt_s = free * (1.0 - f)
        df = tgt_f - Wf; ds = tgt_s - Ws
        if dmax > 0:                                  # 软夹：处处可导，无平台
            df = dmax * np.tanh(df / dmax); ds = dmax * np.tanh(ds / dmax)
        nf = np.clip(Wf + alpha * df, 0.0, 1.0)
        ns = np.clip(Ws + alpha * ds, 0.0, 1.0)
        return nf, ns, alpha, f

    def write(nf, ns):
        idx = np.where(inside)[0].tolist()
        for name, arr in ((f"DEF-foot.{side}", nf), (f"DEF-shin.{side}", ns)):
            if name not in vg:
                continue
            g = best.vertex_groups[vg[name]]
            g.remove(idx)
            for i in idx:
                if arr[i] > 1e-4:
                    g.add([int(i)], float(arr[i]), 'REPLACE')

    def measure():
        ik = arm.pose.bones[f"foot_ik.{side}"]
        base = ik.matrix.copy()
        ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ base
        bpy.context.view_layer.update()
        cur = snap()[best.name]
        E = np.array([e.vertices[:] for e in me.edges], dtype=np.int64)
        be = E[inside[E[:, 0]] & inside[E[:, 1]]]
        bl0 = np.linalg.norm(restv[be[:, 0]] - restv[be[:, 1]], axis=1)
        l1 = np.linalg.norm(cur[be[:, 0]] - cur[be[:, 1]], axis=1)
        inc = (l1 - bl0) * 1000.0
        ik.matrix = base
        bpy.context.view_layer.update()
        return inc, bl0

    nf, ns, alpha, f = apply(S0, ZC, BW, DMAX, ALO, AHI)
    write(nf, ns)
    bpy.context.view_layer.update()
    inc, bl0 = measure()
    res[side] = dict(max=round(float(inc.max()), 3),
                     p99=round(float(np.percentile(inc, 99)), 3),
                     short=round(float(inc[bl0 * 1000 < 4].max()) if (bl0 * 1000 < 4).any() else 0.0, 3),
                     geo_med=round(float(np.nanmedian(geo)), 1),
                     geo_max=round(float(np.nanmax(geo)), 1),
                     alpha_mean=round(float(alpha[inside].mean()), 3),
                     dw_max=round(float(np.abs(nf - Wf).max()), 3))

print("GEO", json.dumps(res, ensure_ascii=False))
if SAVE:
    bpy.ops.wm.save_as_mainfile(filepath=SAVE)
