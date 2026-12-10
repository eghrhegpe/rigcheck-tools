# -*- coding: utf-8 -*-
"""thigh_release.py — 把 z 高处的 thigh 权重按渐变带让给 pelvis（只改权重）

数据依据：抬脚 40mm 时 d>3.69mm 的 234 条边全部落在 0.43–0.57H 的裙腰/胯区，
两端各 1.0 单骨（thigh.L|thigh.R 与 thigh|pelvis）。要让最差边降到 3.69mm，
跨侧顶点 pelvis 权重须 ≥0.89。本脚本按「中心 cz ± 半宽 hw」的三角渐变把 thigh
权重让给同侧 DEF-pelvis，其余组按原比例同步缩放，权重和恒为 1。

用法：blender -b --factory-startup -P thigh_release.py -- <in.blend> <out.blend>
      [--cz 0.48] [--hw 0.06] [--radial 0] [--dry]
输出：RELEASE {json}（命中顶点数、让出的权重总量、按族统计）
"""
import bpy
import sys
import json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
CZ, HW, RAD = 0.48, 0.06, 0.0
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--cz" and i + 1 < len(argv):
        CZ = float(argv[i + 1])
    if a == "--hw" and i + 1 < len(argv):
        HW = float(argv[i + 1])
    if a == "--radial" and i + 1 < len(argv):
        RAD = float(argv[i + 1])

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
b = {x.name: x for x in arm.data.bones}
zs = np.array([(ob.matrix_world @ v.co).z for v in ob.data.vertices])
zmin, H = zs.min(), zs.max() - zs.min()
names = [g.name for g in ob.vertex_groups]
gi = {n: i for i, n in enumerate(names)}
co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])

def axis_dist(vi, bone):
    bb = b.get(bone)
    if bb is None:
        return 1e9
    h = np.array((arm.matrix_world @ bb.head_local)[:])
    t = np.array((arm.matrix_world @ bb.tail_local)[:])
    ab = t - h
    p = co[vi]
    tt = np.clip(np.dot(p - h, ab) / max(np.dot(ab, ab), 1e-9), 0, 1)
    return float(np.linalg.norm(p - (h + tt * ab)) * 1000.0)

hits, moved_total, fams = 0, 0.0, {}
for v in ob.data.vertices:
    zn = (zs[v.index] - zmin) / H
    if zn <= CZ - HW or zn >= CZ + HW:
        continue
    ramp = 1.0 - abs(zn - CZ) / HW        # 中心 1，边缘 0
    ramp = max(0.0, min(1.0, ramp))
    if ramp <= 0:
        continue
    grp = [(g.group, g.weight) for g in v.groups if g.weight > 0]
    thigh = [(i, w) for i, w in grp if "thigh" in names[i]]
    if not thigh:
        continue
    if RAD > 0:
        # 只动离同侧 thigh 轴较远的（外衣）
        tw = max(thigh, key=lambda t: t[1])
        side = ".L" if names[tw[0]].endswith(".L") else ".R"
        if axis_dist(v.index, "DEF-thigh" + side) < RAD:
            continue
    tw = max(thigh, key=lambda t: t[1])
    tn = names[tw[0]]
    side = ".L" if tn.endswith(".L") else ".R"
    pn = "DEF-pelvis" + side
    if pn not in gi:
        pn = "DEF-pelvis.L"
    pidx = gi[pn]
    move = tw[1] * ramp
    rest_sum = sum(w for i, w in grp if i != pidx)
    for g in v.groups:
        if g.group == tw[0]:
            g.weight = max(0.0, g.weight - move)
        elif g.group == pidx:
            pass
        elif rest_sum > 1e-9:
            g.weight = g.weight * (1.0 - move / rest_sum) if rest_sum > 0 else g.weight
    # 写 pelvis
    found = False
    for g in v.groups:
        if g.group == pidx:
            g.weight = g.weight + move
            found = True
    if not found:
        ob.vertex_groups[pidx].add([v.index], move, 'REPLACE')
    hits += 1
    moved_total += move
    fam = "thigh" + side
    fams[fam] = fams.get(fam, 0) + 1

res = dict(input=SRC.split("/")[-1], cz=CZ, hw=HW, radial=RAD, hits=hits,
           moved_w=round(float(moved_total), 1), fams=fams, H_mm=round(float(H) * 1000, 1))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    res["out"] = OUT.split("/")[-1]
print("RELEASE " + json.dumps(res, ensure_ascii=False))
