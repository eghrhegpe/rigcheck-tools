"""ankle_rim_smooth：把靴口那一圈「短边但权重硬切」的边权重拉平。

为什么：`wshort_avg` 选择顶点用的是「X 符号分左右」，这件资产是面朝 +X、左右沿 Y，
所以那个选择器在这件资产上什么都选不到（跑完权重一个数没变、WSHORT 里 short_edges=0 也没人看）。
这里改成按 Y 分左右 + 按 z 带选脚踝区域，只对 foot/shin 两根骨做 Jacobi 平均，再按顶点恢复总量。

用法：blender -b --factory-startup -P ankle_rim_smooth.py -- <in.blend> <out.blend>
      [--z0 0.015] [--z1 0.14] [--th 6.0] [--passes 6] [--side L|R|LR]
"""
import json
import os
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


def opt(name, default):
    if name not in argv:
        return default
    return type(default)(argv[argv.index(name) + 1])


Z0 = opt("--z0", 0.015)
Z1 = opt("--z1", 0.140)
TH = opt("--th", 6.0)          # mm
PASSES = opt("--passes", 6)
DAMP = opt("--damp", 0.5)
SIDES = opt("--side", "LR")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
mesh = max(ms, key=lambda m: len(m.data.vertices))
me = mesh.data
mz = mesh.matrix_world
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64)
z = co[:, 2]
y = co[:, 1]
eidx = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
l0 = np.linalg.norm(co[eidx[:, 0]] - co[eidx[:, 1]], axis=1) * 1000.0

gi = {g.name: g.index for g in mesh.vertex_groups}
sub = [g for g in mesh.vertex_groups if g.name.startswith("DEF-")]
BONES = [f"DEF-foot.{s}" for s in "LR"] + [f"DEF-shin.{s}" for s in "LR"]
BONES = [b for b in BONES if b in gi]
gidx = np.array([gi[b] for b in BONES])

# 权重矩阵 (N, len(BONES))
W = np.zeros((len(me.vertices), len(BONES)))
pos = {g: j for j, g in enumerate(gidx)}
for v in me.vertices:
    for g in v.groups:
        j = pos.get(g.group)
        if j is not None:
            W[v.index, j] = g.weight
S0 = W.sum(axis=1)
Wn = W / np.where(S0 > 1e-9, S0, 1.0)[:, None]

report = {"src": os.path.basename(SRC), "z": [Z0, Z1], "th_mm": TH, "passes": PASSES, "sides": {}}
# 左右按「离哪只脚的骨头更近」判，不靠 Y 符号（这件资产左右沿 Y，但正负号反着，
# 按符号选会一半顶点没进选择集，跑完看着"平滑过了"其实一个数没变）。
fw = {}
for s in "LR":
    b = arm.data.bones[f"DEF-foot.{s}"]
    h, t = np.array(b.head_local[:]), np.array(b.tail_local[:])
    fw[s] = (h, t)


def _dist_seg(P, h, t):
    d = t - h
    d = d / (np.linalg.norm(d) + 1e-12)
    v = P - h
    proj = np.clip(v @ d, 0.0, np.linalg.norm(t - h))
    return np.linalg.norm(v - proj[:, None] * d, axis=1)


dl = _dist_seg(co, *fw["L"])
dr = _dist_seg(co, *fw["R"])
side_of = np.where(dl <= dr, "L", "R")
for s in [c for c in SIDES if c in "LR"]:
    sel = (z >= Z0) & (z <= Z1) & (side_of == s)
    short = (l0 < TH) & sel[eidx[:, 0]] & sel[eidx[:, 1]]
    E = eidx[short]
    # 只看确实带这两根骨的边
    live = (Wn[E[:, 0]].max(axis=1) > 0) & (Wn[E[:, 1]].max(axis=1) > 0) if len(E) else np.zeros(0, bool)
    E, l0s = E[live], l0[short][live]
    if not len(E):
        report["sides"][s] = {"short_edges": 0}
        continue
    d0 = float(np.abs(Wn[E[:, 0]] - Wn[E[:, 1]]).max())
    W1 = Wn.copy()
    for _ in range(int(PASSES)):
        d = W1[E[:, 0]] - W1[E[:, 1]]
        adj = -d / 2.0 * DAMP
        np.add.at(W1, E[:, 0], adj)
        np.add.at(W1, E[:, 1], -adj)
        np.clip(W1, 0.0, None, out=W1)
        tot = W1.sum(axis=1)
        ok = sel & (tot > 1e-9)
        W1[ok] *= (S0[ok] / tot[ok])[:, None]
    # 硬切要"直接抹平"而不是扩散：靴口那道 cut 的两侧是两个权重平台，
    # Jacobi 扩散每遍只挪半格，8 遍下来 cut 还在（实测 dw 0.30→0.23，等于没修）。
    for _ in range(15):
        cur = np.abs(W1[E[:, 0]] - W1[E[:, 1]]).max(axis=1)
        hot = cur > 0.10
        if not hot.any():
            break
        H = E[hot]
        m = 0.5 * (W1[H[:, 0]] + W1[H[:, 1]])
        W1[H[:, 0]] = m
        W1[H[:, 1]] = m
        tot = W1.sum(axis=1)
        ok = sel & (tot > 1e-9)
        W1[ok] *= (S0[ok] / tot[ok])[:, None]
    d1 = float(np.abs(W1[E[:, 0]] - W1[E[:, 1]]).max())
    Wn = W1
    report["sides"][s] = {"short_edges": int(len(E)), "l0_mm": [round(float(l0s.min()), 2), round(float(l0s.max()), 2)],
                          "dw_before": round(d0, 3), "dw_after": round(d1, 3)}

# 写回
idx_all = [v.index for v in me.vertices]
for b in BONES:
    mesh.vertex_groups[b].remove(idx_all)
for j, b in enumerate(BONES):
    g = mesh.vertex_groups[b]
    for i in range(len(me.vertices)):
        w = float(Wn[i, j] * S0[i])          # 乘回"这四根骨原来的总量"，不改变其他骨的份额
        if w > 1e-6:
            g.add([i], w, 'REPLACE')

# 回读校验：总权重仍为 1
chk = np.zeros(len(me.vertices))
for v in me.vertices:
    tot = sum(g.weight for g in v.groups if g.group in set(gidx.tolist()))
    chk[v.index] = tot
print("RIM " + json.dumps(report))
print("RIM total_after p1=%.3f min=%.3f" % (float(np.percentile(chk, 1)), float(chk.min())))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
