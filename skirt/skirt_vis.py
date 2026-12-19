# AI生成
"""skirt_vis.py — 面-面交叠的「露没露」细分：把相交对拆成「腿在外侧（露）」与「腿在内侧（贴死）」

背景：面-面交叠对数只回答「相交没相交」，45° 那 345 对里有多少真的看得见数不出来。
本脚本对每一对相交三角判定腿三角落在裙面的哪一侧：外侧 = 腿捅出裙面（渲染里可见），
内侧 = 腿贴着裙内衬（视觉无害）。侧向用「环心 → 裙三角」的几何外法向定向，
不依赖网格绕序（本件 Workbench 单面着色曾误判，法线不可信）。

    blender -b --factory-startup -P skirt_vis.py -- <blend> <out.json> \
        [angles=0,30,45,60,90] [mode=both] [settle=48]

输出：每姿势 pairs / vis_pairs / deep_pairs / max_depth_mm / out_verts / area_mm2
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
import skirt_vis_core as VC

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, outj = argv[0], argv[1]


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


ANG = [float(x) for x in arg("angles", "0,30,45,60,90").split(",")]
MODE = arg("mode", "both")
SETTLE = arg("settle", 48)
DEEP_MM = arg("deep", 1.0)
Z0, Z1 = arg("z0", 0.395), arg("z1", 0.560)

import addon_utils  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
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


tris_of = VC.tris_of
bvh_of = VC.bvh_of


def pose(side_ang, mode):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    th = arm.pose.bones["L_Thigh"]
    cf = arm.pose.bones["L_Calf"]
    th.rotation_mode = cf.rotation_mode = "XYZ"
    th.rotation_euler[0] = math.radians(side_ang)
    if side_ang >= 60:
        cf.rotation_euler[0] = math.radians(side_ang * 0.55)
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = (mode == "spring")
    for f in range(1, 2 + SETTLE):
        sc.frame_set(f)
    bpy.context.view_layer.update()


DUMP = arg("dump", "")
rows = {}
rec = []
for ang in ANG:
    for mode in (("rigid", "spring") if MODE == "both" else (MODE,)):
        pose(ang, mode)
        GV, GF, _sg = tris_of(GARM, keeps=[None, BAND] if BAND is not None else None)
        LV, LF, _sl = tris_of(LEGS, zclip=(Z0, Z1))
        dep, _vis_tri, (gc, gn, ga) = VC.poke(GV, GF, LV, LF, DEEP_MM)
        gb = bvh_of(GV, GF)
        if DUMP:
            for gi, d in zip(np.where(dep > -1e9)[0], dep):
                rec.append({"k": "%s_%g" % (mode, ang), "s": [round(float(x), 4) for x in gc[gi]],
                            "d": round(float(d), 2)})
        vis = dep > 0.0
        deep = dep > DEEP_MM

        # 点级独立复核：腿顶点到裙面的有符号距离（近邻 + 该处外法向）
        # 裙摆与腰口是开放边界，边界上的近邻一律不算（否则静止时「下摆以下的腿」被误记成在外）
        gz0, gz1 = float(GV[:, 2].min()), float(GV[:, 2].max())
        interior = (gc[:, 2] > gz0 + 0.015) & (gc[:, 2] < gz1 - 0.015)
        out_v = 0
        out_max = 0.0
        for p in LV:
            loc, nor, idx, dist = gb.find_nearest(Vector(p))
            if loc is None or dist is None or dist > 0.02 or not interior[idx]:
                continue
            sd = float((np.array(p) - np.array(loc)) @ gn[idx])
            if sd > 0.0:
                out_v += 1
                out_max = max(out_max, sd)

        r = {
            "angle": ang, "mode": mode,
            "pairs": int(len(dep)),
            "vis_pairs": int(vis.sum()),
            "vis_pct": round(100.0 * vis.sum() / max(1, len(dep)), 1),
            "deep_pairs": int(deep.sum()),
            "max_depth_mm": round(float(dep.max()), 2) if len(dep) else 0.0,
            "vis_area_mm2": round(float(ga[_vis_tri].sum()), 1) if len(_vis_tri) else 0.0,
            "out_verts": out_v,
            "out_max_mm": round(out_max * 1000.0, 2),
            "leg_verts": int(len(LV)),
        }
        rows["%s_%g" % (mode, ang)] = r
        print("VIS %-6s %3.0f°  对=%-4d 露=%-4d (%5.1f%%) 深>%.0fmm=%-3d max=%5.2fmm 面积=%7.1fmm² | 腿顶点在外 %d/%d"
              % (mode, ang, r["pairs"], r["vis_pairs"], r["vis_pct"], DEEP_MM,
                 r["deep_pairs"], r["max_depth_mm"], r["vis_area_mm2"], r["out_verts"], r["leg_verts"]))

write_json(outj, {'src': os.path.basename(src), 'settle': SETTLE, 'deep_mm': DEEP_MM, 'rows': rows}, indent=1)
print("VIS_JSON", outj)
if DUMP:
    gmap = {}
    for nm in GARM:
        ob = bpy.data.objects[nm]
        for v in ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh().vertices:
            gmap.setdefault("x", []).append(round((ob.matrix_world @ v.co).x, 4))
    write_json(DUMP, {"pairs": rec, "gar": {k: [[round(float(a), 4), round(float(b), 4)]
                                        for a, b, _c in tris_of(GARM, keeps=[None, BAND] if BAND is not None else None)[0]] for k in ["45"]}})
    print("VIS_DUMP", DUMP, len(rec))
