"""weight_crotch_fan.py — 裆区对称扇形权重（"虚拟裆骨"的 LBS 等价写法）。

思路：不做"左腿拉左、右腿拉右"的硬分区，而是把权重写成**位置的连续函数**：
    a(z)  = 沿髋轴从 1（腿）过渡到 0（hips）
    s(y)  = 0.5*(1 + tanh(y / w))   横向对称过渡，中线 = 0.5/0.5
    hips = 1-a, thighL = a*s, thighR = a*(1-s)
这样跨中线的边两端权重几乎相同 → 天然不撕。等价于一根"取两腿平均位置"的裆骨。
"""
import bpy, sys, json
import os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import ensure_group, group_index_map  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

argv = _argv()
src, dst = argv[0], argv[1]
opts = {}
for i in range(2, len(argv) - 1, 2):
    opts[argv[i].lstrip("-")] = argv[i + 1]
W      = float(opts.get("w", 0.075))
YW     = float(opts.get("yw", 0.020))
ZLO    = float(opts.get("zlo", 0.0) or 0.0)
EXCL   = set(int(x) for x in opts.get("exclude-parts", "").split(",") if x.strip())
tag    = opts.get("tag", "")


def ss(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


bpy.ops.wm.open_mainfile(filepath=src)
mesh = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
arm  = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
me = mesh.data
nv = len(me.vertices)
co = np.array([v.co[:] for v in me.vertices])

hip = arm.data.bones["DEF-hips"]
thl = arm.data.bones["DEF-thigh.L"]
thr = arm.data.bones["DEF-thigh.R"]
zj = thl.head_local[2]                     # 髋关节高度 = 大腿骨 head（不是 hips head 0.44）
part = mesh.data.attributes.get("part")

Wm = np.zeros((nv, 3))
idx = group_index_map(mesh)
for i, v in enumerate(me.vertices):
    for g in v.groups:
        nm = mesh.vertex_groups[g.group].name
        if nm == "DEF-hips":
            Wm[i, 0] = g.weight
        elif nm == "DEF-thigh.L":
            Wm[i, 1] = g.weight
        elif nm == "DEF-thigh.R":
            Wm[i, 2] = g.weight

a = 1.0 - np.vectorize(ss)((co[:, 2] - (zj - W)) / (2 * W))
a = np.clip(a, 0.0, 1.0)
CORE = float(opts.get("core", 0.0))     # >0 时裆中线保留 hips（腿权重按 |y| 淡入），压塌陷
if CORE > 0:
    a = a * np.tanh(np.abs(co[:, 1]) / CORE)
s = 0.5 * (1.0 + np.tanh(co[:, 1] / YW))

# 只动"本来就在髋/腿之间"的点：hips+两腿 权重占比 >= 0.5，且不在排除件
leg_mass = Wm.sum(1)
touch = leg_mass >= 0.5
if EXCL and part is not None:
    pv = np.array([d.value for d in part.data], dtype=np.int64)
    touch &= ~np.isin(pv, list(EXCL))
lo = zj - W if ZLO <= 0 else ZLO
touch &= (co[:, 2] >= lo) & (co[:, 2] <= zj + W)

ids = np.where(touch)[0]
idlist = [int(i) for i in ids]
new = np.zeros((len(ids), 3))
new[:, 0] = 1.0 - a[ids]
new[:, 1] = a[ids] * s[ids]
new[:, 2] = a[ids] * (1.0 - s[ids])
# 下方出口处把"扇形权重"渐回原权重，否则带底边会成为新的硬切
zg = co[ids, 2]
m = np.ones(len(ids))
below = zg < (zj - 0.3 * W)
m[below] = np.vectorize(ss)((zg[below] - (zj - W)) / (0.7 * W))
old = Wm[ids]
new = m[:, None] * new + (1 - m[:, None]) * old
rs = new.sum(1, keepdims=True)
new = new / np.maximum(rs, 1e-9)

# 抹掉旧的三组，写新的
for nm in ("DEF-hips", "DEF-thigh.L", "DEF-thigh.R"):
    vg = mesh.vertex_groups.get(nm)
    if vg:
        vg.remove(idlist)
for k, nm in enumerate(("DEF-hips", "DEF-thigh.L", "DEF-thigh.R")):
    vg = ensure_group(mesh, nm)
    for j, i in enumerate(ids):
        w = float(new[j, k])
        if w > 1e-4:
            vg.add([int(i)], w, 'REPLACE')

bpy.context.view_layer.update()
print("CROTCHFAN", json.dumps({"verts": int(len(ids)), "zj": round(float(zj), 4),
      "w": W, "yw": YW, "tag": tag}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
