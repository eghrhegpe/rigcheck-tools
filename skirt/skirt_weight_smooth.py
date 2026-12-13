"""skirt_weight_smooth.py — 对裙摆区域做权重拉普拉斯平滑（改变应变场的唯一便宜杠杆）

    blender -b <in.blend> --factory-startup -P skirt/skirt_weight_smooth.py -- <out.blend> [ALPHA=0.5] [ITERS=2] [ZHI=0.52]

网格密度不改变 LBS 应变场（已由 dens_h2 实验证明：边长减半，最大拉伸 3.24→3.32）。
真正决定应变的是「相邻顶点的权重差」。这里把区域内每个顶点的全骨权重向量
向它的一环邻居均值混合，然后归一化写回顶点组。

不动骨骼、不动动画、不动几何 —— 只改权重，所以 T-pose 逐像素不变。
"""
import os
import sys

import addon_utils
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
ALPHA = float(argv[1]) if len(argv) > 1 else 0.5
ITERS = int(argv[2]) if len(argv) > 2 else 2
ZHI = float(argv[3]) if len(argv) > 3 else 0.52

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
TARGETS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]

for ob in TARGETS:
    me = ob.data
    mw = ob.matrix_world
    nv = len(me.vertices)
    groups = [g.name for g in ob.vertex_groups]
    gidx = {g.index: i for i, g in enumerate(ob.vertex_groups)}

    W = np.zeros((nv, len(groups)))
    for v in me.vertices:
        for g in v.groups:
            if g.group in gidx:
                W[v.index, gidx[g.group]] = g.weight

    zs = np.array([(mw @ v.co).z for v in me.vertices])
    region = zs < ZHI

    ev = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
    # 每条顶点的主导链号（SKIRT-k-*，k 相同即同链）；不跨链平滑
    chain_of = np.full(nv, -1)
    cidx = [i for i, nm in enumerate(groups)
            if nm.startswith("SKIRT-") and nm.split("-")[1].isdigit()]
    if cidx:
        sub = W[:, cidx]
        order = sub.argmax(1)
        for vi in range(nv):
            if sub[vi].max() > 1e-6:
                chain_of[vi] = int(groups[cidx[int(order[vi])]].split("-")[1])
    deg = np.zeros(nv)
    np.add.at(deg, ev[:, 0], 1)
    np.add.at(deg, ev[:, 1], 1)
    deg = np.maximum(deg, 1)

    before = W[region].copy()
    for it in range(ITERS):
        acc = np.zeros_like(W)
        cnt = np.zeros(nv)
        same_ab = chain_of[ev[:, 0]] == chain_of[ev[:, 1]]
        ea, eb = ev[same_ab, 0], ev[same_ab, 1]
        np.add.at(acc, ea, W[eb])
        np.add.at(acc, eb, W[ea])
        np.add.at(cnt, ea, 1)
        np.add.at(cnt, eb, 1)
        cnt = np.maximum(cnt, 1)
        avg = acc / cnt[:, None]
        Wn = W.copy()
        Wn[region] = (1 - ALPHA) * W[region] + ALPHA * avg[region]
        s = Wn[region].sum(1, keepdims=True)
        s[s < 1e-9] = 1.0
        Wn[region] /= s
        W = Wn

    delta = np.abs(W[region] - before).sum(1)
    print("  %-14s region V=%d  |Δw| p50=%.3f p90=%.3f max=%.3f"
          % (ob.name, int(region.sum()), np.median(delta), np.percentile(delta, 90), delta.max()), flush=True)

    for i, name in enumerate(groups):
        vg = ob.vertex_groups[name]
        for vi in np.nonzero(region)[0]:
            w = float(W[vi, i])
            if w > 1e-5:
                vg.add([int(vi)], w, "REPLACE")
            else:
                try:
                    vg.remove([int(vi)])
                except RuntimeError:
                    pass

bpy.ops.wm.save_as_mainfile(filepath=out)
print("WSMOOTH_SAVED", out, flush=True)
