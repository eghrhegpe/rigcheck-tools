# AI生成
"""phantom_calib.py — 用已知真值的假件校准「穿透尺子」，不再靠换口径互相说服

假件：一个开口圆筒当裙（R=150mm，高 300mm，64 段，单层），一个竖圆柱当腿（r=60mm）。
腿轴横移到 x = R - r + d，此时腿表面正好越出裙面 d mm——d 是已知真值。

对 d = -2 / 0 / 2 / 5 / 10 mm 各跑四种口径，看谁能把 d 量回来：
  1) 邻近度：腿顶点到裙面最近距离 < 5mm 的点数（旧 C12a）
  2) 径向射线：腿轴向外打，命中裙面时判「夹住」的点数（外部锚口径）
  3) 面-面交叠：三角对数量
  4) 越界三角：腿三角落在裙面外侧的三角数 + 最大穿出量（现口径）

    blender -b --factory-startup -P phantom_calib.py -- <out.json>
"""
import json
import os
import sys

import bpy
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mathutils import Vector
from mathutils.bvhtree import BVHTree

outj = sys.argv[sys.argv.index("--") + 1:][0] if "--" in sys.argv else "/tmp/phantom.json"
R, H, SEG, NZ = 0.150, 0.300, 96, 60
r_leg, SEG_L, NZ_L = 0.060, 64, 40


def tube(radius, height, seg, z0=0.0, cx=0.0, nz=1):
    """开口圆筒；nz 是高度方向的段数（1 段时三角高 0.3m，会把「越界三角」判成垃圾）。"""
    V, F = [], []
    for k in range(nz + 1):
        z = z0 + height * k / nz
        for i in range(seg):
            a = 2 * np.pi * i / seg
            V.append((cx + radius * np.cos(a), radius * np.sin(a), z))
    for k in range(nz):
        for i in range(seg):
            j = (i + 1) % seg
            a0, a1 = k * seg + i, k * seg + j
            b0, b1 = (k + 1) * seg + i, (k + 1) * seg + j
            F.append((a0, a1, b1))
            F.append((a0, b1, b0))
    return np.array(V), F


def bvh(V, F):
    return BVHTree.FromPolygons([Vector(v) for v in V], F, all_triangles=True)


def run(d):
    SV, SF = tube(R, H, SEG, nz=NZ)
    LV, LF = tube(r_leg, H * 0.6, SEG_L, z0=H * 0.2, cx=R - r_leg + d, nz=NZ_L)
    sb, lb = bvh(SV, SF), bvh(LV, LF)

    # 1) 邻近度
    near = 0
    for p in LV:
        loc, _n, _i, dist = sb.find_nearest(Vector(p))
        if loc is not None and dist is not None and dist < 0.005:
            near += 1

    # 2) 径向射线（腿轴向外打，命中裙面即算夹住）
    ray_clip = 0
    ray_n = 0
    for z in np.linspace(H * 0.25, H * 0.75, 15):
        for th in np.linspace(0, 2 * np.pi, 48, endpoint=False):
            dvec = Vector((np.cos(th), np.sin(th), 0.0))
            ax = Vector((R - r_leg + d, 0.0, z))
            inner = outer = False
            cur = 0.0
            for _ in range(4):
                loc, _nor, _idx, dist = sb.ray_cast(ax + dvec * cur, dvec, 1.0 - cur)
                if loc is None:
                    break
                t = cur + dist
                if r_leg - 0.002 < t < r_leg - 0.0002:
                    inner = True
                if t >= r_leg - 0.0002:
                    outer = True
                cur = t + 0.0005
            ray_n += 1
            if inner and not outer:
                ray_clip += 1

    # 3) 面-面交叠
    pairs = sb.overlap(lb)

    # 4) 越界三角（与 skirt_vis_core 同法：环心定向 + 腿质心在平面外侧）
    Fi = np.asarray(SF)
    A, B, C = SV[Fi[:, 0]], SV[Fi[:, 1]], SV[Fi[:, 2]]
    cen = (A + B + C) / 3.0
    n = np.cross(B - A, C - A)
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    u = cen[:, :2] - np.array([0.0, 0.0])
    u /= np.maximum(np.linalg.norm(u, axis=1), 1e-12)[:, None]
    sgn = np.where((n[:, 0] * u[:, 0] + n[:, 1] * u[:, 1]) >= 0, 1.0, -1.0)
    n = n * sgn[:, None]
    Li = np.asarray(LF)
    lc = (LV[Li[:, 0]] + LV[Li[:, 1]] + LV[Li[:, 2]]) / 3.0
    dep = np.array([float((lc[li] - cen[gi]) @ n[gi]) for gi, li in pairs]) if pairs else np.zeros(0)
    vis = int((dep > 0).sum())
    return {"d_mm": round(d * 1000, 1), "near_pts": near, "ray_clip": ray_clip,
            "pairs": len(pairs), "vis_pairs": vis,
            "max_depth_mm": round(float(dep.max()) * 1000, 2) if len(dep) else 0.0,
            "min_depth_mm": round(float(dep.min()) * 1000, 2) if len(dep) else 0.0}


rows = [run(d) for d in (-0.002, 0.0, 0.002, 0.005, 0.010)]
print("%8s %8s %9s %7s %10s %12s" % ("真值d", "邻近度点", "射线夹住", "相交对", "越界三角", "穿出深度 mean/min"))
for r in rows:
    print("%8.1f %8d %9d %7d %10d %8.2f / %.2f"
          % (r["d_mm"], r["near_pts"], r["ray_clip"], r["pairs"], r["vis_pairs"],
             (r["max_depth_mm"] + r["min_depth_mm"]) / 2, r["min_depth_mm"]))
json.dump({"R": R, "r_leg": r_leg, "rows": rows}, open(outj, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("PHANTOM_JSON", outj)
