"""wharmonic：小腿带内解调和方程重构权重（固定带边界，Dirichlet 边界条件）。

为什么比「迭代平滑」靠谱：`wsmooth_band` 是对整条带做平均，边界也在动，台阶会被推到带边；
调和重构只解带内未知量、把带边界权重钉死，解满足最大值原理——非负、和为 1、无局部极值，
天然不会造新台阶。R 侧「越平滑越差」正是边界在动导致的。
用法：blender -b --factory-startup -P wharmonic.py -- <blend> <out.blend>
       --side L|R --z0 60 --z1 220 [--zfix 6] [--bones ...]
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


def opt(name, default):
    if name not in argv:
        return default
    i = argv.index(name) + 1
    return type(default)(argv[i]) if i < len(argv) else default


SIDE = opt("--side", "L")
Z0 = opt("--z0", 60.0)
Z1 = opt("--z1", 220.0)
ZFIX = opt("--zfix", 6.0)
BONES = [b for b in opt("--bones", "").split(",") if b] or [f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}", f"DEF-toe.{SIDE}"]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
mesh = max(ms, key=lambda m: sum(1 for g in m.vertex_groups if g.name in BONES))
me = mesh.data
mz = mesh.matrix_world
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64) * 1000.0
order = [b for b in BONES if mesh.vertex_groups.get(b)]
W = np.zeros((len(me.vertices), len(order)))
for j, b in enumerate(order):
    gi = mesh.vertex_groups[b].index
    for v in me.vertices:
        for gr in v.groups:
            if gr.group == gi:
                W[v.index, j] = gr.weight
xs, zs = co[:, 0], co[:, 2]
gi_foot = mesh.vertex_groups[f"DEF-foot.{SIDE}"].index
fv = [v.index for v in me.vertices if any(gr.group == gi_foot and gr.weight > 0.5 for gr in v.groups)]
xsign = float(np.sign(sum(np.sign(xs[i]) for i in fv)) or 1.0)
inside = ((xs * xsign) > 0) & (zs >= Z0) & (zs <= Z1)

# ---- 建子图（只取带内顶点 + 全在带内的面） ----
sub_ids = np.where(inside)[0]
mapping = {int(v): i for i, v in enumerate(sub_ids)}
faces = []
for p in me.polygons:
    vs = [int(v) for v in p.vertices]
    if not all(inside[v] for v in vs):
        continue
    ids = [mapping[v] for v in vs]
    for k in range(1, len(ids) - 1):        # 多边形按扇形三角化
        faces.append([ids[0], ids[k], ids[k + 1]])
faces = faces
faces = np.array(faces, dtype=np.int64) if faces else np.zeros((0, 3), dtype=np.int64)
if len(faces) == 0:
    raise SystemExit("NO_FACES_IN_BAND")
co_sub = co[sub_ids]
n = len(sub_ids)
adj = [dict() for _ in range(n)]
for tri in faces:
    for a, b, c in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        u, v = co_sub[tri[b]] - co_sub[tri[a]], co_sub[tri[c]] - co_sub[tri[a]]
        cr = np.linalg.norm(np.cross(u, v))
        w = 0.5 * float(np.dot(u, v) / max(cr, 1e-9))
        if np.isfinite(w) and w > 1e-6:
            for i, j in ((int(tri[b]), int(tri[c])), (int(tri[c]), int(tri[b]))):
                adj[i][j] = max(adj[i].get(j, 0.0), w)   # 钝角取 0 下限，避免负权

nb = set()
for e in me.edges:
    a, b = e.vertices
    if inside[a] and not inside[b]:
        nb.add(int(a))
    elif inside[b] and not inside[a]:
        nb.add(int(b))
nb |= set(int(v) for v in sub_ids if zs[v] <= Z0 + ZFIX or zs[v] >= Z1 - ZFIX)
fix = np.array([mapping[v] for v in nb if v in mapping], dtype=np.int64)
fixed_mask = np.zeros(n, dtype=bool)
fixed_mask[fix] = True

solved = W[sub_ids].copy()
# Jacobi 欠松弛：固定边界不动，只迭代内部（收敛到带内调和解）
dsum = np.array([sum(d.values()) or 1.0 for d in adj])
for it in range(1200):
    new = solved.copy()
    for i in range(n):
        if fixed_mask[i] or not adj[i]:
            continue
        acc = np.zeros((len(order),))
        for j, w in adj[i].items():
            acc += w * solved[j]
        new[i] = 0.7 * (acc / dsum[i]) + 0.3 * solved[i]
    delta = np.abs(new - solved).max()
    solved = new
    if delta < 1e-5:
        break
solved = np.clip(solved, 0.0, None)
tot = solved.sum(axis=1)
ok = tot > 1e-9
solved[ok] /= tot[ok, None]
for j, b in enumerate(order):
    g = mesh.vertex_groups[b]
    g.remove(sub_ids.tolist())
    for i, v in enumerate(sub_ids):
        if solved[i, j] > 1e-6:
            g.add([int(v)], float(solved[i, j]), 'REPLACE')
print("WHARMONIC", json.dumps({"side": SIDE, "z": [Z0, Z1], "band_verts": int(inside.sum()),
                               "faces": int(len(faces)), "fix": int(len(fix)), "iters": int(it)}))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
