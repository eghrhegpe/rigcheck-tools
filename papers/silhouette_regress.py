# -*- coding: utf-8 -*-
"""silhouette_regress.py — 绑定件与**生成源 OBJ**的截图回归（rest↔A 源、T↔T 源）

    blender -b rig.blend -P papers/silhouette_regress.py -- \
        --obj-a <A 姿源.obj> --obj-t <T 姿源.obj> --out <dir> [--iou 0.95] [--res 720x900]

为什么（docs/1067 §六点十六）：之前"像不像原版"全靠肉眼，没有回归数字。而且**源有两版**：
  `生成源（tripo3d-p2）/动作生成/*.obj`          —— 垂臂（A 姿），拆件重绑就是从它来的 → 对齐 `rest`
  `生成源（tripo3d-p2）/贴图生成（8Kpbr）/*.obj` —— 手臂外展（T 姿），贴图那一版 → 对齐 `T`

四张白模剪影，同一条钉死的相机（按 rest 件包围盒定），源绕 Z 试 0/90/180/270 自动挑对齐：
  REST_IOU  A 源 ↔ rest  ≥ --iou   绑定不许改 rest 形状（硬不变量）
  T_IOU     T 源 ↔ T      ≥ --iou   摆到 T 后要与 T 源同形（不是"我看着像"）
  SYM_IOU   T 的左右自镜像，相对 T 源自身镜像度（源本身不对称时不许双重标准）
  SCALE     身高比 ≤1.05

注意：源 OBJ 的朝向不能靠眼睛，也不能覆盖导入时的轴转换（覆盖 = 模型躺倒、只剩一角）。

相机/剪影/IoU 全在 `shotlib`（唯一实现）；本文件只留"回归判据"。
"""
from __future__ import annotations

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OBJ_A = OPT.get("obj-a")
OBJ_T = OPT.get("obj-t")
OUT = S.outdir(OPT.get("out", "/tmp/silh"))
RES = OPT.get("res", "720x900")
rw, rh = (int(x) for x in RES.lower().split("x"))
TH_IOU = float(OPT.get("iou", 0.95))
TH_SCALE = float(OPT.get("scale", 1.05))

scene = S.setup_workbench(bpy.context.scene, res=(rw, rh), single=(1, 1, 1),
                          shadows=False, transparent=True, light="FLAT", cavity=False)

arm = S.pick_arm()
skinned = S.skinned(arm) if arm else []
if not skinned:
    print("NO_SKINNED")
    raise SystemExit(1)


def load(path):
    before = set(bpy.data.objects)
    try:
        bpy.ops.wm.obj_import(filepath=path, forward_axis="NEGATIVE_Z", up_axis="Y")
    except TypeError:
        bpy.ops.import_scene.obj(filepath=path)
    got = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    for o in got:
        o.hide_render = True
    print("SRC_IMPORT %-42s %d 件" % (os.path.basename(path), len(got)))
    return got


p = S.points(skinned)
z0, z1 = float(p[:, 2].min()), float(p[:, 2].max())
cam, cam_data, _ = S.ortho(scene, "RCcam")
S.fit(cam, cam_data, Vector((p[:, 0].min(), 0, z0)), Vector((p[:, 0].max(), 0, z1)),
      view="front", mult=1.35, res=(rw, rh), mode="z")


def shot(name, objs):
    return S.shot_mask(scene, os.path.join(OUT, name + ".png"), keep=objs)


