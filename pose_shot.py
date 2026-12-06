# -*- coding: utf-8 -*-
"""pose_shot.py — 任意骨姿态 → 正交多视图 → 一张拼图（"数字看不出好不好看"的出口）

    blender -b asset.blend -P pose_shot.py -- --outdir /abs/dir --tag hair \
        --poses "head:y:30;DEF-hair_long_L_01_02:x:25+DEF-hair_long_R_01_02:x:25" \
        [--views side,front] [--close hair_long,head] [--res 560x820] \
        [--color "hair_long:0.95,0.45,0.15"]

为什么有（2026-12-06 丛雨长发挂链时缺）：
  `pose_render` 只渲「某个 action 的某一帧」，而链骨自摆、单骨极值这些**没有 action**；
  `mesh_render` 只渲静息；`limbprobe` 只框单肢。要看「链骨自摆 25° 头发飘成什么样」当时
  只能写一次性脚本——本工具把它固定下来：第一列恒为 `rest`，其余每个 `--poses` 项一个状态。

口径（与 render_common / riglib 一套）：
  - Workbench + OBJECT 颜色（按件名前缀上色，头发/头壳/身体分得清）。
    这一点是硬的：单图集交付只有 1 个材质，靠材质根本分不出「哪块是头发」。
  - 正交相机，**所有状态共用同一取景**（rest 时算一次），否则位移会被缩放骗。
  - 单状态文件 `{outdir}/{tag}_{state}_{view}.png`；拼图 `{outdir}/{tag}_sheet.png`
    （**行=视角，列=状态**，第一列 rest）。
  - 只读：不改权重、不存 blend、不动 action。
  - `--poses` 用 `;` 分状态、`+` 拼多骨、`骨:轴:度`（轴只认 x/y/z）。
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import riglib  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

AXIS = {"x": 0, "y": 1, "z": 2}
VIEWS = {
    # 名: (相机所在轴, 符号)；本线资产正面是 +Y（facing.py 判，别硬编码在别处）
    "front": ("y", 1),
    "back": ("y", -1),
    "side": ("x", 1),
    "left": ("x", -1),
}
DEF_COLORS = {"hair_long": (0.95, 0.45, 0.15, 1.0), "head": (0.25, 0.55, 0.95, 1.0)}


def _rgb(s):
    v = [float(x) for x in s.split(",")]
    return (v[0], v[1], v[2], 1.0)


def _state_name(expr: str, i: int) -> str:
    parts = expr.split("+")
    if len(parts) == 1:
        bone, axis, deg = parts[0].strip().split(":")
        return f"{bone.split('-')[-1]}_{axis.strip()}{deg.strip()}".replace(".", "_")
    return f"multi{i}"


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    outdir = o.get("outdir")
    if not outdir:
        print("用法：-- --outdir /abs/dir --tag t [--poses \"骨:轴:度;...\"]", file=sys.stderr)
        return 2
    os.makedirs(outdir, exist_ok=True)
    tag = o.get("tag", "pose")
    rw, rh = (int(x) for x in o.get("res", "560x820").lower().split("x"))
    views = [v.strip() for v in o.get("views", "side,front").split(",") if v.strip()]
    views = [v for v in views if v in VIEWS] or ["side"]

    colors = dict(DEF_COLORS)
    if o.get("color"):
        k, v = o["color"].split(":")
        colors[k.strip()] = _rgb(v)

    arm = riglib.pick_armature()
    meshes = riglib.mesh_children(arm) if arm else []
    if arm is None or not meshes:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    sc = bpy.context.scene
    for ob in meshes:
        key = next((k for k in colors if ob.name.startswith(k)), None)
        ob.color = colors[key] if key else (0.82, 0.82, 0.85, 1.0)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "OBJECT"
    sc.display.shading.show_cavity = True
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (1.0, 1.0, 1.0)
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_x, sc.render.resolution_y = rw, rh
    sc.render.film_transparent = False

    cam_data = bpy.data.cameras.new("POSESHOT")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("POSESHOT", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam

    def flush(n=2):
        for _ in range(n):
            bpy.context.view_layer.update()
            bpy.context.evaluated_depsgraph_get().update()

    def clear():
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        flush()

    close = o.get("close")
    frame_objs = meshes
    if close:
        prefs = tuple(p.strip() for p in close.split(",") if p.strip())
        frame_objs = [m for m in meshes if m.name.startswith(prefs)] or meshes
    clear()
    lo, hi = riglib.depsgraph_bbox(frame_objs, bpy.context.evaluated_depsgraph_get())
    center = (lo + hi) / 2.0
    cam_data.ortho_scale = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) * 1.06

    def apply_pose(expr):
        for part in expr.split("+"):
            bone, axis, deg = part.strip().split(":")
            pb = arm.pose.bones.get(bone)
            if pb is None:
                print(f"WARN 找不到骨 {bone}，跳过", file=sys.stderr)
                continue
            pb.rotation_mode = "XYZ"
            e = list(pb.rotation_euler)
            e[AXIS[axis.strip().lower()]] += float(deg) * 3.141592653589793 / 180.0
            pb.rotation_euler = e

    def aim(view):
        ax, sign = VIEWS[view]
        d = 3.0 * sign
        if ax == "y":
            cam.location = (center[0], center[1] + d, center[2])
            cam.rotation_euler = (1.5707963, 0.0, 3.1415927 if sign > 0 else 0.0)
        else:
            cam.location = (center[0] + d, center[1], center[2])
            cam.rotation_euler = (1.5707963, 0.0, 1.5707963 if sign > 0 else -1.5707963)

    exprs = [e.strip() for e in (o.get("poses") or "").split(";") if e.strip()]
    states = [("rest", None)] + [(_state_name(e, i + 1), e) for i, e in enumerate(exprs)]
    files = {}
    for name, expr in states:
        clear()
        if expr:
            apply_pose(expr)
            flush()
        for view in views:
            aim(view)
            path = os.path.join(outdir, f"{tag}_{name}_{view}.png")
            sc.render.filepath = path
            bpy.ops.render.render(write_still=True)
            files[(name, view)] = path
        print(f"SHOT {name}（{len(views)} 视图）")

    if len(states) * len(views) <= 1:
        return 0
    W, H = rw * len(states), rh * len(views)          # Blender 图原点在左下 → 行序倒着拼
    sheet = bpy.data.images.new(f"{tag}_sheet", W, H, alpha=False)
    buf = [0.0] * (W * H * 4)
    for ci, (name, _) in enumerate(states):
        for ri, view in enumerate(views):
            img = bpy.data.images.load(files[(name, view)])
            px = [0.0] * (rw * rh * 4)
            img.pixels.foreach_get(px)
            bpy.data.images.remove(img)
            row = len(views) - 1 - ri
            for y in range(rh):
                src = y * rw * 4
                dst = ((row * rh + y) * W + ci * rw) * 4
                buf[dst:dst + rw * 4] = px[src:src + rw * 4]
    sheet.pixels.foreach_set(buf)
    out = os.path.join(outdir, f"{tag}_sheet.png")
    sheet.filepath_raw = out
    sheet.file_format = "PNG"
    sheet.save()
    print(f"SHEET {out}（{len(states)} 状态 × {len(views)} 视角，行=视角 列=状态）")
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
