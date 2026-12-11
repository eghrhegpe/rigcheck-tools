# -*- coding: utf-8 -*-
"""shotlib.py — Blender 侧出图公共底座（**唯一实现**，2026-12-07）

为什么抽：`bind_views(tpose)` / `silhouette_regress` / `part_sweep` 各写了一套相机、清 basis、
世界朝向对齐、白模剪影、拼图，四处踩的是同一批坑，只有一处写了注释：

1. **存盘件里留着上一轮姿势**：只静音约束不清 basis，渲出来是上一轮那套（会塌成一团）；
2. **手写欧拉角 `(pi/2, 0, pi)` 会连滚带翻**：正交机位必须 `(-d).to_track_quat("-Z","Y")`；
3. **取景必须 rest/pose 并集**：两格分开取景，位移会被缩放骗；
4. **剪影要 `film_transparent` + alpha>0.5**：Workbench 下用 hide_render 藏旁件也一样出 alpha；
5. **源 OBJ 绕世界原点转会公转出画**：自对齐必须绕自身包围盒中心。
6. **几何差要落毫米**：`geom_diff` 用调用方标定的 mm/px 出 mm²/块/位置；`overlay_diff` 出红蓝叠图（12-07）。
7. **竖幅里按 `dx` 比 `dz*aspect` 定取景会裁宽**：横向可见 = 跨度×aspect，宽件要除 aspect
   （`frame_span`）；剪影触边用 `edge_touch` 先查，再谈 IoU 高低。

改这里的任何一处，`papers/silhouette_regress.py` / `bind_views.py` /
`papers/part_sweep.py` 同时生效——不要再在 papers 里复写第二份相机代码。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 直跑/被 -P 加载时都能找到仓内模块

import numpy as np
from schema_constants import RENDER_MANIFEST_SCHEMA_REV

try:                                  # 纯判据（iou/mirror/网格）要能在系统 python 里单测
    import bpy
except ImportError:                   # pragma: no cover
    bpy = None
try:
    from mathutils import Matrix, Vector
except ImportError:                   # pragma: no cover
    Matrix = Vector = None


# ── 骨架 / 件 ────────────────────────────────────────────────────────

def bound_to(ob, rig) -> bool:
    return any(m.type == "ARMATURE" and m.object is rig for m in ob.modifiers)


def pick_arm(label: str = ""):
    """挑主骨架：**被绑定顶点最多的那根**（不是骨骼数最多的——旁边可能躺着参考骨）。

    没有骨架返回 None。
    """
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    arm = max(arms, key=lambda a: sum(len(m.data.vertices) for m in meshes if bound_to(m, a)))
    if label:
        print("ARM %-18s bones=%d" % (arm.name, len(arm.data.bones)))
    return arm


def skinned(arm, min_verts: int = 0, skip_prefix=("WGT-",)):
    """绑到该骨架的可渲件；`hide_render` 由调用方控，绝不在这里改。"""
    return [o for o in bpy.data.objects
            if o.type == "MESH" and bound_to(o, arm)
            and len(o.data.vertices) >= min_verts
            and not any(o.name.startswith(p) for p in skip_prefix)]


# ── 姿势 ────────────────────────────────────────────────────────────

def clear_basis(arm):
    """清零所有 pose bone 的 basis。**出图前必须先做**（坑 1）。"""
    if arm is None:
        return
    for b in arm.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)


def mute_all(arm):
    import pose_util
    for pb in arm.pose.bones:
        pose_util.mute(pb)


def unmute_all(arm=None):
    import pose_util
    pose_util.unmute_all()


def aim_world(arm, bone_name: str, target) -> bool:
    """把该 pose 骨的**世界 Y 轴**指到 target（骨头位置不动）。

    逐根调用、每根落地后再算下一根，父子链才不会互相覆盖。骨名可省 `DEF-` 前缀。
    """
    if arm is None:
        return False
    pb = arm.pose.bones.get(bone_name) or arm.pose.bones.get("DEF-" + bone_name)
    if pb is None:
        return False
    mw = pb.matrix.copy()
    head = mw.to_translation()
    cur_y = (mw.to_quaternion() @ Vector((0, 1, 0))).normalized()
    q = cur_y.rotation_difference(Vector(target).normalized())
    pb.matrix = Matrix.Translation(head) @ (q.to_matrix() @ mw.to_3x3()).to_4x4()
    bpy.context.view_layer.update()
    return True


def twist_world(arm, bone_name: str, axis: str, deg: float) -> bool:
    """绕**世界轴**转该骨（`part_sweep --pose DEF-upper_arm.L:y:-90` 用的就是这条）。"""
    if arm is None:
        return False
    pb = arm.pose.bones.get(bone_name) or arm.pose.bones.get("DEF-" + bone_name)
    if pb is None:
        return False
    ax = {"x": Vector((1, 0, 0)), "y": Vector((0, 1, 0)), "z": Vector((0, 0, 1))}[axis.lower()]
    R = Matrix.Rotation(float(deg) * np.pi / 180.0, 3, ax)
    M = pb.bone.matrix_local.to_3x3()
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (M.inverted() @ R @ M).to_euler("XYZ")
    bpy.context.view_layer.update()
    return True


# ── 点云 / 包围盒 ───────────────────────────────────────────────────

def points_each(objs, per_obj: int | None = None):
    """按件返回世界坐标 N×3（foreach_get，比逐顶点 `mw @ v.co` 快一个量级）。

    `per_obj=None` 取全量（热力/位移读数必须全量）；给了就等步长抽样。
    """
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for o in objs:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        n = len(me.vertices)
        if not n:
            ev.to_mesh_clear()
            continue
        P = np.empty((n, 3), dtype=np.float64)
        me.vertices.foreach_get("co", P.ravel())
        mw = np.array(ev.matrix_world, dtype=np.float64)
        P = P @ mw[:3, :3].T + mw[:3, 3]
        ev.to_mesh_clear()
        if per_obj and n > per_obj:
            P = P[::max(1, n // per_obj)]
        out.append(P)
    return out


def points(objs, per_obj: int = 300) -> np.ndarray:
    """按件等步长采样世界坐标（N×3）；用 evaluated 网格，权重形变也算进去。"""
    parts = points_each(objs, per_obj)
    return np.vstack(parts) if parts else np.zeros((0, 3))


def bbox(objs, per_obj: int = 300):
    p = points(objs, per_obj)
    if not len(p):
        return Vector((0, 0, 0)), Vector((0, 0, 0))
    return Vector(p.min(axis=0)), Vector(p.max(axis=0))


# ── 场景 / 相机 ─────────────────────────────────────────────────────

def setup_workbench(scene, res=(180, 240), bg=0.94, single=None, outline=True,
                    shadows=True, transparent=False, light="STUDIO", cavity=False):
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = transparent
    if transparent:
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGBA"
    sh = scene.display.shading
    sh.light = light
    sh.show_cavity = cavity
    if single is None:
        sh.color_type = "OBJECT"
        sh.show_object_outline = outline
    else:
        sh.color_type = "SINGLE"
        sh.single_color = single
        sh.show_object_outline = False
    sh.show_shadows = shadows
    if not transparent:
        if scene.world is None:
            scene.world = bpy.data.worlds.new("shotworld")
        scene.world.color = (bg, bg, bg)
    return scene


def ortho(scene, name="shotcam", dist=4.0):
    """建正交相机——**委托** `render_common.create_ortho_cam`（相机对象的唯一实现）。

    这里只多返回一个「默认机位距离」给 fit/place 用；不自己 `bpy.data.cameras.new`
    （仓里已有 `riglib.setup_ortho_camera` 与 `render_common.create_ortho_cam` 两处正当实现，
    前者偏「整场景样板」、后者偏「裸机位」）。
    """
    import render_common
    cam, cam_data = render_common.create_ortho_cam(scene, name)
    return cam, cam_data, Vector((0, 0, dist))


_VIEW = {"front": (0, 4, 0), "back": (0, -4, 0),
         "right": (4, 0, 0), "left": (-4, 0, 0)}


def frame_span(dx, dz, aspect, mult=1.35, mode="auto"):
    """正交取景的**竖向跨度**（ortho_scale）；横向可见宽 = 跨度 × aspect。

    坑 6（2026-12-07）：竖幅（720×900，aspect=0.8）里写 `max(dx, dz*aspect)` 等于按 0.8
    判宽——横向实际只看到 `跨度×0.8`，宽件会被裁掉两成，IoU/拼图都跟着假低。宽件要 **除**
    aspect，不是乘。
    """
    if mode == "z":
        return float(mult) * float(dz)
    return float(mult) * max(float(dz), float(dx) / (float(aspect) if aspect else 1.0))


def place(cam, center, span, direction):
    """按「注视点 + 正交跨度 + 相机方向」摆机位（唯一实现；fit/pose_proof 共用）。

    direction 是相机相对注视点的偏移向量（长度只影响远近，正交下不影响成像）。
    """
    c = Vector(tuple(center))
    d = Vector(tuple(direction))
    cam.data.ortho_scale = max(float(span), 0.05)
    cam.location = c + d
    cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    return cam


def place_yaw_pitch(cam, center, span, yaw_deg, pitch_deg, dist=None):
    """按 yaw/pitch 摆正交机位（bind_views 的多视角用）。

    yaw=0 → 相机在 +Y（看到正脸），yaw=-90 → −X；pitch 正为抬高。
    取景默认 `span` 直接当 ortho_scale；`dist` 缺省 3 倍 span。
    """
    yaw, pitch = np.radians(yaw_deg), np.radians(pitch_deg)
    c = Vector(tuple(center))
    off = Vector((np.sin(yaw) * np.cos(pitch), np.cos(yaw) * np.cos(pitch),
                  np.sin(pitch))) * (dist or (span * 3.0))
    cam.location = c + off
    cam_data = cam.data
    cam_data.ortho_scale = max(float(span), 0.05)
    cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    return cam


def fit(cam, cam_data, lo, hi, view="front", mult=1.35, res=(180, 240), mode="auto"):
    """按包围盒定正交机位（坑 2/3/6）。

    mode="auto"：横竖两个方向都装得下（宽件优先）；mode="z"：只按身高取景。
    倍数 `mult` 原样保留各脚本的历史口径（part_sweep 1.35、silhouette 1.35、tpose 1.30）。
    **传进来的必须是 rest/pose 并集包围盒**，否则位移会被缩放骗（坑 3）。
    """
    rw, rh = res
    cx = float(0.5 * (lo.x + hi.x))
    cz = float(0.5 * (lo.z + hi.z))
    dx = float(hi.x - lo.x)
    dz = float(hi.z - lo.z)
    aspect = (rw / rh) if rh else 1.0
    span = frame_span(dx, dz, aspect, mult, mode)
    return place(cam, (cx, 0.0, cz), span, _VIEW[view])


# ── 渲染 / 剪影 / 拼图 ───────────────────────────────────────────────

def _pixels(fp):
    img = bpy.data.images.load(fp, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    px = buf.reshape(h, w, 4)[::-1]          # Blender 图像是下起，翻成图上起
    bpy.data.images.remove(img)
    return px


def render(scene, fp, guard=True):
    """出图 + **空帧自检**：alpha 全 0 = 什么都没渲出来（剪影链最大风险，docs/1167）。

    只判「有没有东西」，不判构图——剪影链里主体贴边是合法的（edge_touch 另有判据）。
    """
    scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    if guard:
        a = _pixels(fp)[:, :, 3]
        if float(a.max()) <= 0.005:
            raise AssertionError("空白出图：alpha 全 0（%s）" % fp)
    return fp


def shot_mask(scene, fp, keep=None, hide_prefix=("WGT-",), thresh=0.5):
    """白模剪影：藏掉非 keep 件，渲 PNG，取 alpha>thresh 的布尔掩膜（坑 4）。"""
    want = set(o.name for o in keep) if keep is not None else None
    for o in bpy.data.objects:
        if o.type != "MESH" or any(o.name.startswith(p) for p in hide_prefix):
            continue
        o.hide_render = (want is not None and o.name not in want)
    bpy.context.view_layer.update()
    render(scene, fp)
    return _pixels(fp)[:, :, 3] > thresh, fp


def alpha_mask(fp, thresh=0.5):
    return _pixels(fp)[:, :, 3] > thresh


def iou(a, b) -> float:
    """几何掩膜互比：空并集 = **0.0**（「没有重合」）。

    别拿它判「前景可不可信」：空前景要的是「未测」（None），那是 `pixlib.iou_fg`。
    2026-12-07 收口到 `pixlib`，本仓只剩这一处语义定义，shot_diff 与这里不再各写一份。
    """
    import pixlib
    return pixlib.iou_geom(a, b)


def mirror_iou(a) -> float:
    """左右自镜像度：绕**剪影自身包围盒中线**镜像，不是绕画面中线。

    坑 7：对象在画面里偏一格（取景中心随 rest/T/源并集变），绕画面中线镜像就会把
    「整体偏移」算成「不对称」——12-07 芦花 sym 0.76→0.68 的跳变就是这么来的。
    裁到自身 bbox 再镜像，偏移与取景都不再污染这个读数。
    """
    xs = np.where(a.any(axis=0))[0]
    ys = np.where(a.any(axis=1))[0]
    if not len(xs) or not len(ys):
        return 0.0
    c = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return iou(c, c[:, ::-1])


def edge_touch(mask) -> int:
    """剪影贴到画面边的像素数。>0 = 取景裁了，IoU 只能假低——先修机位再读数。"""
    if getattr(mask, "size", 0) == 0:
        return 0
    return int(mask[0, :].sum() + mask[-1, :].sum() + mask[:, 0].sum() + mask[:, -1].sum())


def _mask_bbox(mask):
    """[x0,y0,x1,y1] / None —— 委托 `pixlib.bbox`（本仓不再有第二份 bbox）。"""
    import pixlib
    return pixlib.bbox(mask)


def _mask_components(mask):
    """二值图连通块（4 邻域），按像素数降序：每块 `{px, bbox, w, h, fill, elongation}`。

    2026-12-07 收口到 `pixlib.components`：此前 shotlib 与 shot_diff 各写一份连通块，
    形状字段还没人给——`geom_diff` 只要 px/bbox，但 `shot_diff` 的裂缝候选要长宽比，
    两边口径必须同源，否则"是不是一条裂缝"在两处会给出两种答案。
    """
    import pixlib
    return pixlib.components(mask)["components"]


def geom_diff(ref, cand, mm_per_px=1.0, top_n=3):
    """两张剪影的**几何差**：差在多少平方毫米、落在哪几块、离中心多远（纯函数）。

    读数：`diff_px / union_px / ratio`（=1-IoU）、`diff_mm2`；`components` 按面积降序，
    每块给 `px / mm2 / bbox_px / size_mm / center_mm`（相对 ref 剪影包围盒中心的 dx/dz，毫米，
    z 向上为正）。`mm_per_px` 由调用方用「已知世界身高 / ref 剪影像素高」标定，本函数不猜。
    """
    ref = np.asarray(ref, bool)
    cand = np.asarray(cand, bool)
    if ref.shape != cand.shape:
        raise ValueError("mask 尺寸不符 %s vs %s" % (ref.shape, cand.shape))
    xor = np.logical_xor(ref, cand)
    union = np.logical_or(ref, cand)
    rb = _mask_bbox(ref)
    mm = float(mm_per_px)
    comps = []
    if rb:
        cx = (rb[0] + rb[2]) / 2.0
        cz = (rb[1] + rb[3]) / 2.0
        for c in _mask_components(xor):
            b = c["bbox"]
            w_mm = (b[2] - b[0] + 1) * mm
            h_mm = (b[3] - b[1] + 1) * mm
            dx = ((b[0] + b[2]) / 2.0 - cx) * mm
            dz = (cz - (b[1] + b[3]) / 2.0) * mm
            comps.append({"px": c["px"], "mm2": round(c["px"] * mm * mm, 1),
                          "bbox_px": b, "size_mm": [round(w_mm, 1), round(h_mm, 1)],
                          "center_mm": [round(dx, 1), round(dz, 1)]})
    return {"diff_px": int(xor.sum()), "union_px": int(union.sum()),
            "ratio": round(float(xor.sum() / union.sum()), 4) if union.sum() else 0.0,
            "diff_mm2": round(float(xor.sum()) * mm * mm, 1),
            "mm_per_px": round(mm, 4),
            "components_n": len(comps), "components": comps[:top_n]}


def overlay_diff(ref, cand):
    """差异叠图（float RGB 0–1，给 save_rgb）：灰=重合，红=ref 有 cand 缺，蓝=cand 多出。"""
    ref = np.asarray(ref, bool)
    cand = np.asarray(cand, bool)
    h, w = ref.shape
    out = np.ones((h, w, 3), np.float32) * 0.86
    both = ref & cand
    out[both] = (0.55, 0.55, 0.55)
    out[ref & ~cand] = (0.95, 0.25, 0.20)
    out[cand & ~ref] = (0.20, 0.50, 0.95)
    return out


def regress_fails(res, th_iou=0.95, th_scale=1.05):
    """源 OBJ ↔ 绑定件剪影回归的判据（纯函数，`silhouette_regress` 的唯一裁定处）。

    口径：REST_IOU / T_IOU 低于阈值即 FAIL；SYM 只跟**源自身**镜像度比（差 0.02 内算同水平）；
    SCALE 只看实测到的身高比。**没测到的键不判**——没给源就返回空表，调用方给 SKIP，
    不拿缺省 0 冒充「低于 0.95」（否则不给源就直接假红）。
    """
    fails = []
    if "rest_iou" in res and res["rest_iou"] < th_iou:
        fails.append("REST_IOU")
    if "t_iou" in res and res["t_iou"] < th_iou:
        fails.append("T_IOU")
    if ("t_iou" in res and "sym_t" in res and "sym_src_t" in res
            and res["sym_t"] < res["sym_src_t"] - 0.02):
        fails.append("SYM_IOU")
    for k in ("rest_scale", "t_scale"):
        if k in res and abs(res[k] - 1.0) > (th_scale - 1.0):
            fails.append("SCALE")
            break
    return fails


def save_rgb(arr, path):
    h, w, _ = arr.shape
    img = bpy.data.images.new("sheet", width=w, height=h, alpha=False)
    rgba = np.concatenate([arr[::-1], np.ones((h, w, 1), dtype=np.float32)], axis=2)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def grid_layout(n, cols, h, w, pad=4):
    """网格拼图的外框尺寸与每格左上角坐标（纯算术，单测用）。"""
    rows = (n + cols - 1) // cols
    shape = (rows * (h + pad) + pad, cols * (w + pad) + pad)
    slots = [divmod(k, cols) for k in range(n)]
    return shape, [(pad + c * (w + pad), pad + r * (h + pad)) for r, c in slots]


def montage(paths, cols, out, pad=4, gap_color=0.96):
    """把 PNG 列表拼成网格大图；行数由 len(paths)/cols 决定。"""
    tiles = [_pixels(p)[:, :, :3] for p in paths]
    h, w = tiles[0].shape[:2]
    shape, xs = grid_layout(len(tiles), cols, h, w, pad)
    grid = np.ones(shape + (3,), dtype=np.float32) * gap_color
    for (x, y), t in zip(xs, tiles):
        grid[y:y + h, x:x + w] = t
    save_rgb(grid, out)
    return out


def label_camera(scene, cam, text, ortho_scale, res, z=-2.0):
    """把一行字贴在相机前面（跟随取景），返回对象供删。"""
    rw, rh = res
    half_w = 0.5 * ortho_scale * (rw / rh if rw < rh else 1.0)
    half_h = 0.5 * ortho_scale * (rh / rw if rh < rw else 1.0)
    cu = bpy.data.curves.new(type="FONT", name="lbl")
    cu.body = text
    cu.size = 0.055 * ortho_scale
    ob = bpy.data.objects.new("lbl", cu)
    scene.collection.objects.link(ob)
    ob.parent = cam
    ob.location = (-0.95 * half_w, -0.92 * half_h, z)
    ob.color = (0.10, 0.10, 0.10, 1.0)
    return ob


def outdir(path):
    os.makedirs(path, exist_ok=True)
    return path

# ── 出图清单（manifest）：让每张图能自证"哪份 blend / 哪个机位 / 哪版工具" ──

def file_sha(path, short=16):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:short]


def pixel_sha(path, short=16):
    """像素指纹（不是文件指纹）：PNG 元数据/压缩每次可能不同，画面相同才是真的相同。"""
    if bpy is None:
        return None
    import hashlib
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        return hashlib.sha256(buf.tobytes()).hexdigest()[:short]
    finally:
        bpy.data.images.remove(img)


def cam_state(cam):
    if cam is None:
        return None
    loc = list(cam.matrix_world.to_translation())
    rot = [round(float(x), 4) for x in cam.matrix_world.to_euler()]
    return {"ortho_scale": round(float(cam.data.ortho_scale), 5),
            "loc": [round(float(x), 4) for x in loc], "rot": rot}


def _rel_paths(obj):
    """清单里的路径一律存仓库相对（`repo_rel`）：绝对路径换机即废，toollint 也会红。"""
    try:
        from rigcheck_util import repo_rel
    except Exception:                     # pragma: no cover
        return obj
    if isinstance(obj, dict):
        return {k: _rel_paths(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_rel_paths(v) for v in obj]
    if isinstance(obj, str) and os.path.isabs(obj):
        return repo_rel(obj)
    return obj


def stamp(outdir, files, tool, tool_rev, blend=None, cam=None, view=None,
          pose=None, res=None, extra=None, acceptance=True):
    """把本轮出图写进 `<outdir>/manifest.json`（**合并**，不覆盖上一轮别的工具）。

    有了它才能回答：这张图是哪份 blend、什么机位、摆的什么姿势、哪版工具渲的。
    没有它，隔天看到一张"袖口飞了"的图，说不清是权重变了还是机位变了。

    `acceptance=False` 给迭代预览（如 `shots --cel`）用：**写进条目与文档顶层**，不靠
    目录名区分——目录名会被复制粘贴带走，字段不会（T6 的交付要求）。
    """
    import hashlib
    import json
    fp = os.path.join(outdir, "manifest.json")
    doc = {"schema_rev": RENDER_MANIFEST_SCHEMA_REV}
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                doc = json.load(f)
            doc.setdefault("schema_rev", RENDER_MANIFEST_SCHEMA_REV)
        except (json, ValueError):
            doc = {"schema_rev": RENDER_MANIFEST_SCHEMA_REV}
    entries = doc.setdefault("entries", [])
    base_blend = None
    if blend:
        base_blend = {"path": _rel_paths(os.path.abspath(blend))}
        if os.path.exists(blend):
            base_blend["sha"] = file_sha(blend, 12)
    common = {"tool": tool, "tool_rev": tool_rev, "blend": base_blend,
              "cam": cam_state(cam), "view": view, "pose": pose,
              "res": list(res) if res else None, "acceptance": bool(acceptance),
              "extra": _rel_paths(extra) if extra else None}
    for f in files:
        ap = os.path.abspath(f)
        if not os.path.exists(ap):
            continue
        e = dict(common)
        src = (extra or {}).get("source") if isinstance(extra, dict) else None
        if src and os.path.exists(src):
            e["source"] = {"path": _rel_paths(os.path.abspath(src)), "sha": file_sha(src, 12)}
        e.update({"file": os.path.basename(ap), "sha": file_sha(ap, 16),
                  "pix": pixel_sha(ap), "bytes": os.path.getsize(ap)})
        entries[:] = [x for x in entries if x.get("file") != e["file"]] + [e]
    doc["entries"] = sorted(entries, key=lambda x: x.get("file", ""))
    # 顶层取「全部条目都为真」：只要混进一张迭代图，整份清单就不再是验收清单。
    doc["acceptance"] = all(bool(x.get("acceptance", True)) for x in doc["entries"])
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return fp


# ── 取景/像素判据（2026-12-08 从 shot_util.py 并入；原文件已删）────────────
# 并入原则：只保留「shotlib 没有的」，同名能力不复制第二份——
#   read_png 复用 _pixels（同一实现），shot() 复用 render()（同一出图路径），
#   ortho_scale 仍委托 frame_span（坑 7 的唯一公式）。

def coverage(arr, bg=None, tol=0.06, stride=2):
    """前景覆盖率。bg=None 时自动取「画面外圈中位色」——不依赖色彩管理。"""
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3:
        raise ValueError("需要 HxWxC 数组")
    a3 = a[:, :, :3]
    if bg is None:
        edge = np.concatenate([a3[0], a3[-1], a3[:, 0], a3[:, -1]])
        bg = np.median(edge, axis=0)
    a = a3[::stride, ::stride, :]
    b = np.asarray(bg, dtype=float)[:3]
    return float((np.abs(a - b).max(axis=2) > tol).mean())


def foreground_mask(arr, bg=None, tol=0.06):
    """与背景差异超过 tol 的前景像素布尔图（HxW）。"""
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3:
        raise ValueError("需要 HxWxC 数组")
    a3 = a[:, :, :3]
    if bg is None:
        edge = np.concatenate([a3[0], a3[-1], a3[:, 0], a3[:, -1]])
        bg = np.median(edge, axis=0)
    return np.abs(a3 - np.asarray(bg, dtype=float)[:3]).max(axis=2) > tol


def framed(arr, bg=None, tol=0.06, margin_px=2):
    """主体外接框 + 是否触及画面边。touch 非空 = 疑似被裁边。"""
    m = foreground_mask(arr, bg=bg, tol=tol)
    if not m.any():
        return {"empty": True, "touch": ["all"], "fill": 0.0}
    ys, xs = np.where(m)
    h, w = m.shape
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    touch = []
    if x0 <= margin_px: touch.append("left")
    if x1 >= w - 1 - margin_px: touch.append("right")
    if y0 <= margin_px: touch.append("top")
    if y1 >= h - 1 - margin_px: touch.append("bottom")
    return {"empty": False, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
            "w": w, "h": h, "touch": touch, "fill": float(m.mean()),
            "cover_w": (x1 - x0 + 1) / w, "cover_h": (y1 - y0 + 1) / h}


def assert_framed(arr, bg=None, tol=0.06, margin_px=2, min_fill=0.02):
    """两件事一起守：不是空图、主体没被裁边。"""
    f = framed(arr, bg=bg, tol=tol, margin_px=margin_px)
    if f["empty"] or f["fill"] < min_fill:
        raise AssertionError("疑似空图：前景覆盖 %.3f%% < %.1f%%" % (f["fill"] * 100, min_fill * 100))
    if f["touch"]:
        raise AssertionError(
            "疑似裁边：主体触及 %s 边｜外接框 x %d..%d / %d, y %d..%d / %d"
            % ("/".join(f["touch"]), f["x0"], f["x1"], f["w"], f["y0"], f["y1"], f["h"]))
    return f


def blank_cover(arr):
    """自适应「有没有东西」：透明图看 alpha 覆盖，实底图看与背景差。"""
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3 or a.shape[2] < 4:
        return coverage(a)
    alpha = a[:, :, 3]
    if (alpha > 0.01).mean() < 0.985:
        return float((alpha > 0.05).mean())
    return coverage(a)


def assert_not_blank(arr, bg=None, min_cover=0.02, tol=0.06):
    """出图必须不是空的（docs/1164：相机对空出图，账上正常图是纯背景）。"""
    c = coverage(arr, bg, tol=tol)
    if c < min_cover:
        raise AssertionError(f"疑似空图：前景覆盖 {c:.3%} < {min_cover:.1%}")
    return c


def assert_sequence_samples(paths, min_cover=0.005, reader=None):
    """序列抽帧守门：只判「有没有东西」，不判构图（绕圈/摆姿贴边是合法的）。"""
    if not paths:
        raise AssertionError("序列抽帧为空")
    rd = reader or read_png
    covers = []
    for p in paths:
        c = blank_cover(rd(p))
        covers.append((p, c))
        if c < min_cover:
            raise AssertionError("序列帧疑似空白：%s 覆盖 %.3f%% < %.2f%%"
                                 % (p, c * 100, min_cover * 100))
    return covers


def read_png(path):
    """PNG → float32 HxWx4（自上而下）。走 _pixels，不再复制第二份读取实现。"""
    return _pixels(path)


def bake_world(obj):
    """把对象变换烘进网格（顶点变世界坐标），并重置对象矩阵。返回 obj。"""
    obj.data.transform(obj.matrix_world)
    obj.data.update()
    obj.matrix_world.identity()
    return obj


def world_bounds(obj):
    """世界空间 (min, max)：不信 me.vertices 的局部坐标（两次踩坑的共同根因）。"""
    co = np.array([v.co[:] for v in obj.data.vertices], dtype=float)
    if not co.size:
        raise ValueError("对象没有顶点")
    return co.min(0).tolist(), co.max(0).tolist()


def height_axis(lo, hi):
    """站立体取最长轴（身高）；返回 0/1/2。"""
    ext = (np.array(hi) - np.array(lo))
    return int(np.argmax(ext))


def ortho_scale(lo, hi, margin=1.06, aspect=None, axis=2):
    """正交取景的**竖向跨度**，公式唯一来自 frame_span（坑 7）。

    axis：高度轴，默认 2。横躺资产请显式传 axis=0/1，否则拿长度当身高。
    """
    h = hi[axis] - lo[axis]
    others = [i for i in range(3) if i != axis]
    w = max(hi[others[0]] - lo[others[0]], hi[others[1]] - lo[others[1]])
    return float(frame_span(w, h, 1.0 if not aspect else float(aspect), mult=float(margin)))


def center_of(lo, hi, at=None):
    """包围盒中心；at 可指定某轴取固定高度（如头部特写传 z=0.86）。"""
    c = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
    if at:
        for i, v in at.items():
            c[int(i)] = float(v)
    return c


def look_at(loc, target, up=(0, 0, 1)):
    """相机在 loc 看向 target 的欧拉角（度）。Blender 相机朝 -Z、up +Y。纯数学可单测。"""
    L = np.array(loc, float)
    T = np.array(target, float)
    d = T - L
    n = np.linalg.norm(d)
    if n < 1e-9:
        raise ValueError("相机与目标重合")
    z = -d / n
    u = np.array(up, float)
    x = np.cross(u, z)
    if np.linalg.norm(x) < 1e-8:
        u = np.array([0, 1, 0.0])
        x = np.cross(u, z)
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z], axis=1)
    sy = np.hypot(R[0, 0], R[1, 0])
    rx = np.arctan2(R[2, 1], R[2, 2])
    ry = np.arctan2(-R[2, 0], sy if sy > 1e-12 else 1e-12)
    rz = np.arctan2(R[1, 0], R[0, 0])
    return (float(np.degrees(rx)), float(np.degrees(ry)), float(np.degrees(rz)))


def views(lo, hi, radius=None, at=None):
    """五向取景表：front / back / left / right / q34（+深度侧为 front）。"""
    h = height_axis(lo, hi)
    depth = [i for i in range(3) if i != h][0]
    width = [i for i in range(3) if i not in (h, depth)][0]
    c = center_of(lo, hi, at)
    span = max(hi[i] - lo[i] for i in range(3))
    R = float(radius or span * 2.0)
    out = []
    for name, sign_d, sign_w in (("front", 1, 0), ("back", -1, 0),
                                 ("left", 0, -1), ("right", 0, 1),
                                 ("q34", 0.72, 0.72)):
        loc = list(c)
        loc[depth] += R * sign_d
        loc[width] += R * sign_w
        out.append((name, loc, c))
    return out


def ortho_setup(scene, lo, hi, name="C", margin=1.06, at=None):
    """正交相机：创建复用 render_common.create_ortho_cam（唯一实现），这里只补 ortho_scale。"""
    from render_common import create_ortho_cam
    obj = bpy.data.objects.get(name)
    if obj is not None and obj.type == "CAMERA":
        cam_data = obj.data
        scene.camera = obj
    else:
        obj, cam_data = create_ortho_cam(scene, name)
    cam_data.type = "ORTHO"
    asp = float(scene.render.resolution_x) / float(scene.render.resolution_y or 1)
    cam_data.ortho_scale = ortho_scale(lo, hi, margin, aspect=asp)
    return obj


def shot(scene, cam_obj, lo, hi, kind, filepath, radius=None, at=None):
    """按五向表取一向出图。出图复用 render()（唯一路径），这里不自调 render.render。"""
    table = {n: (loc, c) for n, loc, c in views(lo, hi, radius, at)}
    if kind not in table:
        raise KeyError(f"未知视角 {kind}，可选 {list(table)}")
    loc, c = table[kind]
    cam_obj.location = loc
    cam_obj.rotation_euler = [float(np.radians(a)) for a in look_at(loc, c)]
    return render(scene, filepath, guard=False)
