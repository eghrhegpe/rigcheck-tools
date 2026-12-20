"""part_audit：拆分件体检——按 `part` 属性与 Tripo 材质两种口径，看"一件里混了多少东西"。

判据（都能量化）：
  - 骨纯度 impurity = 1 − 该件里最大那根骨占的权重份额（高 = 一件里跨了多个关节）
  - 高度跨度 span = (zmax−zmin)/身高的  （高 = 一件贯穿多个绑带，没法按件定策略）
  - 壳数 shells（分件网格里一件可能由几百个壳组成）
  - 跨侧：一件同时有 y>+20mm 与 y<−20mm 的顶点（左右混在一件里）
用法：blender -b --factory-startup -P part_audit.py -- <blend> [out.json]
"""
import tempfile
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0] if argv else bpy.data.filepath
OUT = argv[1] if len(argv) > 1 else os.path.join(tempfile.gettempdir(), "part_audit.json")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = pick_largest_armature()
mesh = max([o for o in bpy.data.objects if o.type == 'MESH'], key=lambda m: len(m.data.vertices))
me = mesh.data
gi = {g.index: g.name for g in mesh.vertex_groups}
co = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
H = float(co[:, 2].max() - co[:, 2].min())

# 壳（连通分量）
nv = len(me.vertices)
adj = [[] for _ in range(nv)]
for e in me.edges:
    a, b = e.vertices
    adj[a].append(b)
    adj[b].append(a)
comp = np.full(nv, -1, dtype=np.int64)
nc = 0
for i in range(nv):
    if comp[i] != -1:
        continue
    stack = [i]
    comp[i] = nc
    while stack:
        c = stack.pop()
        for nb in adj[c]:
            if comp[nb] == -1:
                comp[nb] = nc
                stack.append(nb)
    nc += 1

# 顶点 → 主导骨
dom = np.full(nv, -1, dtype=np.int64)
ro = np.zeros(nv)
for v in me.vertices:
    if v.groups:
        g = max(v.groups, key=lambda x: x.weight)
        dom[v.index] = g.group
        ro[v.index] = g.weight


def audit(keys, label):
    out = []
    for k, ids in keys.items():
        ids = np.array(ids)
        if not len(ids):
            continue
        z = co[ids, 2]
        y = co[ids, 1]
        cnt = {}
        for i in ids:
            if dom[i] >= 0:
                cnt[gi[dom[i]]] = cnt.get(gi[dom[i]], 0) + 1
        tot = sum(cnt.values()) or 1
        top = sorted(cnt.items(), key=lambda x: -x[1])[:3]
        imp = 1.0 - top[0][1] / tot if top else 1.0
        out.append(dict(key=int(k), verts=int(len(ids)), shells=int(len(set(comp[ids].tolist()))),
                        z=[round(float(z.min()), 3), round(float(z.max()), 3)],
                        span=round(float((z.max() - z.min()) / H), 3),
                        cross_side=bool((y > 0.02).any() and (y < -0.02).any()),
                        top_bones=[[n, round(v / tot, 2)] for n, v in top],
                        impurity=round(imp, 2)))
    out.sort(key=lambda x: -x["impurity"])
    return dict(label=label, groups=len(out), detail=out)


# 口径 A：part 属性
attr = me.attributes.get("part")
keys_a = {}
if attr:
    arr = np.zeros(nv, dtype=np.int64)
    attr.data.foreach_get("value", arr)
    for i in range(nv):
        keys_a.setdefault(int(arr[i]), []).append(i)

# 口径 B：Tripo 材质（每个 vertex 取相邻面的最大材质）
# 单材质网格上 Blender 不建 `material_index` 属性（v24 实测 KeyError）；
# 面自带的 material_index 属性始终存在（单材质恒为 0），走 polygons 读取。
mi = np.zeros(len(me.polygons), dtype=np.int64)
me.polygons.foreach_get("material_index", mi)
keys_b = {}
for p in me.polygons:
    for vi in p.vertices:
        keys_b.setdefault(int(mi[p.index]), set()).add(vi)
keys_b = {k: sorted(v) for k, v in keys_b.items()}

rep = dict(src=os.path.basename(SRC), H=round(H, 3), shells=int(nc),
           part_attr=audit(keys_a, "part"), tripo_mat=audit(keys_b, "material"))
write_json(OUT, rep, indent=1)

a = rep["part_attr"]
print("AUDIT part_groups=%d  impure>0.35: %d  span>0.25: %d" % (
    a["groups"], sum(1 for r in a["detail"] if r["impurity"] > 0.35),
    sum(1 for r in a["detail"] if r["span"] > 0.25)))
for r in a["detail"][:10]:
    print("  PART %2d v=%5d shells=%4d z=%.2f-%.2f span=%.2f imp=%.2f %s" % (
        r["key"], r["verts"], r["shells"], r["z"][0], r["z"][1], r["span"], r["impurity"],
        [b[0] for b in r["top_bones"]]))
b = rep["tripo_mat"]
print("AUDIT mat_groups=%d  impure>0.35: %d" % (
    b["groups"], sum(1 for r in b["detail"] if r["impurity"] > 0.35)))
print("AUDIT wrote " + OUT)
