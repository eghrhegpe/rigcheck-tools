"""ik_zprofile：把接缝应变按 z 分箱拆开看——峰值落在哪、那里的权重斜率有多陡。

ik_mode_probe 只给一个标量 abs max，看不出「峰值在 z 的哪里、那一带权重梯度多陡」。
本脚本沿 z 每 BIN mm 统计：边数、绝对增量的 max/p99、边长中位数、脚骨/小腿骨的平均权重，
用于判断瓶颈是「带位置」还是「场光滑度」。
用法：blender -b --factory-startup -P ik_zprofile.py -- <blend> --side R [--mm 40] [--bin 5]
输出：ZPJSON 一行
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os
from core import cli
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）
from core.scene_boot import show_all_objects  # noqa: E402

import json
import sys

import bpy
import numpy as np
from mathutils import Matrix
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]


opt = cli.opt_in(argv)


SIDE = opt("--side", "R"); MM = opt("--mm", 40.0); BIN = opt("--bin", 5.0)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = pick_largest_armature()
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
show_all_objects()
if "--nostretch" in argv:                     # 关 STRETCH_TO：区分「权重梯度」与「拉伸骨过驱动」
    for pb in arm.pose.bones:
        if pb.name.startswith(("DEF-", "MCH-", "ORG-")):
            for c in pb.constraints:
                if c.type == "STRETCH_TO" and not c.mute:
                    c.mute = True
for n in ("thigh_parent.L", "thigh_parent.R"):
    if arm.pose.bones.get(n):
        arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()

dg = bpy.context.evaluated_depsgraph_get()


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



rest = snap()
df = arm.pose.bones[f"DEF-foot.{SIDE}"]; ds = arm.pose.bones[f"DEF-shin.{SIDE}"]
dt = arm.pose.bones[f"DEF-thigh.{SIDE}"]; ik = arm.pose.bones[f"foot_ik.{SIDE}"]
knee_z = (arm.matrix_world @ ds.head).z - 0.03
ankle_z = (arm.matrix_world @ ds.head).z * 1000.0

best, n_best = None, -1
for m in ms:
    gi = {g.name: g.index for g in m.vertex_groups}
    if not {f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}"} & set(gi):
        continue
    idx = {gi[n] for n in (f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}") if n in gi}
    cnt = sum(1 for v in m.data.vertices if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
    if cnt > n_best:
        best, n_best = m, cnt
me = best.data
vg = {g.name: g.index for g in best.vertex_groups}
restv = rest[best.name]
wf = np.zeros(len(me.vertices)); ws = np.zeros(len(me.vertices))
for v in me.vertices:
    for g in v.groups:
        if g.group == vg.get(f"DEF-foot.{SIDE}", -1):
            wf[v.index] = g.weight
        elif g.group == vg.get(f"DEF-shin.{SIDE}", -1):
            ws[v.index] = g.weight
band = (wf + ws > 0.5) & (restv[:, 2] < knee_z)
E = np.array([e.vertices[:] for e in me.edges], dtype=np.int64)
be = E[band[E[:, 0]] & band[E[:, 1]]]
bl0 = np.linalg.norm(restv[be[:, 0]] - restv[be[:, 1]], axis=1)

ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
bpy.context.view_layer.update()
cur = snap()[best.name]
l1 = np.linalg.norm(cur[be[:, 0]] - cur[be[:, 1]], axis=1)
inc = (l1 - bl0) * 1000.0
zmid = (restv[be[:, 0], 2] + restv[be[:, 1], 2]) / 2.0 * 1000.0
wmid = (wf[be[:, 0]] + wf[be[:, 1]]) / 2.0
z0 = np.floor(zmid / BIN) * BIN
rows = []
for z in np.unique(z0):
    sel = z0 == z
    rows.append({"z": int(z), "n": int(sel.sum()),
                 "max": round(float(inc[sel].max()), 3),
                 "p99": round(float(np.percentile(inc[sel], 99)), 3),
                 "l0_med": round(float(np.median(bl0[sel]) * 1000), 3),
                 "foot_w": round(float(wmid[sel].mean()), 3)})
# 最差边的权重构成：用来判断尖峰是「权重梯度」还是「混了别的骨」
TOPN = opt("--top", 0)
tops = []
if TOPN:
    names = [g.name for g in best.vertex_groups if g.name.startswith("DEF-")]
    for i in np.argsort(-inc)[:TOPN]:
        a, b = int(be[i, 0]), int(be[i, 1])
        def wmap(v):
            d = {}
            for g in me.vertices[v].groups:
                n = names[g.group] if g.group < len(names) else str(g.group)
                if g.weight > 0.02:
                    d[n.replace("DEF-", "")] = round(g.weight, 2)
            return d
        tops.append({"z": round(float(zmid[i]), 1), "inc": round(float(inc[i]), 3),
                     "l0": round(float(bl0[i] * 1000), 2), "A": wmap(a), "B": wmap(b)})
print("ZPJSON", json.dumps({"side": SIDE, "mm": MM, "ankle_z": round(ankle_z, 1),
                            "bin": BIN, "rows": rows, "tops": tops}, ensure_ascii=False))
