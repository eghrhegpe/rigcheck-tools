"""weight_mirror_band.py — 把髋部带的权重按 X=0 镜像（近邻匹配）+ 归一，验左右对称性有没有回到一条线。"""
import sys
import bpy, numpy as np
from mathutils import kdtree
import os
if os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.geom import build_kdtree  # noqa: E402

argv = _argv()


def kv(k, d=""):
    return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d


part = kv("part", ".016")
lo, hi = float(kv("lo", "0.40")), float(kv("hi", "0.62"))
out = kv("out", "")
mirror_alpha = float(kv("alpha", "1.0"))   # 1.0 = 完全用镜像侧的值

o = next(x for x in bpy.context.scene.objects if x.type == "MESH" and x.name.endswith(part))
me = o.data
nv = len(me.vertices)
ng = len(o.vertex_groups)
co = np.array([v.co[:] for v in me.vertices])
W = np.zeros((nv, ng))
for v in me.vertices:
    for g in v.groups:
        W[v.index, g.group] = g.weight

kd = build_kdtree(co)

# 镜像时必须把 .L/.R 换名，否则等于把对侧腿的权重贴到这条腿上
names = [g.name for g in o.vertex_groups]
swap_idx = np.arange(ng)
for i, n in enumerate(names):
    if n.endswith(".L"):
        t = n[:-2] + ".R"
    elif n.endswith(".R"):
        t = n[:-2] + ".L"
    else:
        continue
    if t in names:
        swap_idx[i] = names.index(t)

band = (co[:, 2] > lo) & (co[:, 2] < hi) & (np.abs(co[:, 0]) > 0.008)
idx = np.nonzero(band)[0]
newW = W.copy()
for i in idx:
    m = co[i].copy(); m[0] = -m[0]
    _, j, _ = kd.find(m)
    if j is None or j == i:
        continue
    src = W[j].copy()
    newW[i] = (1 - mirror_alpha) * W[i] + mirror_alpha * src[swap_idx]
rs = newW.sum(1); rs[rs < 1e-9] = 1
newW /= rs[:, None]

for gi, vg in enumerate(o.vertex_groups):
    col = newW[:, gi]
    vg.remove(list(range(nv)))
    q = np.round(col, 3)
    for wv in np.unique(q):
        sub = np.nonzero(q == wv)[0].tolist()
        if wv > 0.01:
            vg.add(sub, float(wv), 'REPLACE')
print("MIRROR %s band_verts=%d alpha=%.2f" % (o.name, len(idx), mirror_alpha))
if out:
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("SAVED", out)
