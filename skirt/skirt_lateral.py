"""skirt_lateral.py — 用蒙皮权重伪造 PMX 的「横向关节」：相邻裙链在扇区边界互相拉扯

    blender -b <in.blend> --factory-startup -P skirt_lateral.py -- <out.blend> SIGMA_DEG [A]

做法：对每个裙顶点，按它绕 Z 轴的方位角 θ 与各链骨头的方位角 θ_k 做高斯分配，
把它在「同一环层 j」上的权重摊到邻近几条链上。等价于把 8 片独立的布连成一圈柔性环。
ROOT 层不动（腰口仍锁骨盆）。
"""
import math
import os
import re
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = argv[0]
sigma = math.radians(float(argv[1]))
a = float(argv[2]) if len(argv) > 2 else 1.0

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
# 每条链第 0 节骨头的方位角
chain_theta = {}
for b in arm.data.bones:
    m = re.match(r"SKIRT-(\d+)-0$", b.name)
    if m:
        h = arm.matrix_world @ b.head_local
        chain_theta[int(m.group(1))] = math.atan2(h.y, h.x)
print("LATERAL sigma=%.0fdeg a=%.2f chains=%d" % (math.degrees(sigma), a, len(chain_theta)))

for nm in ("tripo_part_7", "tripo_part_4"):
    ob = bpy.data.objects.get(nm)
    if not ob:
        continue
    gi = {g.index: g.name for g in ob.vertex_groups}
    pat = re.compile(r"^SKIRT-(\d+)-(\d+)$")
    mw = ob.matrix_world
    touched = 0
    for v in ob.data.vertices:
        w = {}
        root = 0.0
        for g in v.groups:
            n = gi[g.group]
            if n == "SKIRT-ROOT":
                root = g.weight
                continue
            m = pat.match(n)
            if m and g.weight > 1e-4:
                w[(int(m.group(1)), int(m.group(2)))] = g.weight
        if not w:
            continue
        p = mw @ v.co
        th = math.atan2(p.y, p.x)
        new = {}
        for (ci, j), wt in w.items():
            acc, tot = {}, 0.0
            for ck, tk in chain_theta.items():
                d = abs((th - tk + math.pi) % (2 * math.pi) - math.pi)
                gw = math.exp(-(d / sigma) ** 2)
                if gw > 1e-3:
                    acc[ck] = gw
                    tot += gw
            if tot <= 0:
                acc, tot = {ci: 1.0}, 1.0
            for ck, gw in acc.items():
                key = (ck, j)
                new[key] = new.get(key, 0.0) + a * wt * gw / tot
        # 混合回原权重
        merged = {}
        for k, wt in w.items():
            merged[k] = (1 - a) * wt
        for k, wt in new.items():
            merged[k] = merged.get(k, 0.0) + wt
        for (ci, j), wt in merged.items():
            gname = "SKIRT-%d-%d" % (ci, j)
            g = ob.vertex_groups.get(gname) or ob.vertex_groups.new(name=gname)
            if wt > 1e-4:
                g.add([v.index], wt, "REPLACE")
            else:
                g.remove([v.index])
        if root:
            ob.vertex_groups["SKIRT-ROOT"].add([v.index], root, "REPLACE")
        touched += 1
    print("LATERAL %s touched=%d" % (nm, touched))
bpy.ops.wm.save_as_mainfile(filepath=out)