def align(src_objs, ref_mask, tag):
    """绕 Z 四向搜索，取与参考剪影 IoU 最高的一档；返回 (iou, deg, mask, 源身高)。"""
    init = {o.name: o.matrix_world.copy() for o in src_objs}
    # 必须绕**自己的包围盒中心**转：绕世界原点转，模型会跟着公转出画（坑 5）
    hp = S.points(src_objs)
    ctr = Vector(((hp[:, 0].min() + hp[:, 0].max()) / 2.0, 0.0,
                  (hp[:, 2].min() + hp[:, 2].max()) / 2.0))
    best = (-1.0, 0, None)
    for o in src_objs:
        o.hide_render = False
    for deg in (0, 90, 180, 270):
        for o in src_objs:
            o.matrix_world = (Matrix.Translation(ctr)
                              @ Matrix.Rotation(np.radians(deg), 4, "Z")
                              @ Matrix.Translation(-ctr) @ init[o.name])
        bpy.context.view_layer.update()
        m, _ = shot("%s_rot%d" % (tag, deg), src_objs)
        v = S.iou(m, ref_mask)
        print("ALIGN %-2s rot=%3d°  iou=%.4f" % (tag, deg, v))
        # 差不到 0.002 视为打平，取**小角度**：90/270 只差方向、IoU 常年咬在千分位，
        # 谁赢决定镜像度读数（选 270 时 sym_src_t 会好看 0.08），不能让它随机翻。
        if v > best[0] + 0.002:
            best = (v, deg, m)
    for o in src_objs:
        o.matrix_world = (Matrix.Translation(ctr)
                          @ Matrix.Rotation(np.radians(best[1]), 4, "Z")
                          @ Matrix.Translation(-ctr) @ init[o.name])
    bpy.context.view_layer.update()
    h = S.points(src_objs)
    hz = float(h[:, 2].max() - h[:, 2].min()) if len(h) else 0.0
    return best[0], best[1], best[2], hz


S.clear_basis(arm)                       # rest 前先清 basis，否则看到的是存盘里那套姿势
S.unmute_all(arm)
mask_rest, f_rest = shot("rest", skinned)

src_a = load(OBJ_A) if OBJ_A else []
src_t = load(OBJ_T) if OBJ_T else []

res = {"files": {"rest": f_rest}, "threshold": TH_IOU}
if src_a:
    v, deg, m, hz = align(src_a, mask_rest, "A")
    res.update({"rest_iou": round(v, 4), "rest_src_rot": deg,
                "rest_scale": round(hz / max(1e-6, z1 - z0), 3)})
    shot("src_a", src_a)
    for o in src_a:
        o.hide_render = True

if arm is not None:                      # T：全静音 + 逐根把世界朝向指到 ±X
    S.mute_all(arm)
for side, sg in (("L", 1.0), ("R", -1.0)):
    for n in ("upper_arm.%s", "forearm.%s", "hand.%s"):
        S.aim_world(arm, "DEF-" + n % side, Vector((sg, 0.0, 0.0)))

mask_t, f_t = shot("tpose", skinned)
res["files"]["t"] = f_t
res["sym_t"] = round(S.mirror_iou(mask_t), 4)

if src_t:
    v2, deg2, m2, hz2 = align(src_t, mask_t, "T")
    res.update({"t_iou": round(v2, 4), "t_src_rot": deg2,
                "t_scale": round(hz2 / max(1e-6, z1 - z0), 3),
                "sym_src_t": round(S.mirror_iou(m2), 4)})
    shot("src_t", src_t)

fails = []
if res.get("rest_iou", 0) < TH_IOU:
    fails.append("REST_IOU")
if src_t and res.get("t_iou", 0) < TH_IOU:
    fails.append("T_IOU")
if src_t and res["sym_t"] < res["sym_src_t"] - 0.02:
    fails.append("SYM_IOU")
for k in ("rest_scale", "t_scale"):
    if k in res and abs(res[k] - 1.0) > (TH_SCALE - 1.0) and "SCALE" not in fails:
        fails.append("SCALE")
res["verdict"] = "FAIL " + " ".join(fails) if fails else "OK"

print("SILHOUETTE " + "  ".join("%s=%.4f" % (k, res[k]) for k in
                                ("rest_iou", "t_iou", "sym_t", "sym_src_t") if k in res))
print("VERDICT %s" % res["verdict"])
with open(os.path.join(OUT, "silhouette.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print("OUT", os.path.join(OUT, "silhouette.json"))
