"""wcompress：按高度把「远端骨」的权重斜坡压回去（收窄毛发式的大半径过渡带）。

动机：自动权重常把 DEF-foot 的权重一路拖到踝上 140–200mm（本件踝高只有 57mm），
抬脚时整段小腿被脚骨拽着走，峰值不在踝而在小腿中段。neighbor_scan 的 z 剖面能量出
这个渗透深度；本支负责把超出的那段斜坡按 smoothstep 收回，再重归一。

用法：blender -b --factory-startup -P wcompress.py -- <blend> <out.blend>
       --side L|R --bone DEF-foot.L --z0 76 --z1 160 [--power 1]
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
BONE = opt("--bone", f"DEF-foot.{SIDE}")
Z0 = opt("--z0", 76.0)
Z1 = opt("--z1", 160.0)
POWER = opt("--power", 1.0)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

changed = 0
for m in ms:
    g = m.vertex_groups.get(BONE)
    if g is None:
        continue
    me = m.data
    mz = m.matrix_world
    zs = np.array([(mz @ v.co).z for v in me.vertices]) * 1000.0
    xs = np.array([(mz @ v.co).x for v in me.vertices])
    gi_foot = g.index
    fv = [v for v in me.vertices if any(gr.group == gi_foot and gr.weight > 0.5 for gr in v.groups)]
    if not fv:
        continue
    xsign = np.sign(sum(np.sign(xs[v.index]) for v in fv))
    side_ok = (xs * xsign) > 0
    for v in me.vertices:
        if v.index >= len(zs) or not side_ok[v.index] or zs[v.index] <= Z0:
            continue
        wt = next((gr.weight for gr in v.groups if gr.group == gi_foot), 0.0)
        if wt <= 1e-6:
            continue
        t = min(1.0, (zs[v.index] - Z0) / max(1e-6, Z1 - Z0))
        keep = (1.0 - t) ** POWER          # 线性到 z1 归零；power>1 更早收
        new = wt * keep
        rest = [(gr.group, gr.weight) for gr in v.groups if gr.group != gi_foot]
        tot = sum(w for _, w in rest)
        g.remove([v.index])
        if new > 1e-6:
            g.add([v.index], new, 'REPLACE')
        base = 1.0 - new
        if tot > 1e-9:
            for gi, w in rest:
                m.vertex_groups[gi].add([v.index], w * base / tot, 'REPLACE')
        changed += 1
    print(f"WCOMPRESS {m.name} bone={BONE} z0={Z0} z1={Z1} power={POWER} verts={changed}")
bpy.ops.wm.save_as_mainfile(filepath=OUT)
