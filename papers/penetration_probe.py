"""穿透探针：不查缝，查"两层互相穿过"。

拆件之后件与件之间留着 1–2 mm 天然缝，所以"接缝被拉开"这个观测量不存在（见 docs/1067）。
但"整件被挂到错骨头上 → 动起来整块飞进身体 / 扎进躯干"一定会表现为**穿透**：

  rest 下 A 的某顶点到 B 表面最近点的**有向距离** ≈ 0（贴合），
  摆姿势后同一个材质对应点（用 rest 三角形的重心坐标带过去）的有向距离**变号** → 穿透。

有向距离 = (p − q) · n_B，n_B 取 rest 朝向（防止法线翻转把读数带反）。

用法：
  blender -b <blend> -P penetration_probe.py -- [--near 0.0015] [--json out.json]
"""
import bpy, sys, json, math
import numpy as np
from mathutils import Vector, kdtree, bvhtree

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import pose_sweep as ps  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
NEAR = float(argv[argv.index("--near") + 1]) if "--near" in argv else 0.0015
OUT = argv[argv.index("--json") + 1] if "--json" in argv else None
CELLS = [("DEF-upper_arm.L", 60.0, 0.0), ("DEF-upper_arm.L", -60.0, 0.0),
         ("DEF-upper_arm.R", 60.0, 0.0), ("DEF-thigh.L", 45.0, 0.0)]

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
if arm is None:
    print("[pen] 无骨架"); sys.exit(1)


def world(o, co=None):
    if co is None:
        n = len(o.data.vertices)
        a = np.empty(n * 3, dtype=np.float32)
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        a = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", a)
        ev.to_mesh_clear()
        co = a.reshape(-1, 3)
    mw = np.array(o.matrix_world, dtype=np.float32)
    return co @ mw[:3, :3].T + mw[:3, 3]


