"""weight_torso_field.py — 把躯干（hips→spine→chest）权重改成「位置的连续函数」，覆盖所有壳。

为什么：`SPINE_FLEX_45` 的最差边落在 z 0.63–0.67，同一高度层里 chest=1.0 与 spine=0.98 的顶点
交错共存（std 0.48）。原因是权重按壳赋——衣身上半壳绑 chest、下半壳走 spine ramp，两壳在腰后
穿插，壳界必然产生阶跃。按壳补（短边平均）只能抹 1mm 微边，抹不动 6–9mm 的壳界边（th 一放大就 59×/1436）。

做法：只对「带少量躯干权重」的顶点（hips/spine/chest 三者之一为该顶点最大权重），
用 z 的 smoothstep 双 ramp 重写三骨分配，并保留该顶点原有的躯干权重总量 t，
非躯干骨（肩/臂/腿）一律不动。这样壳界两侧按同一函数取值，阶跃消失。

两段 ramp 的中心取「实测 0.5 穿越高度」而非骨关节高度（衣面距轴远，距离场把 0.5 推高）：
  hips→spine 0.5 穿越 z≈0.624；spine→chest 0.5 穿越 z≈0.657（chest 是零长骨，head=tail=0.6397）。

用法：blender -b --factory-startup -P tools/weight/weight_torso_field.py -- <in.blend> <out.blend>
      [--z-hs 0.624 --hw-hs 0.022 --z-sc 0.657 --hw-sc 0.020] [--min-torso 0.50] [--dry]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402

import bpy
import numpy as np
from core.eval import rest_world_array  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from core.geom import smoothstep_array as smoothstep  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = _argv()
SRC, OUT = argv[0], argv[1] if len(argv) > 1 else argv[0]


def opt(name, default):
    if name not in argv:
        return default
    i = argv.index(name) + 1
    return type(default)(argv[i])


Z_HS = opt("--z-hs", 0.624)
HW_HS = opt("--hw-hs", 0.022)
Z_SC = opt("--z-sc", 0.657)
HW_SC = opt("--hw-sc", 0.020)
MIN_TORSO = opt("--min-torso", 0.02)
DRY = "--dry" in argv
BONES = ("DEF-hips", "DEF-spine", "DEF-chest")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = pick_largest_armature()
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.vertex_groups
          and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
obj = max(meshes, key=lambda o: len(o.data.vertices))
me = obj.data
N = len(me.vertices)
co = rest_world_array(obj)

gi = {}
for b in BONES:
    g = obj.vertex_groups.get(b)
    if g is None:
        raise SystemExit("FATAL: missing vertex group %s" % b)
    gi[b] = g.index
G = np.zeros((N, 3))
for v in me.vertices:
    for g in v.groups:
        for k, (b, idx) in enumerate(gi.items()):
            if g.group == idx:
                G[v.index, k] = g.weight

torso = G.sum(axis=1)
maxw = np.zeros(N)
for v in me.vertices:
    for g in v.groups:
        if g.weight > maxw[v.index]:
            maxw[v.index] = g.weight
dom_torso = np.isin(np.argmax(G, axis=1), [0, 1, 2]) & (torso > 1e-6)


z = co[:, 2]
def ramp(z, a, b):
    return smoothstep((z - a) / max(1e-6, (b - a)))

R1 = opt("--ramp1", "")
R2 = opt("--ramp2", "")
if R1 and R2:
    a1, b1 = [float(x) for x in R1.split(",")]
    a2, b2 = [float(x) for x in R2.split(",")]
    s1, s2 = ramp(z, a1, b1), ramp(z, a2, b2)
    print("TF ramps hip->spine [%.3f,%.3f] spine->chest [%.3f,%.3f]  max slope %.1f/m" % (
        a1, b1, a2, b2, 1.5 / (b1 - a1)))
else:
    s1 = smoothstep((z - (Z_HS - HW_HS)) / (2.0 * HW_HS))
    s2 = smoothstep((z - (Z_SC - HW_SC)) / (2.0 * HW_SC))
share = np.stack([(1.0 - s1) * (1.0 - s2), s1 * (1.0 - s2), s2], axis=1)

# 只改「躯干总量 ≥ min-torso」；阈值必须极小，否则选择集边界自己造新阶跃（0.5 时短边 p99 从 0.006 变 0.146）的顶点
sel = (torso >= MIN_TORSO) & (np.abs(G - share * torso[:, None]).sum(axis=1) > 1e-6)
print("TF verts=%d selected=%d  (z %.3f-%.3f)" % (N, int(sel.sum()), float(z[sel].min()) if sel.any() else -1, float(z[sel].max()) if sel.any() else -1))
newG = G.copy()
newG[sel] = share[sel] * torso[sel, None]

# 统计改写前后的岛界阶跃：短边的 spine/chest 差
E = mesh_edges(me)
L = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1)
before = G[E[:, 0]] - G[E[:, 1]]
after = newG[E[:, 0]] - newG[E[:, 1]]
delta = np.abs(before - after).sum(axis=1)
print("changed edges=%d  max |Δw| shift=%.3f" % (int((delta > 1e-6).sum()), float(delta.max())))
zc = z[E].mean(axis=1)
for name, mask in [("<3mm", L < 0.003), ("3-6", (L >= 0.003) & (L < 0.006)),
                   ("6-12", (L >= 0.006) & (L < 0.012)), (">12mm", L >= 0.012)]:
    q = mask & (zc > 0.58) & (zc < 0.72)
    if q.sum() < 10:
        continue
    b = np.abs(before[q]).sum(axis=1)
    a = np.abs(after[q]).sum(axis=1)
    print("  waist %-6s n=%5d  |Δw| p99 %.3f -> %.3f  max %.3f -> %.3f" % (
        name, q.sum(), np.percentile(b, 99), np.percentile(a, 99), b.max(), a.max()))

if DRY:
    raise SystemExit(0)

for k, b in enumerate(BONES):
    vg = obj.vertex_groups[b]
    vg.remove([int(i) for i in np.where(sel)[0]])
for k, b in enumerate(BONES):
    vg = obj.vertex_groups[b]
    w = newG[:, k]
    for i in np.where(sel & (w > 1e-5))[0]:
        vg.add([int(i)], float(w[i]), 'REPLACE')
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("TF wrote", OUT)
