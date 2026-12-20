# -*- coding: utf-8 -*-
"""bone_render.py — 骨管叠加渲染与着色图例（bone_inside / pose_sweep 共用单源）。"""
try:
    import bpy
except ModuleNotFoundError:      # pragma: no cover - 纯逻辑/单测环境
    bpy = None

from core.bone_geom import world_seg  # noqa: E402


def bone_chain(name):
    """骨名 → 链标签（spine/larm/rarm/lleg/rleg/other），供 --shot-color chain 用。

    只吃名字，不读权重：这是**画图用的粗分组**，不承担绑定判据。
    """
    import re
    n = str(name).lower()

    def side():
        if "left" in n or re.search(r"[._-]l(\.\d+)?$", n) or n.startswith("l_"):
            return "l"
        if "right" in n or re.search(r"[._-]r(\.\d+)?$", n) or n.startswith("r_"):
            return "r"
        return ""

    if any(k in n for k in ("index", "middle", "pinky", "ring", "thumb")):
        return {"l": "larm", "r": "rarm"}.get(side(), "other")
    if any(k in n for k in ("hips", "spine", "neck", "head", "chest")):
        return "spine"
    if any(k in n for k in ("upleg", "thigh", "shin", "calf", "leg", "foot", "toe")):
        return {"l": "lleg", "r": "rleg"}.get(side(), "other")
    if any(k in n for k in ("shoulder", "arm", "hand")):
        return {"l": "larm", "r": "rarm"}.get(side(), "other")
    return "other"


CHAIN_RGBA = {
    "spine": (0.86, 0.16, 0.16, 1.0),
    "larm": (0.18, 0.36, 0.86, 1.0),
    "rarm": (0.05, 0.55, 0.70, 1.0),
    "lleg": (0.10, 0.60, 0.22, 1.0),
    "rleg": (0.62, 0.66, 0.10, 1.0),
    "other": (0.55, 0.55, 0.60, 1.0),
}
STATUS_RGBA = {
    "BARE": (0.92, 0.08, 0.08, 1.0),
    "SKIN": (0.95, 0.55, 0.05, 1.0),
    "OK": (0.25, 0.65, 0.40, 1.0),
    "UNVERIFIED": (0.55, 0.55, 0.62, 1.0),   # 距离贴皮，但无闭合壳证明
    "NO_EVIDENCE": (0.40, 0.40, 0.40, 1.0),  # 没有任何有效查询
}


def shot_color(name, mode="red", verdict=None):
    """一张骨管图的着色：red 保持旧口径；chain 按链；status 按逐骨判词。"""
    if str(mode).lower() == "chain":
        return CHAIN_RGBA.get(bone_chain(name), CHAIN_RGBA["other"])
    if str(mode).lower() == "status":
        return STATUS_RGBA.get(verdict or "OK", STATUS_RGBA["OK"])
    return (0.92, 0.09, 0.09, 1.0)


def shot_legend(mode="red"):
    """图例的机读版：色值 → 含义。图里不出字，消费方要图例就照这个画。"""
    mode = str(mode).lower()
    if mode == "chain":
        return {"spine": "脊柱", "larm": "左臂/左手", "rarm": "右臂/右手",
                "lleg": "左腿/左脚", "rleg": "右腿/右脚", "other": "其他"}
    if mode == "status":
        return {"BARE": "骨露出皮外", "SKIN": "骨在皮内但贴皮", "OK": "闭合壳内证明",
                "UNVERIFIED": "贴皮但无闭合壳证明", "NO_EVIDENCE": "无有效查询"}
    return {"red": "全部骨（旧口径）"}


