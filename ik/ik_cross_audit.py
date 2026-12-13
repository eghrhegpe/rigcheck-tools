"""ik_cross_audit.py — 抬脚时「跨侧边」全量审计：左右骨各占一端的边有多少、落在哪

ik_edge_field 的 top N 显示榜首全是 DEF-thigh.L|DEF-thigh.R、DEF-thigh.L|DEF-pelvis.L，
两端各 1.0 单骨。这类边抬一条腿必被拉 28–31mm。本脚本不取 top，而是把所有跨侧边
（一端 .L 骨、一端 .R 骨，或一端 thigh 一端 pelvis）拉全，给 z 带/|x|/d 分布，
用来反推「要让 d 降到人工作者基线 3.69mm，pelvis 权重至少要到多少」。

用法：blender -b --factory-startup -P ik_cross_audit.py -- <blend> [--mm 40] [--side L]
输出：CROSS {json}
"""

import os
# -*- coding: utf-8 -*-
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）

import bpy
import sys
import json
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
MM, SIDE = 40.0, "L"
for i, a in enumerate(argv):
    if a == "--mm" and i + 1 < len(argv):
        MM = float(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
for n in [x for x in ("thigh_parent.L", "thigh_parent.R") if arm.pose.bones.get(x)]:
    arm.pose.bones[n]["IK_FK"] = 0.0


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
rest = snap()
arm.pose.bones[f"foot_ik.{SIDE}"].matrix = (
    Matrix.Translation((0, 0, MM / 1000.0)) @ arm.pose.bones[f"foot_ik.{SIDE}"].matrix)
bpy.context.view_layer.update()
cur = snap()

zv = {}
for m in ms:
    zv[m.name] = rest[m.name][:, 2]
zall = np.concatenate([zv[m.name] for m in ms])
zmin, H = zall.min(), zall.max() - zall.min()

rows = []
for m in ms:
    names = {g.index: g.name for g in m.vertex_groups}
    rv, cv = rest[m.name], cur[m.name]
    E = np.array([e.vertices[:] for e in m.data.edges], dtype=np.int64)
    l0 = np.linalg.norm(rv[E[:, 0]] - rv[E[:, 1]], axis=1) * 1000.0
    l1 = np.linalg.norm(cv[E[:, 0]] - cv[E[:, 1]], axis=1) * 1000.0
    d = np.abs(l1 - l0)

    def top1(vi):
        bw, bn = 0.0, "-"
        for g in m.data.vertices[vi].groups:
            if g.weight > bw:
                bw, bn = g.weight, names[g.group]
        return bn, bw

    cache = {}
    for i in range(len(E)):
        a, b = int(E[i, 0]), int(E[i, 1])
        if a not in cache:
            cache[a] = top1(a)
        if b not in cache:
            cache[b] = top1(b)
        ta, wa = cache[a]
        tb, wb = cache[b]
        # 跨侧：一侧 .L 一侧 .R；或 thigh 与 pelvis
        cross = (ta.endswith(".L") and tb.endswith(".R")) or (ta.endswith(".R") and tb.endswith(".L"))
        hipmix = ("thigh" in ta and "pelvis" in tb) or ("pelvis" in ta and "thigh" in tb)
        if not (cross or hipmix):
            continue
        mid = (rv[a] + rv[b]) / 2 * 1000
        rows.append(dict(kind="cross" if cross else "hipmix", d=float(d[i]), l0=float(l0[i]),
                         z=float(mid[2]), zn=float((mid[2] - zmin) / H),
                         x=float(mid[0]), y=float(mid[1]), wa=wa, wb=wb, ta=ta, tb=tb))

arr = {k: np.array([r[k] for r in rows]) for k in ("d", "l0", "z", "zn", "x", "y", "wa", "wb")}
res = {"file": SRC.split("/")[-1], "side": SIDE, "mm": MM,
       "H_mm": round(float(H), 1),
       "n_total": len(rows),
       "n_cross": int(sum(1 for r in rows if r["kind"] == "cross")),
       "n_hipmix": int(sum(1 for r in rows if r["kind"] == "hipmix"))}
if len(rows):
    for k in ("d", "l0", "zn", "x", "y"):
        v = arr[k]
        res[k] = dict(p10=round(float(np.percentile(v, 10)), 3), p50=round(float(np.percentile(v, 50)), 3),
                      p90=round(float(np.percentile(v, 90)), 3), max=round(float(v.max()), 3),
                      min=round(float(v.min()), 3))
    res["d_over_369"] = int((arr["d"] > 3.69).sum())
    res["d_over_10"] = int((arr["d"] > 10).sum())
    # z 带分布（十带）
    bands = {}
    for k in range(10):
        m2 = (arr["zn"] >= k / 10) & (arr["zn"] < (k + 1) / 10)
        if m2.sum():
            bands[f"{k/10:.1f}-{(k+1)/10:.1f}"] = dict(n=int(m2.sum()),
                                                       d_max=round(float(arr["d"][m2].max()), 2),
                                                       d_p50=round(float(np.percentile(arr["d"][m2], 50)), 2))
    res["bands"] = bands
    # 需要的 pelvis 权重下界估算：d_new ≈ d * (1-p)
    res["need_pelvis_w"] = {f"d<{g}": round(float(1 - g / max(float(arr["d"].max()), 1e-6)), 3)
                            for g in (3.69, 5.0, 10.0)}
    # 每条 d>3.69 的明细（最多 14 条）
    big = sorted([r for r in rows if r["d"] > 3.69], key=lambda r: -r["d"])[:14]
    res["worst"] = [dict(kind=r["kind"], d=round(r["d"], 2), l0=round(r["l0"], 2),
                         zn=round(r["zn"], 3), x=round(r["x"], 1), y=round(r["y"], 1),
                         ta=r["ta"], tb=r["tb"], wa=round(r["wa"], 2), wb=round(r["wb"], 2))
                    for r in big]
np.savez("/tmp/cross_audit.npz",
         co=np.concatenate([rest[m.name] for m in ms]),
         new=np.concatenate([cur[m.name] for m in ms]),
         mids=np.array([[r["x"], r["y"], r["z"]] for r in rows]) / 1000.0,
         dd=np.array([r["d"] for r in rows]),
         kind=np.array([r["kind"] for r in rows], dtype=object))
print("CROSS " + json.dumps(res, ensure_ascii=False))
