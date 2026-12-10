"""neighbor_scan：抬脚时最差边到底被哪些骨牵动，以及相邻骨在腿段渗透有多深。

为什么单独一支：`ik_worst_edges` 只打最差边两端权重，看不出「相邻骨（twist/thigh/toe）
有没有渗进小腿带」，也看不出最差边是不是短边放大（l0 小、绝对增量小但相对应变大）。
本支做三件事：① 逐骨权重沿 z 剖面（看渗透深度）；② 按相对应变（inc/l0）排序；
③ 参数消融：把指定骨组在踝上带内清零再复测，看峰值是否真由该骨造成。
用法：blender -b --factory-startup -P neighbor_scan.py -- <blend> [--side L|R] [--mm 40]
       [--band 0,220] [--drop DEF-thigh.L,DEF-toe.L] [--json out.json]
"""
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]


def opt(name, default):
    if name not in argv:
        return default
    i = argv.index(name) + 1
    return type(default)(argv[i]) if i < len(argv) else default


SIDE = opt("--side", "L")
MM = opt("--mm", 40.0)
BAND = [float(x) for x in opt("--band", "0,260").split(",")]
DROP = [s for s in opt("--drop", "").split(",") if s]
OUTJ = opt("--json", "")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

PAR = [n for n in ("thigh_parent.L", "thigh_parent.R") if arm.pose.bones.get(n)]
for n in PAR:
    arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def snap():
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for m in ms:
        e = m.evaluated_get(dg)
        me = e.to_mesh()
        out[m.name] = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices], dtype=np.float64)
        e.to_mesh_clear()
    return out


REST = snap()
ik = arm.pose.bones.get(f"foot_ik.{SIDE}")
if ik and MM:
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
bpy.context.view_layer.update()
CUR = snap()

