# AI生成
"""poke_split.py — 把「露在外侧」按裙件拆开：外裙(part_7) / 内衬(part_4 裙区)

起因：render_poke 把「露在外侧」的三角涂红后，红块整片藏在腿后面、外裙里面看不见——
说明那批三角落在内衬上。腿在内衬外 ≠ 腿在外裙外，前者不可见。
所以「可见穿透」必须只认最外层那一件，否则报的是假数。
"""
import json
import math
import os
import sys

import bpy
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from tools.gate.units_contract import waist_z  # noqa: E402
import addon_utils
from skirt import skirt_vis_core as VC
from rigcheck_util import write_json, read_json  # noqa: E402
from riglib import clear_pose  # noqa: E402

argv = _argv()
src, outj = argv[0], argv[1]
ANGS = [float(x) for x in (argv[2] if len(argv) > 2 else "0,30,45,60,90").split(",")]
ASSET = ""
for a in argv:
    if a.startswith("asset="):
        ASSET = a.split("=", 1)[1]

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
sb = arm.data.vrm_addon_extension.spring_bone1
ob4 = bpy.data.objects["tripo_part_4"]
BAND = np.array([(ob4.matrix_world @ v.co).z <= waist_z() for v in ob4.data.vertices])
LEGS = ["tripo_part_1", "tripo_part_2"]

rows = {}
for ang in ANGS:
    for mode in ("rigid", "spring"):
        clear_pose(arm, keep_mode=True)
        th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
        th.rotation_mode = cf.rotation_mode = "XYZ"
        th.rotation_euler[0] = math.radians(ang)
        if ang >= 60:
            cf.rotation_euler[0] = math.radians(ang * 0.55)
        sb.enable_animation = (mode == "spring")
        for f in range(1, 50):
            sc.frame_set(f)
        LV, LF, _ = VC.tris_of(LEGS, zclip=(0.395, 0.560))
        for nm, keep in (("tripo_part_7", None), ("tripo_part_4", BAND)):
            GV, GF, _ = VC.tris_of([nm], keeps=[keep])
            dep, vis, (gc, gn, ga) = VC.poke(GV, GF, LV, LF)
            rows.setdefault("%s_%g" % (mode, ang), {})[nm] = {
                "pairs": int(len(dep)), "vis": int(len(vis)), "svis": int(len(vis)),
                "area_mm2": round(float(ga[vis].sum()), 1) if len(vis) else 0.0,
            }
        # 点级：只对外裙(part_7)判，且剔掉摆口/腰口边界三角（开放边界不算穿出）
        GV7, GF7, _ = VC.tris_of(["tripo_part_7"])
        gc7, gn7, _ga7 = VC.tri_geom(GV7, GF7)
        gn7 = VC.outward(GV7, gc7, gn7)
        gb7 = VC.bvh_of(GV7, GF7)
        z0, z1 = float(GV7[:, 2].min()), float(GV7[:, 2].max())
        inner = (gc7[:, 2] > z0 + 0.015) & (gc7[:, 2] < z1 - 0.015)
        ov, omax = 0, 0.0
        from mathutils import Vector as _V
        for p in LV:
            loc, _n, idx, dist = gb7.find_nearest(_V(p))
            if loc is None or dist is None or dist > 0.02 or not inner[idx]:
                continue
            sd = float((np.array(p) - np.array(loc)) @ gn7[idx])
            if sd > 0.0:
                ov += 1
                omax = max(omax, sd)
        r = rows["%s_%g" % (mode, ang)]
        r["out7_verts"], r["out7_max_mm"], r["leg_verts"] = ov, round(omax * 1000.0, 2), int(len(LV))
        print("SPLIT7 %-6s %3.0f°  腿顶点在外裙外 %3d/%d  max=%.2fmm" % (mode, ang, ov, len(LV), omax * 1000.0))
        print("SPLIT %-6s %3.0f°  外裙 相交=%3d 露=%3d 面积=%8.1f | 内衬 相交=%3d 露=%3d 面积=%8.1f"
              % (mode, ang, r["tripo_part_7"]["pairs"], r["tripo_part_7"]["vis"], r["tripo_part_7"]["area_mm2"],
                 r["tripo_part_4"]["pairs"], r["tripo_part_4"]["vis"], r["tripo_part_4"]["area_mm2"]))

write_json(outj, rows, indent=1)
print("SPLIT_JSON", outj)
if ASSET and os.path.exists(ASSET):
    doc = read_json(ASSET)
    mv = doc.setdefault("measured", {}).setdefault("overlap_vis", {})
    mv["metric"] = "只看最外层外裙(part_7)：腿三角落在裙面外侧的三角对/面积；内衬单列（腿在内衬外≠可见）"
    mv["source"] = "poke_split.py " + os.path.basename(src)
    mv["rows"] = rows
    write_json(ASSET, doc, indent=1)
    print("SPLIT_MERGED", ASSET)
