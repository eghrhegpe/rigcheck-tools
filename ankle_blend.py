# -*- coding: utf-8 -*-
"""ankle_blend.py — 踝区 foot|shin 硬切改渐变（只动权重，扩 N 环，其余一律不碰）

定位依据（ik_edge_field --band）：抬脚 40mm 时 d 最大的边全在脚背前侧
mid≈(x 71–100, y −117…−133, z 31–39mm)，两端各 1.0，一端 DEF-foot、一端 DEF-shin.001。
本脚本把这些边的端点扩 N 环，按 z 在 [z0,z1] 间把「踝系总权重」重新分配给 foot / shin.001，
不新增骨、不改几何、不动带外顶点。

用法：blender -b --factory-startup -P ankle_blend.py -- <in.blend> <out.blend>
      [--z0 0.020] [--z1 0.055] [--rings 2] [--side L] [--dry]
输出：ANKLEBLEND {json}
"""
import bpy
import sys
import json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
Z0, Z1, RINGS, SIDE = 0.020, 0.055, 2, "L"
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--z0" and i + 1 < len(argv):
        Z0 = float(argv[i + 1])
    if a == "--z1" and i + 1 < len(argv):
        Z1 = float(argv[i + 1])
    if a == "--rings" and i + 1 < len(argv):
        RINGS = int(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
names = {g.index: g.name for g in ob.vertex_groups}
gi = {v: k for k, v in names.items()}
co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
z = co[:, 2]

FOOT = [n for n in (f"DEF-foot.{SIDE}", f"DEF-foot.{SIDE}.001") if n in gi]
SHIN = [n for n in (f"DEF-shin.{SIDE}.001", f"DEF-shin.{SIDE}", f"DEF-shin.{SIDE}.002") if n in gi]
print("ANKLE groups foot", FOOT, "shin", SHIN)
FS = {gi[n] for n in FOOT}
SS = {gi[n] for n in SHIN}

# 种子：z 带内且同时沾 foot/shin 的顶点（硬切两侧都在这里）
seed = [v.index for v in ob.data.vertices if Z0 <= z[v.index] <= Z1 and
        any(g.group in FS for g in v.groups) and any(g.group in SS for g in v.groups)]
# 另加：z 带内只沾其中一边的（补齐硬切另一侧）
alone = [v.index for v in ob.data.vertices if Z0 <= z[v.index] <= Z1 and
         (any(g.group in FS for g in v.groups) or any(g.group in SS for g in v.groups))]
sel = set(seed) | set(alone)

# 扩环
adj = {}
for e in ob.data.edges:
    a, b = e.vertices
    adj.setdefault(a, []).append(b)
    adj.setdefault(b, []).append(a)
front = set(sel)
for _ in range(RINGS):
    nxt = set()
    for vi in front:
        for nb in adj.get(vi, []):
            if nb not in sel:
                nxt.add(nb)
    sel |= nxt
    front = nxt

touched, dsum = 0, 0.0
for vi in sorted(sel):
    v = ob.data.vertices[vi]
    tw = {}
    for g in v.groups:
        if g.group in FS or g.group in SS:
            tw[g.group] = g.weight
    W = sum(tw.values())
    if W <= 1e-6:
        continue
    t = float(np.clip((z[vi] - Z0) / max(Z1 - Z0, 1e-6), 0.0, 1.0))   # 1=靠踝(给 shin)，0=靠脚背(给 foot)
    # 原值
    old = {k: w for k, w in tw.items()}
    # 目标：foot 系共 W*(1-t)，shin 系共 W*t，按各系原比例分
    fo = sum(w for k, w in old.items() if k in FS) or 1.0
    sh = sum(w for k, w in old.items() if k in SS) or 1.0
    # 目标权重必须**显式写入**：band 里有只挂单边的顶点（零权重补绑留下的），
    # 只改已有 g.weight 会让总权重掉成 0.43，网格半跟不跟——静默坏。
    tgt = {}
    for k, w in old.items():
        if k in FS:
            tgt[k] = tgt.get(k, 0.0) + w / fo * W * (1 - t)
        elif k in SS:
            tgt[k] = tgt.get(k, 0.0) + w / sh * W * t
    if not any(k in SS for k in tgt):
        tgt[gi[SHIN[0]]] = W * t * 0.999
        tgt[gi[FOOT[0]]] = tgt.get(gi[FOOT[0]], 0.0) + W * (1 - t)
    if not any(k in FS for k in tgt):
        tgt[gi[FOOT[0]]] = W * (1 - t) * 0.999
        tgt[gi[SHIN[0]]] = tgt.get(gi[SHIN[0]], 0.0) + W * t
    tot = sum(tgt.values())
    for k in list(tgt):
        tgt[k] = tgt[k] / tot * W
    for k in FS | SS:
        if k in gi:
            vg = ob.vertex_groups[k]
            vg.remove([vi])
    for k, w in tgt.items():
        if w > 1e-4:
            ob.vertex_groups[k].add([vi], w, "REPLACE")
    # 兜底归一：band 里混着别的骨（极少）时，确保该点总权重仍是 1，别出现 1.3 这种
    tot_now = sum(g.weight for g in v.groups)
    if abs(tot_now - 1.0) > 1e-3 and tot_now > 1e-6:
        snap = [(g.group, g.weight) for g in v.groups]
        for kk, ww in snap:
            ob.vertex_groups[kk].add([vi], ww / tot_now, "REPLACE")
    touched += 1
    dsum += float(abs(t - (old.get(list(FS)[0], 0.0) / max(W, 1e-6))))

res = dict(input=SRC.split("/")[-1], side=SIDE, z0=Z0, z1=Z1, rings=RINGS,
           seed_n=len(seed), band_n=len(alone), touched=touched, H_note="weight-only")
print("ANKLEBLEND " + json.dumps(res, ensure_ascii=False))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("ANKLEBLEND saved", OUT)
