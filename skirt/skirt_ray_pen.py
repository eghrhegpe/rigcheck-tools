# AI生成
"""skirt_ray_pen.py — 径向射线穿透（身体顶点 → 衣物 BVH），给裙穿透一个可对外比较的数

为什么存在（2026-12-12）：
  我们原来的穿透口径是「骨局部系里裙顶点比腿面近 2mm」，项目自己判过**过敏感**（docs/1031 §六-2）：
  内衬贴着大腿也算穿。而另一种主流做法是**从身体一侧发一条径向射线**打向衣物，
  只有「衣物表面落在身体表面之内」才算穿，并能量出穿深 mm 与被穿身体顶点占比。
  这个方法在 Hello 3Dneko 的 cloth_rig_validator 里带一整套阈值（rest 2mm/1.5%、pose 14mm/3.5%），
  正好用作外部锚点。

口径（照搬思路，不照搬代码）：
  · 监控点 = 腿网格在裙区内的顶点（按最近骨段分区 thigh / calf）；
  · 射线起点 = 顶点在骨段上的投影，方向 = 径向，长度 = 到身体表面距离 + 0.08；
  · inner_hits：命中点落在身体面内侧 2–42mm；outer_hits：命中点 ≥ 身体面 −1.5mm；
  · 判定：inner 命中且没有 outer 命中 → 该身体顶点被衣物「穿在里面」，穿深 = d_body − 最内层命中距离。

用法：
  blender -b --factory-startup -P skirt_ray_pen.py -- <blend> <out.json> [angles=0,45,60,90] [mode=spring|rigid|both] [settle=48]
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from tools.gate.units_contract import waist_z  # noqa: E402
import rigcheck_util as ru  # noqa: E402
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import skirt_overlap as SO

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, outj = argv[0], argv[1]


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


ANG = [float(x) for x in arg("angles", "0,45,60,90").split(",")]
MODE = arg("mode", "both")
SETTLE = arg("settle", 48)
Z0, Z1 = arg("z0", 0.395), arg("z1", 0.560)   # 裙区（裙 0.407–0.534，两端各留 1cm）

import addon_utils  # noqa: E402
from rigcheck_util import write_json, read_json  # noqa: E402  （tmp+fsync+replace / 显式 UTF-8 读回）
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()

GARM = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
ob4 = bpy.data.objects.get("tripo_part_4")
BAND = np.array([(ob4.matrix_world @ v.co).z <= waist_z() for v in ob4.data.vertices]) if ob4 else None
MW = arm.matrix_world


def seg_of(side):
    """骨段取（髋→膝、膝→踝），用 head 而不是 tail（VRM 尾常是短桩）。"""
    th = arm.pose.bones[side + "_Thigh"]
    cf = arm.pose.bones[side + "_Calf"]
    ft = arm.pose.bones[side + "_Foot"]
    H = lambda v: np.array((MW @ v)[:], dtype=np.float64)
    return {"thigh": (H(th.head), H(cf.head)), "calf": (H(cf.head), H(ft.head))}


def wverts(name, dg=None):
    from core.eval import vert_array   # 唯一实现：core/eval.py（float64 世界坐标，内部用 context depsgraph）
    return vert_array(bpy.data.objects[name])


def garment_bvh(dg):
    verts, faces, base = [], [], 0
    for nm in GARM:
        ob = bpy.data.objects[nm]
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        keep = np.ones(len(me.vertices), bool)
        if nm == "tripo_part_4" and BAND is not None:
            keep = BAND
        idx = np.where(keep)[0]
        v = np.array([(mw @ me.vertices[i].co)[:] for i in idx], dtype=np.float64)
        remap = {int(vi): k + base for k, vi in enumerate(idx)}
        verts.append(v)
        for p in me.polygons:
            vs = [remap[int(i)] for i in p.vertices if int(i) in remap]
            if len(vs) >= 3:
                for k in range(1, len(vs) - 1):
                    faces.append((vs[0], vs[k], vs[k + 1]))
        base += len(idx)
        ev.to_mesh_clear()
    V = np.vstack(verts)
    bvh = BVHTree.FromPolygons([Vector(x) for x in V], faces, all_triangles=True)
    return bvh


def leg_bvh(dg):
    verts, faces, base = [], [], 0
    for nm in LEGS:
        ob = bpy.data.objects[nm]
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        idx = [i for i in range(len(me.vertices)) if Z0 - 0.05 <= (mw @ me.vertices[i].co).z <= Z1 + 0.05]
        remap = {int(v): k + base for k, v in enumerate(idx)}
        verts.append(np.array([(mw @ me.vertices[i].co)[:] for i in idx]))
        for p in me.polygons:
            vs = [remap[int(i)] for i in p.vertices if int(i) in remap]
            for k in range(1, len(vs) - 1):
                faces.append((vs[0], vs[k], vs[k + 1]))
        base += len(idx)
        ev.to_mesh_clear()
    return BVHTree.FromPolygons([Vector(x) for x in np.vstack(verts)], faces, all_triangles=True)


def overlap(g_bvh, l_bvh):
    """面-面交叠（实现见 skirt_overlap，与 anim_cycle_test 共用）。"""
    return SO.overlap_pairs(g_bvh, l_bvh)


def monitored():
    """裙区内的腿顶点 + 分区（身体侧，静置取一次）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for ln in LEGS:
        P = wverts(ln, dg)
        for i, p in enumerate(P):
            if not (Z0 <= p[2] <= Z1):
                continue
            out.append((ln, i, p))
    return out


