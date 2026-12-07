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
import pose_util  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OBJ_A = OPT.get("obj-a")
OBJ_T = OPT.get("obj-t")
OUT = OPT.get("out", "/tmp/silh")
RES = OPT.get("res", "720x900")
TH_IOU = float(OPT.get("iou", 0.95))
TH_SCALE = float(OPT.get("scale", 1.05))

scene = bpy.context.scene
rw, rh = (int(x) for x in RES.lower().split("x"))
scene.render.resolution_x, scene.render.resolution_y = rw, rh
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "FLAT"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (1, 1, 1)
scene.display.shading.show_shadows = False
scene.display.shading.show_cavity = False

arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arms, key=lambda o: len(o.data.bones)) if arms else None
skinned = [o for o in bpy.data.objects if o.type == "MESH"
           and any(m.type == "ARMATURE" for m in o.modifiers)]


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


def pts_of(objs):
    out = []
    for o in objs:
        mw = o.matrix_world
        step = max(1, len(o.data.vertices) // 300)
        out += [mw @ o.data.vertices[i].co for i in range(0, len(o.data.vertices), step)]
    return np.array([[p.x, p.y, p.z] for p in out]) if out else np.zeros((0, 3))


p = pts_of(skinned)
x0, x1, z0, z1 = p[:, 0].min(), p[:, 0].max(), p[:, 2].min(), p[:, 2].max()
cam_data = bpy.data.cameras.new("RC")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("RCcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
d = Vector((0, 6, 0))
cam.location = Vector(((x0 + x1) / 2.0, 0.0, 0.5 * (z0 + z1))) + d
cam_data.ortho_scale = 1.35 * (z1 - z0)
cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()


def shot(name, objs):
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o not in objs
    bpy.context.view_layer.update()
    fp = os.path.join(OUT, name + ".png")
    scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(fp, check_existing=False)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(img.size[1], img.size[0], 4)
    bpy.data.images.remove(img)
    return px[:, :, 3] > 0.5, fp


def iou(a, b):
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 0.0


def align(src_objs, ref_mask, tag):
    """绕 Z 四向搜索，取与参考剪影 IoU 最高的一档；返回 (iou, deg, mask, 源身高)。"""
    init = {o.name: o.matrix_world.copy() for o in src_objs}
    # 必须绕**自己的包围盒中心**转：绕世界原点转，模型会跟着公转出画（源 OBJ 常不在原点）
    hp = pts_of(src_objs)
    ctr = Vector(((hp[:, 0].min() + hp[:, 0].max()) / 2.0, 0.0,
                  (hp[:, 2].min() + hp[:, 2].max()) / 2.0))
    best = (-1.0, 0, None, 0.0)
    for o in src_objs:
        o.hide_render = False
    for deg in (0, 90, 180, 270):
        for o in src_objs:
            o.matrix_world = (Matrix.Translation(ctr)
                              @ Matrix.Rotation(np.radians(deg), 4, "Z")
                              @ Matrix.Translation(-ctr) @ init[o.name])
        bpy.context.view_layer.update()
        m, _ = shot("%s_rot%d" % (tag, deg), src_objs)
        v = iou(m, ref_mask)
        print("ALIGN %-2s rot=%3d°  iou=%.4f" % (tag, deg, v))
        if v > best[0]:
            best = (v, deg, m, 0.0)
    for o in src_objs:
        o.matrix_world = (Matrix.Translation(ctr)
                          @ Matrix.Rotation(np.radians(best[1]), 4, "Z")
                          @ Matrix.Translation(-ctr) @ init[o.name])
    bpy.context.view_layer.update()
    h = pts_of(src_objs)
    hz = float(h[:, 2].max() - h[:, 2].min()) if len(h) else 0.0
    return best[0], best[1], best[2], hz


os.makedirs(OUT, exist_ok=True)
if arm is not None:              # rest 前先清 basis，否则看到的是存盘里那套姿势
    for b in arm.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)
pose_util.unmute_all()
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

if arm is not None:              # T：全静音 + 逐根把世界朝向指到 ±X
    for pb in arm.pose.bones:
        pose_util.mute(pb)


def aim(name, target):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    mw = pb.matrix.copy()
    head = mw.to_translation()
    cur = (mw.to_quaternion() @ Vector((0, 1, 0))).normalized()
    q = cur.rotation_difference(target.normalized())
    pb.matrix = Matrix.Translation(head) @ (q.to_matrix() @ mw.to_3x3()).to_4x4()
    bpy.context.view_layer.update()


for side, sg in (("L", 1.0), ("R", -1.0)):
    for n in ("DEF-upper_arm.%s", "DEF-forearm.%s", "DEF-hand.%s"):
        aim(n % side, Vector((sg, 0.0, 0.0)))
mask_t, f_t = shot("tpose", skinned)
res["files"]["t"] = f_t
res["sym_t"] = round(iou(mask_t, mask_t[:, ::-1]), 4)

if src_t:
    v2, deg2, m2, hz2 = align(src_t, mask_t, "T")
    res.update({"t_iou": round(v2, 4), "t_src_rot": deg2,
                "t_scale": round(hz2 / max(1e-6, z1 - z0), 3),
                "sym_src_t": round(iou(m2, m2[:, ::-1]), 4)})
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
