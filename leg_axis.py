"""leg_axis.py — 补腿链（thigh/shin/foot L/R）并把腿从"刚性 hips"改成分段权重

现状（torso_axis 产出）：腿（part 1/2）整段刚性绑 DEF-hips，蹲不下去也迈不开。
本脚本按几何地标建腿链并把腿改成 z 分段权重：

- 髋 0.50H、膝 0.28H（截面半径最小处 rmax 0.040 vs 大腿 0.066）、踝 0.07H
- 左腿 = +lat（part 2，lat_mean +0.036），右腿 = −lat（part 1，−0.028）；与发链/手臂的 .L/.R 一致
- 权重：0.53H 以上留 hips（骨盆），0.53–0.47 融到 thigh，0.31–0.25 融到 shin，0.10–0.04 融到 foot

用法:
  blender -b --factory-startup <src.blend> -P leg_axis.py -- <dst.blend>
"""
import os as _o
sys.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))  # blender 的 sys.path 不含脚本目录

import bpy
from core.geom import smoothstep as _ss  # 唯一实现（core/geom.py）
import sys
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
dst = argv[0]

rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = mesh.data
Mw = mesh.matrix_world
V = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
n = len(V)
H = float(V[:, 2].max() - V[:, 2].min())
lo = float(V[:, 2].min())

part = None
for a in me.attributes:
    if a.name.startswith("part"):
        pa = a.data
        part = np.array([pa[i].value for i in range(len(V))])
        break

HIP_Z, KNEE_Z, ANKLE_Z = 0.50, 0.28, 0.07
# part -> (.L/.R, lat 符号)
LEG_PARTS = {2: ".L", 1: ".R"}

# ① 每侧地标：用该侧小腿柱的 lat/dep 均值当骨轴
side_x = {}
for pid, sfx in LEG_PARTS.items():
    m = part == pid
    shin = m & (V[:, 2] > lo + 0.10 * H) & (V[:, 2] < lo + 0.24 * H)
    thigh = m & (V[:, 2] > lo + 0.36 * H) & (V[:, 2] < lo + 0.46 * H)
    side_x[sfx] = dict(
        hip=(float(V[thigh, 1].mean()), float(np.median(V[thigh, 0]))),
        knee=(float(V[shin, 1].mean()), float(np.median(V[shin, 0]))),
        ankle=(float(V[shin, 1].mean()), float(np.median(V[shin, 0]))),
    )
    print("LA %s hip_lat=%.3f knee_lat=%.3f" % (sfx, side_x[sfx]["hip"][0], side_x[sfx]["knee"][0]))

bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
for sfx in (".L", ".R"):
    d = side_x[sfx]
    lat_h, dep_h = d["hip"]
    lat_k, dep_k = d["knee"]
    spec = {
        "DEF-thigh" + sfx: ((dep_h, lat_h, lo + HIP_Z * H), (dep_k, lat_k, lo + KNEE_Z * H)),
        "DEF-shin" + sfx: ((dep_k, lat_k, lo + KNEE_Z * H), (dep_k, lat_k, lo + ANKLE_Z * H)),
        "DEF-foot" + sfx: ((dep_k, lat_k, lo + ANKLE_Z * H),
                           (dep_k + 0.075 * H, lat_k, lo + 0.015 * H)),
    }
    for nm, (h, t) in spec.items():
        if nm in eb:
            eb.remove(eb[nm])
        b = eb.new(nm)
        b.head = h
        b.tail = t
        b.use_deform = True
    eb["DEF-thigh" + sfx].parent = eb.get("DEF-hips")
    eb["DEF-shin" + sfx].parent = eb["DEF-thigh" + sfx]
    eb["DEF-shin" + sfx].use_connect = True
    eb["DEF-foot" + sfx].parent = eb["DEF-shin" + sfx]
    eb["DEF-foot" + sfx].use_connect = True
bpy.ops.object.mode_set(mode="OBJECT")
print("LA bones", [b.name for b in rig.data.bones if "thigh" in b.name or "shin" in b.name or "foot" in b.name])

for nm in ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"):
    if nm not in mesh.vertex_groups:
        mesh.vertex_groups.new(name=nm)
GI = {g.name: g.index for g in mesh.vertex_groups}




def leg_weights(z, sfx):
    """z 归一化高度 → {骨: 权重}；髋/膝/踝各留 0.06/0.06/0.06 的过渡带。"""
    th = "DEF-thigh" + sfx
    sh = "DEF-shin" + sfx
    ft = "DEF-foot" + sfx
    if z > HIP_Z + 0.03:
        return {"DEF-hips": 1.0}
    if z > HIP_Z - 0.03:
        u = _ss((HIP_Z + 0.03 - z) / 0.08)
        return {"DEF-hips": 1 - u, th: u}
    if z > KNEE_Z + 0.04:
        return {th: 1.0}
    if z > KNEE_Z - 0.04:
        u = _ss((KNEE_Z + 0.04 - z) / 0.08)
        return {th: 1 - u, sh: u}
    if z > ANKLE_Z + 0.03:
        return {sh: 1.0}
    if z > ANKLE_Z - 0.03:
        u = _ss((ANKLE_Z + 0.03 - z) / 0.08)
        return {sh: 1 - u, ft: u}
    return {ft: 1.0}


