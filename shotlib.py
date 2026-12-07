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

import numpy as np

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
         "side": (4, 0, 0), "side_left": (-4, 0, 0)}


def frame_span(dx, dz, aspect, mult=1.35, mode="auto"):
    """正交取景的**竖向跨度**（ortho_scale）；横向可见宽 = 跨度 × aspect。

    坑 6（2026-12-07）：竖幅（720×900，aspect=0.8）里写 `max(dx, dz*aspect)` 等于按 0.8
    判宽——横向实际只看到 `跨度×0.8`，宽件会被裁掉两成，IoU/拼图都跟着假低。宽件要 **除**
    aspect，不是乘。
    """
    if mode == "z":
        return float(mult) * float(dz)
    return float(mult) * max(float(dz), float(dx) / (float(aspect) if aspect else 1.0))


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
    cam_data.ortho_scale = max(span, 0.05)
    d = Vector(_VIEW[view])
    cam.location = Vector((cx, 0.0, cz)) + d
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    return cam


# ── 渲染 / 剪影 / 拼图 ───────────────────────────────────────────────

def _pixels(fp):
    img = bpy.data.images.load(fp, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    px = buf.reshape(h, w, 4)[::-1]          # Blender 图像是下起，翻成图上起
    bpy.data.images.remove(img)
    return px


def render(scene, fp):
    scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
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
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 0.0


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
    ys, xs = np.where(mask)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def _mask_components(mask):
    """二值图连通块（4 邻域），按像素数降序：每块 (px, bbox)。纯 numpy，不碰 bpy。"""
    ys, xs = np.where(mask)
    n = len(xs)
    if not n:
        return []
    h, w = mask.shape
    idx = np.full(mask.shape, -1, np.int64)
    idx[ys, xs] = np.arange(n)
    parent = np.arange(n)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        if xs[i] + 1 < w:
            j = idx[ys[i], xs[i] + 1]
            if j >= 0:
                union(i, j)
        if ys[i] + 1 < h:
            j = idx[ys[i] + 1, xs[i]]
            if j >= 0:
                union(i, j)
    roots = np.array([find(i) for i in range(n)])
    uniq, inv = np.unique(roots, return_inverse=True)
    sizes = np.bincount(inv)
    minx = np.full(len(uniq), w)
    maxx = np.full(len(uniq), -1)
    miny = np.full(len(uniq), h)
    maxy = np.full(len(uniq), -1)
    np.minimum.at(minx, inv, xs)
    np.maximum.at(maxx, inv, xs)
    np.minimum.at(miny, inv, ys)
    np.maximum.at(maxy, inv, ys)
    out = [{"px": int(sizes[k]),
            "bbox": [int(minx[k]), int(miny[k]), int(maxx[k]), int(maxy[k])]}
           for k in range(len(uniq))]
    return sorted(out, key=lambda c: -c["px"])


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
          pose=None, res=None, extra=None):
    """把本轮出图写进 `<outdir>/manifest.json`（**合并**，不覆盖上一轮别的工具）。

    有了它才能回答：这张图是哪份 blend、什么机位、摆的什么姿势、哪版工具渲的。
    没有它，隔天看到一张"袖口飞了"的图，说不清是权重变了还是机位变了。
    """
    import hashlib
    import json
    fp = os.path.join(outdir, "manifest.json")
    doc = {"schema_rev": 1}
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                doc = json.load(f)
            doc.setdefault("schema_rev", 1)
        except (json, ValueError):
            doc = {"schema_rev": 1}
    entries = doc.setdefault("entries", [])
    base_blend = None
    if blend:
        base_blend = {"path": _rel_paths(os.path.abspath(blend))}
        if os.path.exists(blend):
            base_blend["sha"] = file_sha(blend, 12)
    common = {"tool": tool, "tool_rev": tool_rev, "blend": base_blend,
              "cam": cam_state(cam), "view": view, "pose": pose,
              "res": list(res) if res else None, "extra": _rel_paths(extra) if extra else None}
    for f in files:
        ap = os.path.abspath(f)
        if not os.path.exists(ap):
            continue
        e = dict(common)
        src = (extra or {}).get("source") if isinstance(extra, dict) else None
        if src and os.path.exists(src):
            e["source"] = {"path": os.path.abspath(src), "sha": file_sha(src, 12)}
        e.update({"file": os.path.basename(ap), "sha": file_sha(ap, 16),
                  "pix": pixel_sha(ap), "bytes": os.path.getsize(ap)})
        entries[:] = [x for x in entries if x.get("file") != e["file"]] + [e]
    doc["entries"] = sorted(entries, key=lambda x: x.get("file", ""))
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return fp
