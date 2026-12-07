# -*- coding: utf-8 -*-
"""tpose_shot.py — 把骨架真的摆成 T 姿再出图（不是只转一根 upper_arm）

    blender -b x.blend -P papers/tpose_shot.py -- [--out dir] [--res 720x900] [--views front,side]

为什么单独写：之前给用户看的"T 姿"图只把 `upper_arm` 绕世界 Y 转到水平，
**只转了一侧、前后臂/手还沿用 A 姿角度**，肘是折的、另一条胳膊还垂着——那不是 T。

这里按解剖链把 `shoulder→upper_arm→forearm→hand` 依次用 `pose_bone.matrix`
直接指定世界朝向（Y 轴指向 ±X 水平），每根骨落到目标再算下一根，避免父子链互相覆盖；
摆姿前静音全部约束（`COPY_TRANSFORMS` 会把姿势拽回 rest，这是老坑）。

相机/清 basis/取景等公共件全在 `shotlib`（唯一实现），本文件只留"摆成 T"这一件事。
"""
from __future__ import annotations

import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OUT = S.outdir(OPT.get("out", "/tmp/tpose"))
RES = OPT.get("res", "720x900")
rw, rh = (int(x) for x in RES.lower().split("x"))
VIEWS = [v.strip() for v in OPT.get("views", "front,side").split(",") if v.strip()]

arm = S.pick_arm()
if arm is None:
    print("NO_ARMATURE")
    raise SystemExit(1)
meshes = S.skinned(arm)

S.clear_basis(arm)                       # 坑 1：不清 basis 渲出来是上一轮那套姿势
if OPT.get("nomute", "0") != "1":
    S.mute_all(arm)

if OPT.get("noaim", "0") != "1":
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        for b in ("upper_arm.%s" % side, "forearm.%s" % side, "hand.%s" % side):
            S.aim_world(arm, "DEF-" + b, Vector((sgn, 0.0, 0.0)))

scene = S.setup_workbench(bpy.context.scene, res=(rw, rh), single=(0.62, 0.62, 0.62),
                          shadows=False)
lo, hi = S.bbox(meshes, per_obj=400)
cam, cam_data, _ = S.ortho(scene, "Tcam")

shot_files = []
for v in VIEWS:
    S.fit(cam, cam_data, lo, hi, view=v, mult=1.30, res=(rw, rh), mode="z")
    fp = os.path.join(OUT, "tpose_%s.png" % v)
    S.render(scene, fp)
    print("SHOT", fp)
    shot_files.append(fp)

man = S.stamp(OUT, shot_files, "tpose_shot", 3, blend=bpy.data.filepath, cam=cam,
              view=",".join(VIEWS), pose="T(清basis+全静音+臂链对齐+CX)",
              res=(rw, rh), extra={"mute": OPT.get("nomute", "0") != "1"})
print("MANIFEST %s" % man)
