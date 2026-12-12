"""删除"零权重发链"：骨建了、网格没跟上（骨在转、顶点不动）。

判据只有一条：骨名匹配 `h\\d+_\\d+` **且**该骨在全部 mesh 上的权重和 == 0。
为什么必须删：VRMC_springBone 里这种链是纯负债——占 joint 序号、占 hitRadius 表，
引擎每帧解算却推动 0 个顶点；humanoid 之外的节点多了也会把 uid 撑乱。

用法：
  blender -b --factory-startup <in.blend> -P chain_prune.py -- <out.blend> [--min-w 0.01]
"""
import sys
import re

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
dst = argv[0] if argv else ""
min_w = 0.01
if "--min-w" in argv:
    min_w = float(argv[argv.index("--min-w") + 1])

PAT = re.compile(r"^h\d+_\d+$")

sums = {}
for ob in bpy.data.objects:
    if ob.type != "MESH" or not ob.vertex_groups:
        continue
    gi = {g.index: g.name for g in ob.vertex_groups}
    for v in ob.data.vertices:
        for g in v.groups:
            n = gi.get(g.group)
            if n and PAT.match(n):
                sums[n] = sums.get(n, 0.0) + g.weight

arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
dead = [b.name for b in arm.data.bones if PAT.match(b.name) and sums.get(b.name, 0.0) <= min_w]

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
for n in dead:
    eb = arm.data.edit_bones.get(n)
    if eb:
        arm.data.edit_bones.remove(eb)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.update()

# 剩余链按根骨分组，供 tags 生成复用
roots = {}
for b in arm.data.bones:
    if PAT.match(b.name):
        roots.setdefault(b.name.split("_")[0], []).append(b.name)
chains = []
for r in sorted(roots, key=lambda s: int(s[1:])):
    segs = sorted(roots[r], key=lambda n: int(n.split("_")[1]))
    chains.append(segs)

print("PRUNE dead=%d kept_bones=%d chains=%d" % (len(dead), len(arm.data.bones), len(chains)))
print("PRUNE dead_list=" + ",".join(sorted(dead)))
print("PRUNE chains=" + ";".join(",".join(c) for c in chains))

if dst:
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("PRUNE SAVED " + dst)
