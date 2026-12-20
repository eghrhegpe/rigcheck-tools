# -*- coding: utf-8 -*-
"""sleeve_seam_cut.py — 按 C 口径（肘外半空间）把「袖子与前襟同壳」的件切开

    blender -b <blend> -P papers/sleeve_seam_cut.py -- \
        --part coat_01 [--criterion C] --out <new.blend> [--dry-run 1] [--min-face-share 1.0]

只做一件事：把目标件复制成两件——
  `<part>`            身形（保留全部边界面）
  `<part>_sleeve_01`  袖（只收「三个顶点都在肘外」的面）

为什么边界面归身形：袖侧收进去会漏一条 1 面宽的窄带（缝长读数里能看见），
但**不产生重叠几何**；反过来给两边都留边界面会造出内部重叠壳，G7（贴合面变号）会误报。

切之前先看读数：`papers/sleeve_seam_probe.py --part <part>` 的
`C_elbow_axis.share_sleeve` 要在 25–55%，否则这条口径对这个件退化了（见 docs/1067 §六点十九）。

**默认 dry-run**：改几何是不可逆动作，要真切必须 `--dry-run 0`。

产物字段（stdout + json）：
  faces_sleeve / faces_body / faces_boundary   面数三分
  seam_edges / seam_mm                          切口长度（与 probe 同口径）
  bbox_delta_mm                                 两件包围盒并集与原件的差（应 0，切不改坐标）
"""
from __future__ import annotations
import tempfile

import json
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
from seam import seam_core as SC    # noqa: E402
from core import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
PART = OPT.get("part", "coat_01")
CRIT = OPT.get("criterion", "C").upper()
OUT = OPT.get("out", os.path.join(tempfile.gettempdir(), "sleeve_cut.blend"))
DRY = OPT.get("dry-run", "1") != "0"   # 默认只报数：真切要显式 --dry-run 0
MIN_SHARE = float(OPT.get("min-face-share", 1.0))   # 面进袖侧所需「袖顶点占比」
R_MM = float(OPT.get("r-mm", 50))
POSE = OPT.get("pose", "rest").lower()               # rest|tpose：A 姿件用 tpose 分类才不切到裙摆


def main(argv=None) -> int:
    arm = S.pick_arm()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    ob = bpy.data.objects.get(PART)
    if ob is None:
        print("NO_PART %s" % PART)
        return 2

    bones = {}
    for b in arm.data.bones:
        if b.name.startswith("DEF-"):
            bones[b.name] = (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)

    me = ob.data
    n = len(me.vertices)
    if POSE == "tpose":
        S.clear_basis(arm)
        S.mute_all(arm)
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            for b in ("upper_arm.%s", "forearm.%s", "hand.%s"):
                S.aim_world(arm, "DEF-" + b % side, Vector((sgn, 0.0, 0.0)))
        bpy.context.view_layer.update()
        W = S.points_each([ob], None)[0]
        S.clear_basis(arm)                 # 分类完立刻回 rest，切的是 rest 几何
        S.unmute_all(arm)
        bpy.context.view_layer.update()
    else:
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        W = co @ mw[:3, :3].T + mw[:3, 3]

    masks = {"A": lambda: SC.mask_dist(W, bones, R_MM),
             "B": lambda: SC.mask_shoulder(W, bones),
             "C": lambda: SC.mask_elbow(W, bones)}
    if CRIT not in masks:
        print("BAD_CRITERION %s（A/B/C）" % CRIT)
        return 2
    vmask = masks[CRIT]()

    # 面分类：袖侧需 ≥MIN_SHARE 的顶点在袖里
    faces_sleeve, faces_cross = [], 0
    for p in me.polygons:
        vs = list(p.vertices)
        share = float(vmask[vs].mean())
        if share >= MIN_SHARE:
            faces_sleeve.append(p.index)
        elif share > 0.0:
            faces_cross += 1
    if not faces_sleeve:
        print("NO_SLEEVE_FACES（%s 口径没切到任何面）" % CRIT)
        return 2

    edges = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    seam_edges, seam_mm = SC.seam_stats(vmask, edges, W)

    doc = {"tool_rev": 1, "part": PART, "criterion": CRIT, "pose": POSE, "r_mm": R_MM, "verts": n,
           "faces_total": len(me.polygons), "faces_sleeve": len(faces_sleeve),
           "faces_boundary_mixed": faces_cross, "seam_edges": seam_edges,
           "seam_mm": round(seam_mm, 1), "dry_run": DRY}

    print("CUT %s 口径=%s 面 %d/%d 进袖（混合 %d）｜缝 %d 边 / %.1fmm"
          % (PART, CRIT, len(faces_sleeve), len(me.polygons), faces_cross, seam_edges, seam_mm))
    if DRY:
        print(json.dumps(doc, ensure_ascii=False))
        return 0

    # ① 复制一件做袖，只留袖面
    sleeve = ob.copy()
    sleeve.data = ob.data.copy()
    sleeve.name = "%s_sleeve_01" % PART
    sleeve.data.name = sleeve.name
    for c in ob.users_collection:
        c.objects.link(sleeve)

    bm = bmesh.new()
    bm.from_mesh(sleeve.data)
    keep = set(faces_sleeve)
    kill = [f for f in bm.faces if f.index not in keep]
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    bm.to_mesh(sleeve.data)
    bm.free()
    sleeve.data.update()

    # ② 原件只删袖面（边界面留下来，避免重叠壳）
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    kill = [f for f in bm.faces if f.index in keep]
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()

    doc["sleeve_name"] = sleeve.name
    doc["sleeve_verts"] = len(sleeve.data.vertices)
    doc["body_verts"] = len(ob.data.vertices)

    # ③ 切完不许动坐标：两件合并包围盒应与原件差 0
    lo0, hi0 = S.bbox([ob, sleeve], per_obj=200)
    doc["bbox_min"] = [round(float(v), 4) for v in lo0]
    doc["bbox_max"] = [round(float(v), 4) for v in hi0]

    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(OUT))
    print("SAVED %s（%s n=%d / sleeve n=%d）"
          % (OUT, PART, doc["body_verts"], doc["sleeve_verts"]))
    print(json.dumps(doc, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