ps._clear(arm)
REST, POLY = {}, {}
for o in meshes:
    n = len(o.data.vertices)
    a = np.empty(n * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", a)
    REST[o.name] = world(o, a.reshape(n, 3))
    tris = []
    for poly in o.data.polygons:                     # 多边形混着三角/四边，一律扇形三角化
        vs = list(poly.vertices)
        for k in range(1, len(vs) - 1):
            tris.append((vs[0], vs[k], vs[k + 1]))
    POLY[o.name] = np.array(tris, dtype=np.int32) if tris else np.zeros((0, 3), np.int32)

BVH = {}
for o in meshes:
    P = POLY[o.name]
    if not len(P):
        continue
    BVH[o.name] = bvhtree.BVHTree.FromPolygons(
        [tuple(v) for v in REST[o.name].tolist()], [tuple(int(x) for x in t) for t in P],
        epsilon=0.0)

# 全局 KD（rest），用于挑"附近有别的件"的顶点
names = list(BVH)
allp = np.vstack([REST[n] for n in names])
owner = np.concatenate([np.full(len(REST[n]), i, dtype=np.int32) for i, n in enumerate(names)])
START = np.concatenate([[0], np.cumsum([len(REST[n]) for n in names])])[:-1].astype(np.int64)
kd = kdtree.KDTree(len(allp))
for i, p in enumerate(allp):
    kd.insert((float(p[0]), float(p[1]), float(p[2])), i)
kd.balance()

# ── rest 建对应：A 顶点 → (B 名, 三角形, 重心坐标, rest 有向距离) ──
links = []
for ai, an in enumerate(names):
    idxs = np.where(owner == ai)[0]
    for gi in idxs.tolist():
        p = allp[gi]
        best = None
        for _, gj, _d in kd.find_range((float(p[0]), float(p[1]), float(p[2])), NEAR):
            bn = names[owner[gj]]
            if bn == an:
                continue
            loc, nor, tri, dist = BVH[bn].find_nearest(Vector(p.tolist()), NEAR)
            if loc is None or tri is None:
                continue
            sd = (Vector(p.tolist()) - loc).dot(nor)
            if abs(sd) > NEAR or abs(sd) < 1e-6:
                continue
            if best is None or abs(sd) < abs(best[3]):
                best = (bn, tri, loc, sd)
        if best is None:
            continue
        bn, tri, loc, sd = best
        t = POLY[bn][tri]
        v0, v1, v2 = (Vector(REST[bn][k].tolist()) for k in t)
        q = loc - v0
        e1, e2 = v1 - v0, v2 - v0
        d00, d01, d11 = e1.dot(e1), e1.dot(e2), e2.dot(e2)
        d20, d21 = q.dot(e1), q.dot(e2)
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-16:
            continue
        bv = (d11 * d20 - d01 * d21) / den
        bw = (d00 * d21 - d01 * d20) / den
        bu = 1.0 - bv - bw
        links.append((an, int(gi - START[ai]), bn, int(tri), (bu, bv, bw), float(sd)))

print(f"[pen] 件数 {len(meshes)}｜rest 贴合点对 {len(links)}（≤{NEAR*1000:.1f}mm）")
stats = {"pieces": len(meshes), "pairs": len(links), "cells": []}
if not links:
    print("[pen] 没有贴合面，穿透无从谈起")
    if OUT:
        json.dump(stats, open(OUT, "w"), indent=1)
    sys.exit(0)

# 逐条对应展开成数组，摆姿势后批量算
A_name = np.array([l[0] for l in links])
A_idx = np.array([l[1] for l in links], dtype=np.int32)
B_name = np.array([l[2] for l in links])
B_tri = np.array([l[3] for l in links], dtype=np.int32)
B_bc = np.array([l[4] for l in links], dtype=np.float32)
SD0 = np.array([l[5] for l in links], dtype=np.float32)

for bone, ax, az in CELLS:
    if not ps._pose2(arm, bone, ax, az):
        continue
    cur = {o.name: world(o) for o in meshes}
    sd1 = np.zeros(len(links), dtype=np.float32)
    for i in range(len(links)):
        an, bn = A_name[i], B_name[i]
        p = cur[an][A_idx[i]]
        t = POLY[bn][B_tri[i]]
        v0, v1, v2 = cur[bn][t[0]], cur[bn][t[1]], cur[bn][t[2]]
        n = np.cross(v1 - v0, v2 - v0)
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            sd1[i] = SD0[i]
            continue
        n /= ln
        # 法线朝向与 rest 一致（rest 时有向距离的符号给出朝向）
        q = B_bc[i][0] * v0 + B_bc[i][1] * v1 + B_bc[i][2] * v2
        sd1[i] = float(np.dot(p - q, n))
    # 变号 = 穿透；深度 = 变号后的绝对值
    flip = np.sign(sd1) != np.sign(SD0)
    depth = np.where(flip, np.abs(sd1) * 1000.0, 0.0)
    k = int(np.argmax(depth))
    kl = np.array([ps.klass(n) for n in A_name])          # 谁在穿：按 A 侧的件类分账
    brk = {c: int((flip & (kl == c)).sum()) for c in ("skin", "hair", "cloth", "other")}
    st = {"bone": bone, "x": ax, "z": az, "by_klass": brk,
          "flips": int(flip.sum()), "max_mm": round(float(depth.max()), 2),
          "over1mm": int((depth > 1.0).sum()), "over3mm": int((depth > 3.0).sum()),
          "worst": [A_name[k], B_name[k], round(float(depth[k]), 2)]}
    stats["cells"].append(st)
    print(f"[pen] {bone} x={ax:+.0f}｜变号 {st['flips']:4d} 对｜max {st['max_mm']:6.2f}mm"
          f"｜>1mm {st['over1mm']:3d}｜>3mm {st['over3mm']:3d}"
          f"｜hair {brk['hair']:2d} skin {brk['skin']:2d} cloth {brk['cloth']:2d}"
          f"｜最差 {A_name[k]} → {B_name[k]}")

ps._clear(arm)
if OUT:
    json.dump(stats, open(OUT, "w"), indent=1)
