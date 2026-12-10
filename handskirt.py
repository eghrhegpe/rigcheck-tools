# -*- coding: utf-8 -*-
"""handskirt.py — 量「手掌/手指骨权重落在裙摆·胯区」的顶点数

    blender -b <blend> -P _rigcheck/handskirt.py -- [--zlo 380] [--zhi 520]

输出 HANDSKIRT {n, pct, zlo, zhi}。判据不是「几何是否重叠」，而是「谁带动它」：
裙摆应当跟腿/髋，被手骨带住时抬腿就会拽出 30mm 级硬接（茉子制服右侧实测 31.11mm）。
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv  # noqa: E402

raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
# 单个 .blend 位置参数：asset_perf 的 sh() 用 `-- <blend>` 传，需自己打开
_path = next((a for a in raw if a.lower().endswith(".blend")), "")
if _path:
    bpy.ops.wm.open_mainfile(filepath=_path)
o = parse_kv_argv()
ZLO = float(o.get("zlo", 380))
ZHI = float(o.get("zhi", 520))
HAND = ("palm", "f_index", "f_middle", "f_ring", "f_pinky", "f_thumb", "thumb", "hand")

mesh = max([x for x in bpy.data.objects if x.type == "MESH"
            and any(m.type == "ARMATURE" for m in x.modifiers)], key=lambda x: len(x.data.vertices))
names = [g.name for g in mesh.vertex_groups]
co = np.array([(mesh.matrix_world @ v.co)[:] for v in mesh.data.vertices])
z = co[:, 2] * 1000

n = 0
for v in mesh.data.vertices:
    if not (ZLO <= z[v.index] <= ZHI):
        continue
    if not v.groups:
        continue
    top = max(v.groups, key=lambda g: g.weight)
    if top.weight < 0.5:
        continue
    if any(k in names[top.group] for k in HAND):
        n += 1

print("HANDSKIRT " + json.dumps({"file": os.path.basename(bpy.data.filepath), "n": n,
                                 "pct": round(n / max(len(co), 1) * 100, 2),
                                 "zlo": ZLO, "zhi": ZHI}, ensure_ascii=False))