# 选网格
target, best = None, -1
for m in ms:
    gi = {g.index for g in m.vertex_groups if g.name in (f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}")}
    if not gi:
        continue
    n = sum(1 for v in m.data.vertices if any(g.group in gi and g.weight > 0.2 for g in v.groups))
    if n > best:
        target, best = m, n
mesh = target
me = mesh.data
mz = mesh.matrix_world
xs = np.array([(mz @ v.co).x for v in me.vertices])
zs = np.array([(mz @ v.co).z for v in me.vertices]) * 1000.0
gi_foot = {g.index for g in mesh.vertex_groups if g.name == f"DEF-foot.{SIDE}"}
fv = [v for v in me.vertices if any(g.group in gi_foot and g.weight > 0.5 for g in v.groups)]
xs_side = np.sign(np.sum([np.sign(xs[v.index]) for v in fv])) or 1.0
side_ok = (xs * xs_side) > 0

name_of = {g.index: g.name for g in mesh.vertex_groups}
eidx = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
keep = side_ok[eidx[:, 0]] & side_ok[eidx[:, 1]]
R, C = REST[mesh.name], CUR[mesh.name]
l0 = np.linalg.norm(R[eidx[:, 0]] - R[eidx[:, 1]], axis=1)  # m
l0mm = l0 * 1000.0
l1 = np.linalg.norm(C[eidx[:, 0]] - C[eidx[:, 1]], axis=1)
inc = (l1 - l0) * 1000.0
rel = np.where(l0mm > 1e-6, inc / np.maximum(l0mm, 1e-6) * 100.0, 0.0)  # 相对应变 %

# ① 逐骨 z 剖面（两侧都算，但只打印本侧主导骨 + 邻骨）
groups = [g for g in mesh.vertex_groups if any(k in g.name for k in
          ("DEF-foot", "DEF-toe", "DEF-shin", "DEF-thigh", "DEF-spine", "DEF-pelvis"))
          and g.name.endswith("." + SIDE)]
prof = {}
step = 20.0
edges_z = np.arange(BAND[0], BAND[1] + step, step)
for g in groups:
    gi = g.index
    w = np.zeros(len(me.vertices))
    for v in me.vertices:
        for gr in v.groups:
            if gr.group == gi:
                w[v.index] = gr.weight
    vals = []
    for z0 in edges_z[:-1]:
        sel = (zs >= z0) & (zs < z0 + step) & side_ok
        vals.append(round(float(w[sel].mean()), 3) if sel.any() else None)
    prof[g.name] = vals
print("PROFILE_Z", json.dumps([f"{int(a)}-{int(b)}" for a, b in zip(edges_z[:-1], edges_z[1:])]))
for k, v in prof.items():
    print("PROFILE", k, json.dumps(v))

# ② 排序
def wstr(vi):
    vs = sorted([(name_of[g.group], round(g.weight, 3)) for g in me.vertices[vi].groups
                 if g.weight > 0.02], key=lambda t: -t[1])
    return vs


valid = keep & (l0mm >= 1.0)  # 除零长边（重复顶点）伪影
order_abs = np.argsort(-np.where(valid, inc, -1e9))[:8]
order_rel = np.argsort(-np.where(valid & (((zs[eidx[:, 0]] + zs[eidx[:, 1]]) / 2) <= BAND[1]), rel, -1e9))[:8]
print("TOP_ABS")
for i in order_abs:
    print(f"  {inc[i]:.2f}mm l0 {l0mm[i]:.2f} rel {rel[i]:.1f}% z {zs[eidx[i,0]]:.0f}/{zs[eidx[i,1]]:.0f} "
          f"{wstr(eidx[i,0])} <> {wstr(eidx[i,1])}")
print("TOP_REL")
for i in order_rel:
    print(f"  {rel[i]:.1f}% inc {inc[i]:.2f}mm l0 {l0mm[i]:.2f} z {zs[eidx[i,0]]:.0f}/{zs[eidx[i,1]]:.0f} "
          f"{wstr(eidx[i,0])} <> {wstr(eidx[i,1])}")

# ③ 消融：把 --drop 骨组在带内权重清零并重归一，再测
if DROP:
    for nm in DROP:
        g = mesh.vertex_groups.get(nm)
        if g is None:
            print("DROP_MISS", nm)
            continue
        for v in me.vertices:
            if not (BAND[0] <= zs[v.index] <= BAND[1] and side_ok[v.index]):
                continue
            ws = [(gr.group, gr.weight) for gr in v.groups]
            if not any(gr == g.index and wt > 1e-6 for gr, wt in ws):
                continue
            g.remove([v.index])
            rest = [(gr, wt) for gr, wt in ws if gr != g.index]
            tot = sum(wt for _, wt in rest)
            if tot > 1e-9:
                for gr, wt in rest:
                    mesh.vertex_groups[gr].add([v.index], wt / tot, 'REPLACE')
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    e = mesh.evaluated_get(dg)
    m2 = e.to_mesh()
    AFTER = np.array([(e.matrix_world @ v.co)[:] for v in m2.vertices], dtype=np.float64)
    e.to_mesh_clear()
    l2 = np.linalg.norm(AFTER[eidx[:, 0]] - AFTER[eidx[:, 1]], axis=1)
    inc2 = (l2 - l0) * 1000.0
    print("ABLATE", json.dumps({"drop": DROP, "band": BAND, "side": SIDE,
                                "before": round(float(inc[keep].max()), 2),
                                "after": round(float(np.where(keep, inc2, -1e9).max()), 2)}))
    if OUTJ:
        json.dump({"profile": prof, "bins": [f"{int(a)}-{int(b)}" for a, b in zip(edges_z[:-1], edges_z[1:])],
                   "ablate": {"before": float(np.where(keep, inc, -1e9).max()), "after": float(np.where(keep, inc2, -1e9).max())}},
                  open(OUTJ, "w"), ensure_ascii=False)
elif OUTJ:
    json.dump({"profile": prof, "bins": [f"{int(a)}-{int(b)}" for a, b in zip(edges_z[:-1], edges_z[1:])]},
              open(OUTJ, "w"), ensure_ascii=False)
print("NEIGHBOR_SCAN_DONE")
