"""rig_structure：绑定结构体检（纯结构，不看姿态）。

量的是「这套绑定本身」的结构指标，用来和同类资产横比：
  - 每顶点有效影响骨数（>1e-3）分布；>4 的顶点数（glTF/VRM 截断风险）
  - 每根骨：影响顶点数、权重总量、影响岛数（岛多 = 权重散在空间不相连处，LBS 会撕裂）
  - 零权重骨、权重和 != 1 的顶点数
  - 发链段数分布、父子接缝距离（tail 到子 head）
用法：blender -b --factory-startup -P rig_structure.py -- <blend> [out.json]
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0] if argv else bpy.data.filepath
OUT = argv[1] if len(argv) > 1 else "/tmp/rig_structure.json"

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
mesh = max(ms, key=lambda m: len(m.data.vertices))
me = mesh.data
gi = {g.index: g.name for g in mesh.vertex_groups}
nv = len(me.vertices)

ninf = np.zeros(nv, dtype=np.int32)
wsum = np.zeros(nv)
W = {}
for v in me.vertices:
    for g in v.groups:
        if g.weight > 1e-3:
            ninf[v.index] += 1
            wsum[v.index] += g.weight
            W.setdefault(gi.get(g.group, "?"), {})[v.index] = float(g.weight)
hist = {int(k): int(v) for k, v in zip(*np.unique(ninf, return_counts=True))}

adj = [[] for _ in range(nv)]
for e in me.edges:
    a, b = e.vertices
    adj[a].append(b)
    adj[b].append(a)


def islands(wb, thr=0.2):
    sel = set(v for v, w in wb.items() if w >= thr)
    seen, n = set(), 0
    for s in sel:
        if s in seen:
            continue
        n += 1
        stack = [s]
        seen.add(s)
        while stack:
            c = stack.pop()
            for nb in adj[c]:
                if nb in sel and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
    return n, len(sel)


bones, zero = [], []
for b in arm.data.bones:
    wb = W.get(b.name, {})
    mass = float(sum(wb.values()))
    isl, cnt = islands(wb) if wb else (0, 0)
    if mass <= 1e-6:
        zero.append(b.name)
    seam = None
    if b.children:
        seam = min(float((b.tail_local - c.head_local).length) for c in b.children)
    bones.append(dict(name=b.name, verts=cnt, mass=round(mass, 1), islands=isl,
                      len=round(float((b.tail_local - b.head_local).length), 4),
                      seam_mm=None if seam is None else round(seam * 1000, 2),
                      parent=b.parent.name if b.parent else None))

chains = {}
for b in arm.data.bones:
    if b.name.startswith("h") and "_" in b.name:
        chains.setdefault(b.name.split("_")[0], []).append(b.name)

# --- 网格壳数（连通分量） ---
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

# --- 每根骨的「最远受影响顶点」与「跨侧泄漏」 ---
co = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
far = []
xside = []
for b in arm.data.bones:
    wb = {v: w for v, w in W.get(b.name, {}).items() if w >= 0.3}
    if not wb:
        continue
    h, t = np.array(b.head_local[:]), np.array(b.tail_local[:])
    d = t - h
    dl = float(np.linalg.norm(d)) + 1e-12
    P = co[list(wb.keys())]
    proj = np.clip(((P - h) @ d) / dl, 0.0, dl)
    dist = np.linalg.norm(P - (h + proj[:, None] * (d / dl)), axis=1)
    far.append((round(float(dist.max()), 3), b.name, len(wb)))
    if b.name.endswith((".L", ".R")):
        sgn = 1.0 if b.name.endswith(".L") else -1.0
        # 跨侧要拿「身体中线」判，不能用骨中点：上臂骨中点在手臂一半处，
        # 肩膀一侧的顶点本来就在它的"内侧"，按骨中点算会误报 1500 个。
        wrong = P[(P[:, 1] * sgn) < -0.02]
        if len(wrong):
            xside.append((int(len(wrong)), b.name, round(float(np.abs(wrong[:, 1]).max()), 3)))

report = dict(src=os.path.basename(SRC), verts=nv, bones=len(arm.data.bones),
              groups=len(mesh.vertex_groups), chains=len(chains),
              chain_sizes={k: len(v) for k, v in sorted(chains.items())},
              influences_hist=hist, over4=int((ninf > 4).sum()),
              wsum_min=round(float(wsum.min()), 4), wsum_p1=round(float(np.percentile(wsum, 1)), 4),
              wsum_off_1=int((np.abs(wsum - 1.0) > 1e-3).sum()),
              zero_bones=zero, shells=int(nc), bones_detail=bones,
              far_weight=sorted(far, reverse=True)[:8],
              cross_side=sorted(xside, reverse=True)[:8])
write_json(OUT, report, indent=1)

multi = sorted([b for b in bones if b["islands"] > 1], key=lambda x: -x["islands"])
print("AUDIT " + json.dumps({k: report[k] for k in
      ("verts", "bones", "groups", "chains", "influences_hist", "over4",
       "wsum_min", "wsum_p1", "wsum_off_1")}, ensure_ascii=False))
print("AUDIT zero_bones=%d %s" % (len(zero), zero[:14]))
print("AUDIT multi_island=%d top=%s" % (len(multi), [(b["name"], b["islands"], b["verts"]) for b in multi[:6]]))
print("AUDIT seam_worst=%s" % sorted([(b["seam_mm"], b["name"]) for b in bones if b["seam_mm"] is not None],
                                     reverse=True)[:5])
print("AUDIT shells=%d" % nc)
print("AUDIT far_weight=%s" % sorted(far, reverse=True)[:6])
print("AUDIT cross_side=%s" % sorted(xside, reverse=True)[:6])
print("AUDIT wrote " + OUT)