def proj(pt, a, b):
    ab = b - a
    d = float(ab @ ab)
    if d <= 1e-12:
        return a.copy()
    t = max(0.0, min(1.0, float((pt - a) @ ab) / d))
    return a + ab * t


def measure(bvh, mons, segs):
    clip = 0
    maxpen = 0.0
    zones = {}
    for ln, i, p in mons:
        side = "L" if "part_1" in ln else "R"
        cand = []
        for zn, (a, b) in segs[side].items():
            ax = proj(p, a, b)
            cand.append((float(np.linalg.norm(p - ax)), zn, ax))
        d_body, zn, ax = min(cand)
        if d_body < 0.01:
            continue
        d = (np.asarray(p) - ax) / float(np.linalg.norm(np.asarray(p) - ax))
        inner, outer = [], []
        cur = 0.0
        for _ in range(4):
            loc, nor, idx, dist = bvh.ray_cast(Vector(ax + d * cur), Vector(d), float(d_body + 0.08 - cur))
            if loc is None:
                break
            t = cur + dist
            if d_body - 0.042 < t < d_body - 0.002:
                inner.append(t)
            if t >= d_body - 0.0015:
                outer.append(t)
            cur = t + 0.0008
        if inner and not outer:
            clip += 1
            pen = (d_body - max(inner)) * 1000.0
            maxpen = max(maxpen, pen)
            zones[zn] = zones.get(zn, 0) + 1
    n = max(1, len(mons))
    return {"monitored": len(mons), "clip": clip, "clip_pct": round(100.0 * clip / n, 3),
            "max_pen_mm": round(maxpen, 2), "zones": zones}


MONS = monitored()
rows = {}
for ang in ANG:
    for mode in (("rigid", "spring") if MODE == "both" else (MODE,)):
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        th = arm.pose.bones["L_Thigh"]
        cf = arm.pose.bones["L_Calf"]
        th.rotation_mode = "XYZ"
        cf.rotation_mode = "XYZ"
        th.rotation_euler[0] = math.radians(ang)
        if ang >= 60:
            cf.rotation_euler[0] = math.radians(ang * 0.55)
        arm.data.vrm_addon_extension.spring_bone1.enable_animation = (mode == "spring")
        for f in range(1, 2 + SETTLE):
            sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        gb = garment_bvh(dg)
        r = measure(gb, MONS, {s: seg_of(s) for s in ("L", "R")})
        r["og_pairs"], r["og_tris"] = overlap(gb, leg_bvh(dg))
        r["angle"] = ang
        r["mode"] = mode
        rows["%s_%g" % (mode, ang)] = r
        print("RAYPEN %-6s %3.0f°  ray: clip=%3d (%.2f%%) max=%.2fmm | 面-面: %d 对 / %d 裙三角"
              % (mode, ang, r["clip"], r["clip_pct"], r["max_pen_mm"], r["og_pairs"], r["og_tris"]))
doc = {"src": os.path.basename(src), "z": [Z0, Z1], "settle": SETTLE, "rows": rows}
write_json(outj, doc, indent=1)
asset_p = arg("asset", "")
if asset_p and os.path.exists(asset_p):
    a = read_json(asset_p)
    ov = a.setdefault("measured", {}).setdefault("overlap", {})
    ov["metric"] = "面-面三角交叠对数（裙件 vs 腿件，BVHTree.overlap）"
    ov["source"] = "skirt_ray_pen.py " + os.path.basename(src)
    for k, r in rows.items():
        ov[k] = {"pairs": r["og_pairs"], "skirt_tris": r["og_tris"]}
    write_json(asset_p, a, indent=1)
    print("RAY_OV_MERGED", asset_p)
print("RAYPEN_JSON", outj)
