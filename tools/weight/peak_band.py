# -*- coding: utf-8 -*-
"""tools/weight/peak_band.py — 给 40mm 抬脚的峰值边打「分带 + 左右」标签（先验，零成本）

    blender -b <blend> -P _rigcheck/tools/weight/peak_band.py -- [--mm 40] [--minl0 2.5] [--top 8]

输出：每条 over5 边落在哪个带（头/颈肩/躯干/膝裙/小腿/脚）、哪一侧（L/R/中），
以及该边两端权重最大的骨。用来先判断「瘦骨」和「峰值」是不是同一个地方，
不相干就不要再花力气做逐边与补权重。

口径与 strain_scan 完全一致：推同侧 foot_ik +40mm、l0>=minl0 才计、焊点后坐标、权重取自文件现状。
"""
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from core.foot_pose import reset_pose_basis, zero_thigh_parent_ik_fk  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402

o = parse_kv_argv()
MM = float(o.get("mm", 40))
MINL0 = float(o.get("minl0", 2.5))
TOPN = int(o.get("top", 8))

arm = pick_largest_armature()
mesh = pick_largest_skinned_mesh()
names = [g.name for g in mesh.vertex_groups]
gi = {n: i for i, n in enumerate(names)}


def bone(*keys):
    for b in arm.data.bones:
        if all(k in b.name for k in keys):
            return b
    return None


def wz(b):
    return float((arm.matrix_world @ b.head_local).z) if b else None


thL, thR = bone("thigh.L"), bone("thigh.R")
landmarks = dict(neck=wz(bone("neck")) or wz(bone("spine.006")),
                 crotch=min([v for v in (wz(thL), wz(thR)) if v is not None]),
                 knee=min([v for v in (wz(bone("shin.L")), wz(bone("shin.R"))) if v is not None]),
                 ankle=min([v for v in (wz(bone("foot.L")), wz(bone("foot.R"))) if v is not None]))


def band_of(z):
    if landmarks["neck"] is not None and z >= landmarks["neck"]:
        return "头/颈肩"
    if z >= landmarks["crotch"]:
        return "躯干"
    if z >= landmarks["knee"]:
        return "膝裙"
    if z >= landmarks["ankle"]:
        return "小腿"
    return "脚"


def snap():

    return vert_array(mesh)   # 唯一实现：core/eval.py



def reset():
    zero_thigh_parent_ik_fk(arm)
    reset_pose_basis(arm)


W = np.zeros((len(mesh.data.vertices), len(names)), dtype=np.float32)
for v in mesh.data.vertices:
    for g in v.groups:
        W[v.index, g.group] = g.weight
dom = [names[i] if W.shape[1] else "?" for i in W.argmax(1)] if W.shape[1] else ["?"] * len(mesh.data.vertices)

edges = np.array([list(e.vertices) for e in mesh.data.edges])
out = dict(file=os.path.basename(bpy.data.filepath), rig=arm.name, mm=MM, landmarks={
    k: (round(v, 3) if v is not None else None) for k, v in landmarks.items()}, sides={})

mid_x = None
if thL and thR:
    mid_x = float(((arm.matrix_world @ thL.head_local).x + (arm.matrix_world @ thR.head_local).x) / 2)
    axis = (arm.matrix_world @ thL.head_local) - (arm.matrix_world @ thR.head_local)
    axis = np.array(axis.normalized())

for side in ("L", "R"):
    pb = arm.pose.bones.get("foot_ik.%s" % side)
    if pb is None:
        out["sides"][side] = dict(err="NO_IK")
        continue
    reset()
    R = snap()
    pb.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ pb.matrix
    bpy.context.view_layer.update()
    C = snap()
    l0 = np.linalg.norm(R[edges[:, 0]] - R[edges[:, 1]], axis=1) * 1000
    l1 = np.linalg.norm(C[edges[:, 0]] - C[edges[:, 1]], axis=1) * 1000
    inc = l1 - l0
    ok = l0 >= MINL0
    sel = np.where(ok)[0]
    order = sel[np.argsort(-inc[sel])]
    over5 = sel[inc[sel] > 5]

    def side_of(x):
        if mid_x is None:
            return "中"
        d = float((x - mid_x) * 1.0)
        if abs(d) < 0.015:
            return "中"
        # 沿两髋连线投影，正方向 = L
        return "L" if ((np.array([x, 0, 0]) - np.array([mid_x, 0, 0])) @ axis) >= 0 else "R"

    def describe(idx):
        a, b = edges[idx]
        zc = float((R[a, 2] + R[b, 2]) / 2)
        return dict(edge=int(idx), inc=round(float(inc[idx]), 2),
                    z_mm=round(zc * 1000, 1), band=band_of(zc),
                    side=side_of((R[a, 0] + R[b, 0]) / 2),
                    boneA=dom[a], boneB=dom[b],
                    w_self=round(float(W[a].max() + W[b].max()), 3))

    band_tally = {}
    for idx in over5:
        a, b = edges[idx]
        zc = float((R[a, 2] + R[b, 2]) / 2)
        k = (band_of(zc), side_of((R[a, 0] + R[b, 0]) / 2))
        d = band_tally.setdefault("%s·%s" % k, dict(n=0, max=0.0))
        d["n"] += 1
        d["max"] = max(d["max"], round(float(inc[idx]), 2))
    out["sides"][side] = dict(all_max=round(float(inc.max()), 2),
                              over5=int(len(over5)),
                              band_tally=band_tally,
                              top=[describe(int(i)) for i in order[:TOPN]])

reset()
print("PEAKBAND " + json.dumps(out, ensure_ascii=False))
