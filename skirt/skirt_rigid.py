"""skirt_rigid.py — 把裙面做成「刚体薄板」：每片布只认一条链的一节骨，禁止跨骨插值

    blender -b <in.blend> --factory-startup -P skirt_rigid.py -- <out.blend> [MODE]

MODE=dom   每顶点只留权重最大的那条 SKIRT-i-j（最硬，等价 PMX 箱刚体）
MODE=ring  只保留同一环层 j 内的链，跨链可混、跨层禁止（半刚）
为什么要它：MMD 的裙每段是箱刚体，被腿推时整片绕关节转；我们的平滑蒙皮会在腿周围
拉伸变形，反而更容易被戳穿。这个脚本把蒙皮退化成刚体来对照。
"""
import re
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = argv[0]
mode = argv[1] if len(argv) > 1 else "dom"
pat = re.compile(r"^SKIRT-(\d+)-(\d+)$")

for nm in ("tripo_part_7", "tripo_part_4"):
    ob = bpy.data.objects.get(nm)
    if not ob:
        continue
    gi = {g.index: g.name for g in ob.vertex_groups}
    moved = 0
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
        tot = sum(w.values())
        if mode == "dom":
            (ci, j) = max(w.items(), key=lambda kv: kv[1])[0]
            keep = {(ci, j): tot}
        else:                                   # ring：固定层 j，链内可混
            j = max(w.items(), key=lambda kv: kv[1])[0][1]
            same = {k: wt for k, wt in w.items() if k[1] == j}
            s = sum(same.values()) or 1.0
            keep = {k: tot * wt / s for k, wt in same.items()}
        for k, wt in w.items():
            gname = "SKIRT-%d-%d" % k
            if k in keep:
                ob.vertex_groups[gname].add([v.index], keep[k], "REPLACE")
            else:
                ob.vertex_groups[gname].remove([v.index])
        if root:
            ob.vertex_groups["SKIRT-ROOT"].add([v.index], root, "REPLACE")
        moved += 1
    print("RIGID %s mode=%s touched=%d" % (nm, mode, moved))
bpy.ops.wm.save_as_mainfile(filepath=out)
