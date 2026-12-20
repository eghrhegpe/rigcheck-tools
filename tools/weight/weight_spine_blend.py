# -*- coding: utf-8 -*-
"""weight_spine_blend.py — 脊柱相邻两段之间建渐变带（只改权重）

依据：spine_probe 显示 spine.005|spine.006 的 703 条硬切全落在 z 840.7–864.0mm、
横跨 x −79.9…90.2 / y −87.8…66.2 的整圈，边长中位 6.22mm，无跨壳边。
即同一条环线上 10 个壳都被切成「下半 1.0 spine.005 / 上半 1.0 spine.006」。

修法：在 [zlo,zhi] 内把该顶点的 spine.005+spine.006 总权重按 z 线性重分配，
其余组一律不动。带越宽梯度越缓；带宽受相邻骨自然范围约束，不由手感定。

用法：blender -b --factory-startup -P tools/weight/weight_spine_blend.py -- <in.blend> <out.blend>
      [--lo 0.79] [--hi 0.91] [--pair spine.005|spine.006] [--dry]
（lo/hi 为 H 的比例）
输出：SPINEBLEND {json}
"""
import bpy
import json
import sys
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))  # 仓库根
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 族内互引
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

argv = _argv()
SRC, OUT = argv[0], argv[1]
LO, HI, PAIR = 0.79, 0.91, "spine.005|spine.006"
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--lo" and i + 1 < len(argv):
        LO = float(argv[i + 1])
    if a == "--hi" and i + 1 < len(argv):
        HI = float(argv[i + 1])
    if a == "--pair" and i + 1 < len(argv):
        PAIR = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)])
me = ob.data
gi = group_index_map(ob)
P, Q = [x.strip() for x in PAIR.split("|")]
S5 = {gi[n] for n in gi if P in n}
S6 = {gi[n] for n in gi if Q in n}
if not S5 or not S6:
    print(f"SPINEBLEND_ERR pair {PAIR} 未找到组", file=sys.stderr)
    raise SystemExit(1)

co = rest_world_array(ob)
z = co[:, 2]
zmin = float(z.min())
H = float(z.max() - zmin)
zlo, zhi = zmin + LO * H, zmin + HI * H

hit, moved = 0, 0.0
for v in me.vertices:
    if not (zlo <= z[v.index] <= zhi):
        continue
    w5 = sum(g.weight for g in v.groups if g.group in S5)
    w6 = sum(g.weight for g in v.groups if g.group in S6)
    W = w5 + w6
    if W <= 1e-6:
        continue
    t = float((z[v.index] - zlo) / max(zhi - zlo, 1e-9))   # 1 = 上端 → spine.006
    # 强制两端总量：下半 W·(1−t)、上半 W·t。不能只缩放原有分配——那样权重和会掉到 t，
    # LBS 归一化后等于没改（本轮踩过：三档带宽 d_max 一位不动就是因为这个）。
    # 必须走 vertex_groups.add(..., 'REPLACE')：直接给 v.groups[i].weight 赋值在 5.2 上存盘后不生效
    # （本轮两次踩到：thigh_release 与 spine_blend 第一版都是「读数一位不动」）
    n5 = sum(1 for g in v.groups if g.group in S5)
    n6 = sum(1 for g in v.groups if g.group in S6)
    g5 = sorted(S5)[0]
    g6 = sorted(S6)[0]
    if n5:
        for g in list(v.groups):
            if g.group in S5:
                ob.vertex_groups[g.group].add([v.index], W * (1 - t) / n5, 'REPLACE')
    elif W * (1 - t) > 1e-6:
        ob.vertex_groups[g5].add([v.index], W * (1 - t), 'REPLACE')
    if n6:
        for g in list(v.groups):
            if g.group in S6:
                ob.vertex_groups[g.group].add([v.index], W * t / n6, 'REPLACE')
    elif W * t > 1e-6:
        ob.vertex_groups[g6].add([v.index], W * t, 'REPLACE')
    hit += 1
    moved += abs(t - (w6 / max(W, 1e-9))) * W

res = dict(input=SRC.split("/")[-1], pair=PAIR, lo=LO, hi=HI,
           band_mm=[round(zlo * 1000, 1), round(zhi * 1000, 1)],
           H_mm=round(H * 1000, 1), hit=hit, moved_w=round(float(moved), 1))
print("SPINEBLEND " + json.dumps(res, ensure_ascii=False))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("SPINEBLEND saved", OUT)
