"""链内纵向权重图案重设计（低维乘性因子，不跨链、不新增骨骼）。

用法:
  blender -b <src.blend> --factory-startup -P skirt/skirt_wpattern.py -- <out.blend> [F]

F 形如 "1,1.2,1"，按 SKIRT-k-<j> 的 j 给该层骨骼一个乘性因子，随后逐顶点
在“该顶点原有非零骨骼”范围内归一化。

硬约束（构造性保证）：
  - 只在原有非零权重上做乘性调整 -> 不引入新骨骼、不跨链
  - 逐顶点归一化 -> 权重和恒为 1
  - 未主导链顶点（无 SKIRT-* 支配的）保持原权重重归一化后不变

环境: ZHI(默认 0.52) 只作用于 z<ZHI 的裙件顶点，其余顶点原样。
"""
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = ARGS[0]
F = [float(x) for x in (ARGS[1].split(",") if len(ARGS) > 1 else ["1", "1.2", "1"])]
ZHI = float(os.environ.get("ZHI", "0.52"))
SKIRT_OBJS = ("tripo_part_7", "tripo_part_4")

print("WPATTERN params", F, "ZHI", ZHI)


def level_of(name):
    if name.startswith("SKIRT-"):
        parts = name.split("-")
        if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
            return int(parts[2])
    return None


changed = 0
for ob in bpy.data.objects:
    if ob.type != "MESH" or ob.name not in SKIRT_OBJS:
        continue
    mw = ob.matrix_world
    for v in ob.data.vertices:
        if (mw @ v.co).z >= ZHI:
            continue
        idx = [(g.group, g.weight) for g in v.groups if g.weight > 1e-6]
        if not idx:
            continue
        has_skirt = any(level_of(ob.vertex_groups[g].name) is not None for g, _ in idx)
        if not has_skirt:
            continue
        raw = []
        for g, w in idx:
            lv = level_of(ob.vertex_groups[g].name)
            f = F[lv] if (lv is not None and lv < len(F)) else 1.0
            raw.append((g, w * f))
        s = sum(w for _, w in raw)
        if s <= 0:
            continue
        for g, w in raw:
            ob.vertex_groups[g].add([v.index], w / s, "REPLACE")
        changed += 1

# 清掉可能残留的零权重组内条目
for ob in bpy.data.objects:
    if ob.type == "MESH" and ob.name in SKIRT_OBJS:
        pass

print("WPATTERN_DONE verts", changed)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("WPATTERN_SAVED", OUT)
