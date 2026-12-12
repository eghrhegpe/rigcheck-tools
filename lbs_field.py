# -*- coding: utf-8 -*-
"""lbs_field.py — 手工 LBS 位移场与腿区应变（不依赖 pose 求值/约束/NLA）

为什么不用 leg_strain 那条路：茉子上直设 pose.bones[...].matrix 被约束/求值覆盖，
depsgraph 求出的顶点纹丝不动（strain 恒 0）。这里自己算线性混合蒙皮：
    v' = Σ w_i · (M_pose_i · M_rest_i^-1) · v
只对指定骨叠加 delta（默认 foot.L/foot.R 沿 +z 平移），其余骨 delta = 恒等。

用法：blender -b --factory-startup -P lbs_field.py -- <blend> [--mm 40]
      [--bone foot] [--json out.json]
输出：LBS {json}：位移场按 z 带统计（p50/max）+ 腿区边应变 p99/max + 高带(cm)位移量
"""
import bpy
import sys
import json
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC = argv[0]
MM, BONEKEY, OUT = 40.0, "foot", None
for i, a in enumerate(argv):
    if a == "--mm" and i + 1 < len(argv):
        MM = float(argv[i + 1])
    if a == "--bone" and i + 1 < len(argv):
        BONEKEY = argv[i + 1]
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))

# rest 骨架（armature 空间 4x4）
bnames = [b.name for b in arm.data.bones]
bidx = {n: i for i, n in enumerate(bnames)}
R = np.array([np.array(b.matrix_local) for b in arm.data.bones])        # (B,4,4)
# pose delta：只对命中 BONEKEY 的骨加 z 平移
D = np.tile(np.eye(4), (len(bnames), 1, 1))
hit = [n for n in bnames if n.startswith(BONEKEY) or ("DEF-" + BONEKEY) in n]
for n in hit:
    D[bidx[n]][2, 3] = MM / 1000.0
# world 变换
A = np.array(arm.matrix_world)

names = [g.name for g in ob.vertex_groups]
gmap = np.array([bidx.get(n, -1) for n in names])   # 顶点组 -> 骨索引
nv = len(ob.data.vertices)
co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
H = co[:, 2].max() - co[:, 2].min()
zmin = co[:, 2].min()

# 逐顶点混合
new = co.copy()
wnrm = np.zeros(nv)
for i, v in enumerate(ob.data.vertices):
    acc = np.zeros(3)
    wsum = 0.0
    for g in v.groups:
        bi = gmap[g.group] if g.group < len(gmap) else -1
        if bi < 0 or g.weight <= 0:
            continue
        M = D[bi] @ R[bi]           # delta · rest（armature 空间）
        p = (A @ (M @ np.linalg.inv(R[bi])) @ np.linalg.inv(A)) @ np.append(co[i], 1.0)
        acc += g.weight * p[:3]
        wsum += g.weight
    if wsum > 1e-6:
        new[i] = acc / wsum
        wnrm[i] = wsum
    else:
        new[i] = co[i]

dz = (new[:, 2] - co[:, 2]) * 1000.0
d3 = np.linalg.norm(new - co, axis=1) * 1000.0

# 腿区边应变
edges = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges], dtype=int)
l0 = np.linalg.norm(co[edges[:, 0]] - co[edges[:, 1]], axis=1) * 1000.0
l1 = np.linalg.norm(new[edges[:, 0]] - new[edges[:, 1]], axis=1) * 1000.0
sel = l0 >= 2.5
d = np.abs(l1 - l0)

# z 带位移统计（十个带）
bands = []
for k in range(10):
    lo, hi = k / 10, (k + 1) / 10
    m = ((co[:, 2] - zmin) / H >= lo) & ((co[:, 2] - zmin) / H < hi)
    if m.sum() < 20:
        continue
    bands.append(dict(band=f"{lo:.1f}-{hi:.1f}", n=int(m.sum()),
                      dz_p50=round(float(np.percentile(dz[m], 50)), 2),
                      dz_max=round(float(dz[m].max()), 2),
                      d3_max=round(float(d3[m].max()), 2)))

# 主骨（权重最大）索引，供离线分析
top = np.full(nv, -1, dtype=int)
tw = np.zeros(nv)
for i, v in enumerate(ob.data.vertices):
    bw, bi2 = 0.0, -1
    for g in v.groups:
        if g.weight > bw:
            bw, bi2 = g.weight, (gmap[g.group] if g.group < len(gmap) else -1)
    top[i], tw[i] = bi2, bw
if OUT:
    np.savez(OUT.replace(".json", ".npz"), co=co, new=new, top=top, tw=tw,
             bnames=np.array(bnames, dtype=object), H=np.array([H, zmin]))

res = dict(src=SRC.split("/")[-1], mm=MM, bones=[n for n in hit],
           verts=nv, unmapped=int((wnrm < 1e-6).sum()),
           strain_p99=round(float(np.percentile(d[sel], 99)), 3) if sel.sum() else None,
           strain_max=round(float(d[sel].max()), 3) if sel.sum() else None,
           strain_n=int(sel.sum()), bands=bands)
print("LBS " + json.dumps(res, ensure_ascii=False))
if OUT:
    open(OUT, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
