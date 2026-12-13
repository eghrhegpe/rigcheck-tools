"""ik_edge_field.py — IK 抬脚 40mm 后，全网格边长变化的边级定位（不预设区域）

ik_worst_edges 只看 shin/foot 权重带内部（band），带内近乎刚体（最差 0.06mm），
真正被拉长的边落在带边界上，被它的 band 过滤掉了。这里不做区域过滤，直接全边排序，
并给出两端权重组合与是否同骨，用来判「过渡带太窄」还是「跨壳串权」。

用法：blender -b --factory-startup -P ik_edge_field.py -- <blend> [--mm 40] [--side L] [--top 12]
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
MM = 40.0
TOPN = 12
MINL0 = 2.0
BAND = "--band" in argv   # 复刻 ik_mode_probe 的踝带：shin/foot 段(.001/.002 全枚举) >0.5 且 z<knee-30mm
SIDES = ["L", "R"]
for i, a in enumerate(argv):
    if a == "--mm" and i + 1 < len(argv):
        MM = float(argv[i + 1])
    if a == "--minl0" and i + 1 < len(argv):
        MINL0 = float(argv[i + 1])
    if a == "--top" and i + 1 < len(argv):
        TOPN = int(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDES = [argv[i + 1]]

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



report = {}
for side in SIDES:
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    rest = snap()
    arm.pose.bones[f"foot_ik.{side}"].matrix = (
        Matrix.Translation((0, 0, MM / 1000.0)) @ arm.pose.bones[f"foot_ik.{side}"].matrix)
    bpy.context.view_layer.update()
    cur = snap()

    rows = []
    for m in ms:
        names = {g.index: g.name for g in m.vertex_groups}
        rv, cv = rest[m.name], cur[m.name]
        E = np.array([e.vertices[:] for e in m.data.edges], dtype=np.int64)
        l0 = np.linalg.norm(rv[E[:, 0]] - rv[E[:, 1]], axis=1) * 1000.0
        l1 = np.linalg.norm(cv[E[:, 0]] - cv[E[:, 1]], axis=1) * 1000.0
        d = np.abs(l1 - l0)
        keep = l0 >= MINL0
        if BAND and side:
            vgn = {g.name: g.index for g in m.vertex_groups}
            segI = {vgn[n] for n in
                    [f"DEF-shin.{side}", f"DEF-shin.{side}.001", f"DEF-shin.{side}.002",
                     f"DEF-foot.{side}", f"DEF-foot.{side}.001"] if n in vgn}
            band = np.array([sum(g.weight for g in v.groups if g.group in segI) > 0.5
                             for v in m.data.vertices])
            knee_z = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].head).z
            band &= rv[:, 2] < knee_z - 0.03
            keep &= band[E[:, 0]] & band[E[:, 1]]
        E, l0, d = E[keep], l0[keep], d[keep]
        if len(d) == 0:
            continue
        k = min(TOPN, len(d))
        idx = np.argpartition(-d, k - 1)[:k]
        idx = idx[np.argsort(-d[idx])]

        def wl(vi):
            return sorted(((names[g.group], round(g.weight, 2)) for g in m.data.vertices[vi].groups),
                          key=lambda t: -t[1])[:3]

        for i in idx:
            a, b = int(E[i, 0]), int(E[i, 1])
            wa, wb = wl(a), wl(b)
            ta = wa[0][0] if wa else "-"
            tb = wb[0][0] if wb else "-"
            mid = ((rv[a] + rv[b]) / 2 * 1000)
            rows.append(dict(mesh=m.name, d=round(float(d[i]), 2), l0=round(float(l0[i]), 2),
                             mid=[round(float(x), 1) for x in mid],
                             a=wa, b=wb, same=bool(ta == tb), fam=f"{ta}|{tb}"))
    rows.sort(key=lambda r: -r["d"])
    report[side] = rows[:TOPN]
    print(f"=== side {side} ===")
    for r in rows[:TOPN]:
        print(f"d={r['d']:7.2f} l0={r['l0']:6.2f} mid={r['mid']} same={r['same']}")
        print(f"    A {r['a']}   B {r['b']}   fam {r['fam']}")
print("EDGEFIELD " + json.dumps(report, ensure_ascii=False))