def _shoot(arm, meshes, names, path, views="front", color_mode="red",
           all_bones=False, joints=False, verdicts=None, xray=None,
           size="640x900", front_override=None):
    """骨管 + 灰模叠加图：两趟渲染再合成，不靠 Workbench 的 show_xray。

    2026-12-08 实测：Workbench 的 X-Ray 只在视口生效，render 出来的灰模仍然不透，
    骨管几乎全被布吃掉（此前的红管图同病）。改成：
      趟 1 只渲灰模（透明底），趟 2 只渲骨管（透明底），numpy 里骨管压灰模。
    这样 `--shot-xray` 的含义变成「灰模残留不透明度」（默认 0.35，0=只看骨）。
    另外 front 走 facing.resolve_front（Mixamo 脚趾骨已补模式），不再硬编码 +Y。
    """
    import os
    import tempfile

    from mathutils import Vector
    import numpy as np

    from core import render_common as rc
    import riglib
    from core.facing import resolve_front

    draw = list(names or [])
    if all_bones:
        draw = [b.name for b in arm.data.bones if b.use_deform]
    draw = sorted({n for n in draw if arm.data.bones.get(n)})

    mats = {}

    def mat_for(col):
        key = tuple(round(float(c), 3) for c in col)
        if key not in mats:
            m = bpy.data.materials.new("bone_%d_%d_%d" % (col[0] * 255, col[1] * 255, col[2] * 255))
            m.diffuse_color = col
            mats[key] = m
        return mats[key]

    made = []
    tubes = 0
    for name in draw:
        b = arm.data.bones.get(name)
        h, t = (Vector(q) for q in world_seg(arm, b))   # 世界坐标骨端（bone_geom 唯一口径）
        length = (t - h).length
        if length < 1e-6:
            continue
        col = shot_color(name, color_mode, (verdicts or {}).get(name))
        r = min(0.0045, max(0.0016, length * 0.05))
        bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=r, depth=length,
                                            location=(h + t) / 2.0)
        ob = bpy.context.object
        ob.name = "bone_" + name
        ob.rotation_mode = "QUATERNION"
        ob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((t - h).normalized())
        ob.data.materials.append(mat_for(col))
        ob.color = col
        made.append(ob)
        tubes += 1
        if joints:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6,
                                                radius=r * 1.3, location=h)
            js = bpy.context.object
            js.name = "joint_" + name
            js.data.materials.append(mat_for(col))
            js.color = col
            made.append(js)

    scene = bpy.context.scene
    try:
        sx, sy = [int(x) for x in str(size).lower().split("x")]
    except ValueError:
        sx, sy = 640, 900
    body_alpha = 0.35 if xray in (None, "") else float(xray)
    if str(color_mode).lower() == "red" and xray in (None, ""):
        body_alpha = 0.45

    front, src, note = resolve_front(arm, front_override)
    side = (front[1], -front[0])
    cam, cd = rc.create_ortho_cam(scene, "fitcam")
    lo, hi = riglib.depsgraph_bbox(meshes, bpy.context.evaluated_depsgraph_get())
    lo, hi = lo.copy(), hi.copy()
    for b in arm.data.bones:          # 骨端可能伸出网格（HeadTop_End / 指尖），取景要一并算
        for q in world_seg(arm, b):
            w = Vector(q)
            lo = Vector((min(lo[i], w[i]) for i in range(3)))
            hi = Vector((max(hi[i], w[i]) for i in range(3)))
    center = (lo + hi) / 2.0
    span_h = max(hi[2] - lo[2], 1e-6)
    span_w = max((hi[1] - lo[1]) if abs(front[0]) > 0.5 else (hi[0] - lo[0]), 1e-6)
    cd.ortho_scale = max(span_w, span_h) * 1.12

    def render(view, fname):
        axis = front if view in ("front", "back") else side
        if view == "back":
            axis = (-axis[0], -axis[1])
        cam.location = Vector((center[0] + axis[0] * 3.0,
                               center[1] + axis[1] * 3.0, center[2]))
        look = Vector((-axis[0], -axis[1], 0.0))
        cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = fname
        bpy.ops.render.render(write_still=True)
        return fname

    outs = []
    views_n = [v.strip() for v in str(views).split(",") if v.strip()] or ["front"]
    for view in views_n:
        rc.setup_gray_workbench(scene, sx, sy)
        scene.render.film_transparent = True
        sh = scene.display.shading
        sh.show_xray = False
        sh.color_type = "SINGLE"
        sh.single_color = (0.80, 0.80, 0.82)
        for ob in made:
            ob.hide_render = True
        for ob in meshes:
            ob.hide_render = False
        tmp_body = os.path.join(tempfile.gettempdir(), "bi_body_%s.png" % view)
        render(view, tmp_body)

        for ob in meshes:
            ob.hide_render = True
        for ob in made:
            ob.hide_render = False
        sh.color_type = "OBJECT"
        tmp_bone = os.path.join(tempfile.gettempdir(), "bi_bone_%s.png" % view)
        render(view, tmp_bone)

        body = bpy.data.images.load(os.path.abspath(tmp_body), check_existing=False)
        bone = bpy.data.images.load(os.path.abspath(tmp_bone), check_existing=False)
        w0, h0 = body.size
        bp = np.empty(w0 * h0 * 4, dtype=np.float32)
        op = np.empty(w0 * h0 * 4, dtype=np.float32)
        body.pixels.foreach_get(bp)
        bone.pixels.foreach_get(op)
        bp = bp.reshape(h0, w0, 4)
        op = op.reshape(h0, w0, 4)
        bg = np.array([0.13, 0.13, 0.15], dtype=np.float32)
        ba = bp[..., 3:4] * body_alpha
        base = bp[..., :3] * ba + bg * (1.0 - ba)
        oa = op[..., 3:4]
        rgb = op[..., :3] * oa + base * (1.0 - oa)
        out = np.empty((h0, w0, 4), dtype=np.float32)
        out[..., :3] = rgb
        out[..., 3] = 1.0
        img = bpy.data.images.new("shot_%s" % view, width=w0, height=h0)
        img.pixels.foreach_set(out.reshape(-1))
        p = path if len(views_n) == 1 else path.replace(".png", "_%s.png" % view)
        img.filepath_raw = os.path.abspath(p)
        img.file_format = "PNG"
        img.save()
        outs.append(p)
        bpy.data.images.remove(body)
        bpy.data.images.remove(bone)
        bpy.data.images.remove(img)

    meta = {"color": str(color_mode).lower(), "views": views_n,
            "all_bones": bool(all_bones), "joints": bool(joints),
            "size": [sx, sy], "body_alpha": body_alpha,
            "bones_drawn": tubes, "facing": src,
            "legend": shot_legend(color_mode)}
    print("SHOTFACE %s note=%s" % (src, note or "ok"))
    return outs, meta


