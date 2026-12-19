"""跨件装配接缝撕裂探针（G6 的盲区：整件飞走但边长不变）。

思路：
  1. rest 下把所有件的顶点并成一片点云，KD 找「分属不同件、距离 ≤ ε」的顶点对 —— 这些是接缝。
  2. 摆姿势后再量同一对点：seam 张开量 = 现在距离 − rest 距离。
  3. 边长比（pose_sweep / G6）只看得见「同一件内部被拉开」；这里看的是**件与件之间**被撕开。
     整件 100% 绑到错骨上，内部边长一点没变，但接缝会整条裂开 —— 只有这里能看见。

用法：
  blender -b <blend> -P tear_probe.py -- [--eps 0.0005] [--json out.json]
"""
import bpy, os, sys, json, math
import numpy as np
from mathutils import kdtree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from pose import pose_sweep as ps    # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _arg(name, default):
    return argv[argv.index(name) + 1] if name in argv else default


EPS = float(_arg("--eps", "0.0005"))
OUT = _arg("--json", None)
CELLS = [("DEF-upper_arm.L", 60.0, 0.0), ("DEF-upper_arm.L", -60.0, 0.0),
         ("DEF-upper_arm.R", 60.0, 0.0), ("DEF-thigh.L", 45.0, 0.0)]

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
if arm is None:
    print("[tear] 无骨架"); sys.exit(1)

# ── rest 点云 ──
rest, owner, off = [], [], []
co_by_obj = {}
for oi, o in enumerate(meshes):
    n = len(o.data.vertices)
    a = np.empty(n * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", a)
    mw = np.array(o.matrix_world, dtype=np.float32)
    w = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
    co_by_obj[o.name] = w
    rest.append(w)
    owner.append(np.full(n, oi, dtype=np.int32))
    off.append(np.arange(n, dtype=np.int32))
R = np.vstack(rest)
OWN = np.concatenate(owner)
OFF = np.concatenate(off)

kd = kdtree.KDTree(len(R))
for i, p in enumerate(R):
    kd.insert((float(p[0]), float(p[1]), float(p[2])), i)
kd.balance()

pairs = set()
for i in range(len(R)):
    for _, j, d in kd.find_range((float(R[i][0]), float(R[i][1]), float(R[i][2])), EPS):
        if j != i and OWN[j] != OWN[i]:
            pairs.add((min(i, j), max(i, j)))
pairs = np.array(sorted(pairs), dtype=np.int32)
print(f"[tear] 件数 {len(meshes)}｜接缝顶点对 {len(pairs)}（ε={EPS*1000:.2f}mm）")

stats = {"pieces": len(meshes), "pairs": int(len(pairs)), "cells": []}
if not len(pairs):
    print("[tear] 没有跨件接缝（件之间本来就不贴合）")
    if OUT:
        write_json(OUT, stats, indent=1, ensure_ascii=True)
    sys.exit(0)

i0, i1 = pairs[:, 0], pairs[:, 1]
rest_d = np.linalg.norm(R[i0] - R[i1], axis=1)

for bone, ax, az in CELLS:
    if not ps._pose2(arm, bone, ax, az):
        continue
    cur = {}
    for o in meshes:
        mw = np.array(o.matrix_world, dtype=np.float32)   # _co 给的是局部坐标，必须转世界
        cur[o.name] = ps._co(o) @ mw[:3, :3].T + mw[:3, 3]
    P = np.vstack([cur[o.name] for o in meshes])
    g = (np.linalg.norm(P[i0] - P[i1], axis=1) - rest_d) * 1000.0   # mm
    pos = g[g > 0]
    p99 = float(np.percentile(g, 99)) if len(g) else 0.0
    worst = int(np.argmax(g))
    oa, ob = meshes[OWN[i0[worst]]].name, meshes[OWN[i1[worst]]].name
    stat = {"bone": bone, "x": ax, "z": az, "p99_mm": round(p99, 2),
            "max_mm": round(float(g.max()), 2),
            "over2mm": int((g > 2.0).sum()), "over5mm": int((g > 5.0).sum()),
            "worst_pair": [oa, ob]}
    stats["cells"].append(stat)
    print(f"[tear] {bone} x={ax:+.0f}｜p99 {p99:5.2f}mm｜max {g.max():6.2f}mm"
          f"｜>2mm {stat['over2mm']:4d} 对｜>5mm {stat['over5mm']:3d} 对"
          f"｜最差 {oa} ↔ {ob}")

ps._clear(arm)
if OUT:
    write_json(OUT, stats, indent=1, ensure_ascii=True)
