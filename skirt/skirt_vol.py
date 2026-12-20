# AI生成
"""skirt_vol.py — 换掉「平面符号」那类近似尺子，用「点在裙体内部/外部」的奇偶判定

为什么换：phantom_calib 用已知真值（腿越出裙面 2/5/10mm）验了四种旧口径，全部没通过，
包括上一版用来报数的「腿三角落在裙面外侧」——它算出的深度和真值不成比例、还不单调。
根因：两张曲面在交线附近近似平行，用「三角形质心在对方平面哪一侧」判越界，等于掷硬币。

新口径：把裙件焊成一个闭合体（补掉摆口/腰口），腿顶点落在体外 = 真的露出来。
这个判据单调、可被假件校准，而且和渲染的「看得见」同义。

    blender -b --factory-startup -P skirt_vol.py -- phantom [out.json]
    blender -b --factory-startup -P skirt_vol.py -- <blend> <out.json> [angles=0,30,45] [mode=both]
"""
import tempfile
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import bmesh
import numpy as np
import rigcheck_util as ru  # noqa: E402
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


def closed_bvh(V, F, weld=2e-5, fill=True):
    """焊成闭合体：remove_doubles 去掉 UV 缝重复点，holes_fill 补摆口/腰口。"""
    bm = bmesh.new()
    vs = [bm.verts.new(tuple(v)) for v in V]
    bm.verts.ensure_lookup_table()
    for a, b, c in F:
        try:
            bm.faces.new((vs[a], vs[b], vs[c]))
        except ValueError:
            pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    if fill:
        bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bm.faces.ensure_lookup_table()
    out_v = [v.co.copy() for v in bm.verts]
    out_f = [[v.index for v in f.verts] for f in bm.faces]
    nb = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    bm.free()
    return BVHTree.FromPolygons(out_v, out_f, all_triangles=False), nb, (out_v, out_f)


def inside(bvh, p, dirs=None):
    """奇偶判定：多方向投票，避免单方向擦过边/面的漏判。"""
    dirs = dirs or [Vector((1, 0, 0)), Vector((0.37, 0.93, 0.11)), Vector((-0.62, 0.28, 0.73))]
    votes = 0
    for dv in dirs:
        d = dv.normalized()
        o = Vector(p)
        n = 0
        cur = 0.0
        for _ in range(64):
            loc, _nor, _i, dist = bvh.ray_cast(o + d * cur, d, 100.0 - cur)
            if loc is None:
                break
            n += 1
            cur += dist + 1e-5
        votes += (n % 2)
    return votes >= len(dirs) / 2.0


# ---------------- 假件自检 ----------------
def phantom(out):
    R, H, SEG, NZ = 0.150, 0.300, 48, 30
    r_leg, SEG_L, NZ_L = 0.060, 32, 20
    V, F = [], []
    for k in range(NZ + 1):
        z = H * k / NZ
        for i in range(SEG):
            a = 2 * np.pi * i / SEG
            V.append((R * np.cos(a), R * np.sin(a), z))
    for k in range(NZ):
        for i in range(SEG):
            j = (i + 1) % SEG
            a0, a1 = k * SEG + i, k * SEG + j
            b0, b1 = (k + 1) * SEG + i, (k + 1) * SEG + j
            F.append((a0, a1, b1))
            F.append((a0, b1, b0))
    sv = np.array(V)
    bvt, nb, _ = closed_bvh(sv, F)
    rows = []
    for d in (-0.002, 0.0, 0.002, 0.005, 0.010):
        LV, _ = [], None
        LV = []
        for k in range(NZ_L + 1):
            z = 0.06 + 0.18 * k / NZ_L
            for i in range(SEG_L):
                a = 2 * np.pi * i / SEG_L
                LV.append((R - r_leg + d + r_leg * np.cos(a), r_leg * np.sin(a), z))
        LV = np.array(LV)
        out_n = 0
        for p in LV:
            if not inside(bvt, p):
                out_n += 1
        rows.append({"d_mm": round(d * 1000, 1), "outside_pts": out_n, "pts": len(LV), "boundary_edges": nb})
        print("PHANTOM d=%6.1fmm  体外点=%4d/%d  (焊后边界边 %d)" % (d * 1000, out_n, len(LV), nb))
    write_json(out, rows, indent=1)
    print("PHANTOM_JSON", out)


if argv and argv[0] == "phantom":
    phantom(argv[1] if len(argv) > 1 else os.path.join(tempfile.gettempdir(), "phantom_vol.json"))
    sys.exit(0)


# ---------------- 资产模式 ----------------
import addon_utils  # noqa: E402
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
src, outj = argv[0], argv[1]
ANGS = [float(x) for x in arg("angles", "0,30,45,60,90").split(",")]
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
sb = arm.data.vrm_addon_extension.spring_bone1
GARM = arg("piece", "tripo_part_7")
LEGS = ["tripo_part_1", "tripo_part_2"]


def wverts(nm):
    ob = bpy.data.objects[nm]
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    V = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return V


def wmesh(nm):
    ob = bpy.data.objects[nm]
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    V = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
    F = []
    for p in me.polygons:
        vs = list(p.vertices)
        for k in range(1, len(vs) - 1):
            F.append((vs[0], vs[k], vs[k + 1]))
    ev.to_mesh_clear()
    return V, F


rows = {}
for ang in ANGS:
    for mode in ("rigid", "spring"):
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
        th.rotation_mode = cf.rotation_mode = "XYZ"
        th.rotation_euler[0] = math.radians(ang)
        if ang >= 60:
            cf.rotation_euler[0] = math.radians(ang * 0.55)
        sb.enable_animation = (mode == "spring")
        for f in range(1, 50):
            sc.frame_set(f)
        GV, GF = wmesh(GARM)
        bvt, nb, geo = closed_bvh(GV, GF)
        zmin = float(GV[:, 2].min()) + 0.005
        zmax = float(GV[:, 2].max()) - 0.005
        tested = out_n = 0
        dmax = 0.0
        for ln in LEGS:
            P = wverts(ln)
            for p in P:
                if not (zmin <= p[2] <= zmax):
                    continue
                tested += 1
                v = Vector(p)
                loc, _n, _i, dist = bvt.find_nearest(v)
                if dist is not None and dist > 0.06:
                    continue          # 离裙太远：不是穿出来，是根本没被裙覆盖
                if not inside(bvt, v):
                    out_n += 1
                    dmax = max(dmax, dist or 0.0)
        rows["%s_%g" % (mode, ang)] = {
            "tested": tested, "outside": out_n,
            "outside_pct": round(100.0 * out_n / max(1, tested), 3),
            "max_dist_mm": round(dmax * 1000, 2), "weld_boundary_edges": nb,
        }
        print("VOL %-6s %3.0f°  腿顶点在裙体外 %3d/%4d (%.2f%%)  最远 %.2fmm  焊后边界边 %d"
              % (mode, ang, out_n, tested, 100.0 * out_n / max(1, tested), dmax * 1000, nb))

write_json(outj, {'src': os.path.basename(src), 'piece': GARM, 'rows': rows}, indent=1)
print("VOL_JSON", outj)
