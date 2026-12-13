"""skirt_schematic.py — 裙骨示意图（三视图：正视 / 侧视 / 俯视）

为什么要有它（2026-12-11）：裙骨是一圈"竖着挂下来的链"，单看 3D 截图会被裙面挡住，
看不清环向分布和半径变化。示意图要把三件事一次说清：
  ① 环向几条链（角度间隔）② 每条几节（竖向节点高度）③ 各节点的半径（外扩形状）。
同时叠上裙件顶点在三个平面上的投影，判断骨有没有落在裙面里、有没有穿出。

用法:
  blender -b --factory-startup <blend> -P skirt_schematic.py -- <part> <out.json>
  python3 skirt_schematic.py --draw <out.json> <out.png>
"""

from rigcheck_util import write_json, read_json
# -*- coding: utf-8 -*-

import json
import sys

if "--draw" in sys.argv:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    src = sys.argv[sys.argv.index("--draw") + 1]
    dst = sys.argv[sys.argv.index("--draw") + 2]
    d = read_json(src)
    bones = d["bones"]           # [{"name","head","tail","chain"}]
    verts = np.array(d["verts"])  # skirt 顶点（世界坐标，米）
    part = d.get("part", "skirt")

    fig = plt.figure(figsize=(13.5, 5.2))
    ax1 = fig.add_subplot(1, 3, 1)   # 正视 x-z
    ax2 = fig.add_subplot(1, 3, 2)   # 侧视 y-z
    ax3 = fig.add_subplot(1, 3, 3)   # 俯视 x-y

    nch = max(b["chain"] for b in bones if b["chain"] >= 0) + 1
    cmap = plt.get_cmap("tab10")

    for ax, (ix, iy), (lx, ly) in (
            (ax1, (0, 2), ("x (m)", "z (m)")),
            (ax2, (1, 2), ("y (m)", "z (m)")),
            (ax3, (0, 1), ("x (m)", "y (m)"))):
        ax.scatter(verts[:, ix], verts[:, iy], s=1.2, c="#cfd6df", zorder=1, label="裙顶点投影")
        for b in bones:
            h, t = b["head"], b["tail"]
            c = "black" if b["chain"] < 0 else cmap(b["chain"] % 10)
            lw = 2.4 if b["chain"] < 0 else 1.2
            ax.plot([h[ix], t[ix]], [h[iy], t[iy]], "-", color=c, lw=lw, zorder=3)
            ax.scatter([h[ix]], [h[iy]], s=10, color=c, zorder=4)
        ax.set_xlabel(lx)
        ax.set_ylabel(ly)
        ax.set_aspect("equal", adjustable="datalim")
        ax.grid(alpha=.25)

    ax1.set_title("正视（环向 8 链）")
    ax2.set_title("侧视（3 节 + 根骨）")
    ax3.set_title("俯视（半径 p90）")
    ax1.legend(fontsize=7, loc="lower left")
    fig.suptitle("%s 裙骨示意：SKIRT-ROOT + %d 链 × %d 节   z=[%.3f, %.3f]"
                 % (part, nch, max(b.get("seg", 0) for b in bones) + 1,
                    verts[:, 2].min(), verts[:, 2].max()), fontsize=11)
    fig.tight_layout()
    fig.savefig(dst, dpi=150)
    print("SKIRT_SCHEMA %s" % dst)
    sys.exit(0)

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy  # noqa: E402
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
part = argv[0] if argv else "tripo_part_7"
out = argv[1] if len(argv) > 1 else "/tmp/skirt_bones.json"

ob = bpy.data.objects[part]
arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
bones = []
for b in arm.data.bones:
    n = b.name
    if n == "SKIRT-ROOT":
        bones.append({"name": n, "chain": -1, "seg": -1,
                      "head": list(b.head_local), "tail": list(b.tail_local)})
    elif n.startswith("SKIRT-"):
        _, ci, si = n.split("-")
        bones.append({"name": n, "chain": int(ci), "seg": int(si),
                      "head": list(b.head_local), "tail": list(b.tail_local)})
verts = [list(ob.matrix_world @ v.co) for v in ob.data.vertices]
write_json(out, {"part": part, "bones": bones, "verts": verts})
print("SKIRT_SCHEMA_DUMP %s bones=%d verts=%d" % (out, len(bones), len(verts)))