# ② 覆盖旧的"刚性 hips"：腿部件的权重全部重算（这些顶点原本就是本脚本上一轮写的 hips 1.0）
for v in me.vertices:
    i = v.index
    if part is None or int(part[i]) not in LEG_PARTS:
        continue
    sfx = LEG_PARTS[int(part[i])]
    zn = (V[i, 2] - lo) / H
    for gg in list(v.groups):
        mesh.vertex_groups[gg.group].remove([i])
    for nm, w in leg_weights(zn, sfx).items():
        if w > 1e-4:
            mesh.vertex_groups[GI[nm]].add([i], w, "REPLACE")
bpy.context.view_layer.update()

# ③ 腿内平滑 6 次（允许组 = hips + 该侧三骨）
NB = [[] for _ in range(n)]
for e in me.edges:
    a, b = e.vertices
    NB[a].append(b)
    NB[b].append(a)
wmap = [{g.group: g.weight for g in v.groups if g.weight > 1e-4} for v in me.vertices]
for pid, sfx in LEG_PARTS.items():
    idxs = [i for i in range(n) if part is not None and int(part[i]) == pid]
    bs = set(idxs)
    allow = {GI["DEF-hips"], GI["DEF-thigh" + sfx], GI["DEF-shin" + sfx], GI["DEF-foot" + sfx]}
    for _ in range(6):
        new = {}
        for i in idxs:
            acc = {}
            cnt = 0
            for j in NB[i]:
                if j not in bs:
                    continue
                for gr, w in wmap[j].items():
                    if gr in allow:
                        acc[gr] = acc.get(gr, 0.0) + w
                cnt += 1
            if not cnt:
                continue
            cur = {gr: w for gr, w in wmap[i].items() if gr in allow}
            if not cur:
                continue
            merged = {gr: 0.5 * cur.get(gr, 0.0) + 0.5 * acc.get(gr, 0.0) / cnt
                      for gr in set(acc) | set(cur)}
            t = sum(merged.values()) or 1.0
            new[i] = {gr: w / t for gr, w in merged.items() if w > 1e-4}
        for i, w in new.items():
            wmap[i] = w
    for i in idxs:
        if not wmap[i]:
            continue
        for gg in list(me.vertices[i].groups):
            mesh.vertex_groups[gg.group].remove([i])
        for gr, ww in wmap[i].items():
            mesh.vertex_groups[gr].add([i], ww, "REPLACE")
print("LA smoothed")

# ④ 亚毫米短边权重对齐：膝/踝这类高密度折边里，0.49mm 的边两侧最多隔 0.18 权重，
# 弯 50° 就是 3.5mm 的台阶（实测 7.2×）。对这种边强制两端同权重——密集网格放不下梯度。
short_edges = [(e.vertices[0], e.vertices[1]) for e in me.edges
               if (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length < 0.0015]
for _ in range(3):
    for a, b in short_edges:
        pa_, pb_ = part[a], part[b]
        if pa_ not in LEG_PARTS or pb_ not in LEG_PARTS:
            continue
        wa = {g.group: g.weight for g in me.vertices[a].groups if g.weight > 1e-4}
        wb = {g.group: g.weight for g in me.vertices[b].groups if g.weight > 1e-4}
        if not wa or not wb:
            continue
        merged = {gr: 0.5 * wa.get(gr, 0.0) + 0.5 * wb.get(gr, 0.0) for gr in set(wa) | set(wb)}
        t = sum(merged.values()) or 1.0
        merged = {gr: w / t for gr, w in merged.items() if w > 1e-4}
        for i in (a, b):
            for gg in list(me.vertices[i].groups):
                mesh.vertex_groups[gg.group].remove([i])
            for gr, ww in merged.items():
                mesh.vertex_groups[gr].add([i], ww, "REPLACE")
bpy.context.view_layer.update()
print("LA short_edges_aligned", len(short_edges))

sums = {}
for nm in ("DEF-hips", "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L",
           "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"):
    k = GI[nm]
    w = np.zeros(n)
    for v in me.vertices:
        for g in v.groups:
            if g.group == k:
                w[v.index] = g.weight
    sums[nm] = round(float(w.sum()), 1)
print("LA weight_sums", sums)

bpy.ops.wm.save_as_mainfile(filepath=dst)
print("LA SAVED", dst)
