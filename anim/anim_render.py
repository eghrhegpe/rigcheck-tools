"""anim_render.py — 把 .blend/.glb 的某条动作渲成 MP4/PNG 序列（验证「GLB→视频成品」链路）

    blender -b asset.blend -P _rigcheck/anim_render.py -- \
        --action idle --start 1 --end 96 --fps 24 \
        --outdir _rigcheck/reports/anim_video --tag congyu_idle \
        [--axis +X|-X|+Y|-Y] [--face front|back]

正面轴默认**按骨架脚趾骨自动判**（`facing.detect_facing`，与 pose_render/shot_turnaround
同源），`--axis` 只作显式覆盖。R38-F56 前这里默认硬编码 +Y：脸朝 ±X 的资产不带 --axis
直接跑，相机在 +Y 侧 → 从侧方拍「正面」，画面没有任何报错。

用途：动画探针给的是跨帧 mm 数字，视频给的是「能不能当成品看」。本脚本只把动作
逐帧渲出来拼成视频，不判质量（质量判据见 *_anim.json 的 max_mm/over）。
输出：MP4（H.264，Blender 自带 FFMPEG，不依赖系统 ffmpeg）+ 同名 PNG 序列。
EEVEE 带材质、正交相机按联合包围盒取景、白底——与 shot_turnaround.py 同口径。
"""
import os
import sys
from math import radians

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

from mathutils import Vector

from tools.viewer import render_common as RC  # noqa: E402  出图/相机唯一实现（T2b）
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from riglib import pick_armature, mesh_children, bind_action, clear_pose  # noqa: E402
from tools.geometry.facing import resolve_front, front_cam_offset, front_ortho_width  # noqa: E402




def setup_camera(scene, meshes, arm, o):
    """正交相机按联合包围盒取景（含动作位移后的包围盒留余量）。

    正面轴与布光都跟骨架朝向走（`--axis` 仅作显式覆盖），不再按 +Y 写死。
    """
    from tools.viewer.render_common import create_ortho_cam
    # 复用场景里已有相机，但**必须满足 create_ortho_cam 的约束**（类型 CAMERA + 正交）：
    # 若被别的流程塞了一个透视相机/非相机对象，get 到它照出来的不是正交图，直接重建。
    cam = bpy.data.objects.get("anim_cam")
    if cam is None or cam.type != "CAMERA" or cam.data.type != "ORTHO":
        cam, _ = create_ortho_cam(scene, "anim_cam")
    if cam.name not in scene.collection.objects:
        scene.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    scene.camera = cam

    pts = []
    for m in meshes:
        for corner in m.bound_box:
            pts.append(m.matrix_world @ Vector(corner))
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2
    size = (hi - lo)
    span = max(size.x, size.y, size.z)

    # 用 to_track_quat 让相机自动朝向 center（手算 rotation_euler 极易翻）。
    # 正面轴：--axis 显式覆盖 → 骨架脚趾骨自动判（与 pose_render/shot_turnaround 同源）
    # → 交付基准 +Y 兜底。R38-F56 前这里是 `axis = o.get('axis', 'Y')` 硬编码：脸朝 ±X
    # 的资产不带 --axis 直接跑，相机在 +Y 侧，等于从侧方拍「正面」且不报错。
    dist = span * 3.0
    front, fsrc, why = resolve_front(arm, o.get("axis"))
    back = o.get("face", "front") == "back"
    cam_loc = center + Vector(front_cam_offset(front, dist, back))
    cam.location = cam_loc
    cam.rotation_euler = (center - cam_loc).to_track_quat("-Z", "Y").to_euler()
    # 横向取景按「垂直于视线的水平轴」算：脸朝 ±X 时画面横轴是 Y，仍用 size.x 会裁掉肩宽。
    cam.data.ortho_scale = max(front_ortho_width(size, front), size.z) * 1.2
    print(f"CAM front={front} source={fsrc} face={'back' if back else 'front'} "
          f"loc=({cam_loc.x:.2f},{cam_loc.y:.2f},{cam_loc.z:.2f}) ortho={cam.data.ortho_scale:.2f}"
          + (f"  ⚠ {why}" if why else ""))

    # 三点布光 + 亮白世界背景（此前无布光 → 发灰像塑料人偶）
    world = scene.world or bpy.data.worlds.new("anim_bg")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.85, 0.85, 0.85, 1)
        bg.inputs[1].default_value = 1.0

    # 主光（key）从正面上方打：位置跟着 front 走（原先写死在 +Y，脸朝 ±X 的件等于侧光）
    key_data = bpy.data.lights.new("anim_key", "SUN")
    key_data.energy = 4.0
    key_data.angle = radians(30)
    key = bpy.data.objects.new("anim_key", key_data)
    scene.collection.objects.link(key)
    key_loc = center + Vector((front[0] * span * 1.5, front[1] * span * 1.5, span * 1.5))
    key.location = key_loc
    key.rotation_euler = (center - key_loc).to_track_quat("-Z", "Y").to_euler()

    # 补光（fill）从背面偏一侧补阴影面（side = 解剖左手，与 facing 同定义）
    fill_data = bpy.data.lights.new("anim_fill", "AREA")
    fill_data.energy = 150
    fill_data.size = 2.0
    fill = bpy.data.objects.new("anim_fill", fill_data)
    scene.collection.objects.link(fill)
    side = (-front[1], front[0])
    fill_loc = center + Vector((-front[0] * 1.2 + side[0] * 1.0,
                                -front[1] * 1.2 + side[1] * 1.0, 0.3))
    fill.location = fill_loc
    fill.rotation_euler = (center - fill_loc).to_track_quat("-Z", "Y").to_euler()

    return cam


def _guard_pngs(png_dir, frames):
    """序列抽帧守门：首/中/尾只判「有没有东西」（docs/1167 §4）。"""
    from tools.viewer.shotlib import assert_sequence_samples
    picks = [os.path.join(png_dir, "f%04d.png" % f) for f in frames]
    picks = [p for p in picks if os.path.isfile(p)]
    if picks:
        assert_sequence_samples(picks)
    return len(picks)


def main():
    o = opts()
    outdir = o["outdir"]
    tag = o.get("tag", "anim")
    os.makedirs(outdir, exist_ok=True)

    scene = bpy.context.scene
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)

    act = bpy.data.actions.get(o["action"])
    if act is None:
        print(f"NO_ACTION {o['action']}  have={[a.name for a in bpy.data.actions]}")
        return 2
    ad, slot = bind_action(arm, act)
    # slot 名不匹配当前骨架（retarget 源骨架名残留，如 OBMatsuri_Rig）→ 复制 action 改 slot
    # identifier 再绑，否则单 slot 兜底因「已绑到别的对象」被拒，画面不动。
    # 注：slot 是 action 上的 identifier，不匹配说明 action 是给别的骨架写的，remap 后才能驱动本骨架。
    want = f"OB{arm.name}"
    if slot is None or getattr(slot, "identifier", "") != want:
        print(f"SLOT_MISMATCH slot={getattr(slot,'identifier',None)} want={want} -> remap")
        act2 = act.copy()
        for s in getattr(act2, "slots", []):
            if getattr(s, "identifier", "") != want:
                s.identifier = want
        ad, slot = bind_action(arm, act2)
        print(f"SLOT_REMAP slot={getattr(slot,'identifier',None)}")
    if slot is None:
        print(f"WARN: no matching slot for {arm.name}, action may not drive rig")
    act_name_final = ad.action.name

    start = int(o.get("start", 1))
    end = int(o.get("end", 96))
    fps = int(o.get("fps", 24))
    scene.frame_start = start
    scene.frame_end = end
    scene.render.fps = fps

    # 白底 + EEVEE 带材质（布光/背景已在 setup_camera 里设）
    scene.render.engine = "BLENDER_EEVEE"

    setup_camera(scene, meshes, arm, o)
    size = int(o.get("size", 768))
    scene.render.resolution_x = size
    scene.render.resolution_y = size

    png_dir = os.path.abspath(os.path.join(outdir, tag + "_frames"))
    os.makedirs(png_dir, exist_ok=True)
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.join(png_dir, "f")
    # --frames 1,30,60,90 只渲指定帧（观感验证）；默认渲整个 range
    frames_opt = o.get("frames")
    if frames_opt:
        want_frames = [int(x) for x in frames_opt.split(",") if x.strip()]
        for f in want_frames:
            scene.frame_set(f)
            RC.render_to(scene, os.path.join(png_dir, f"f{f:04d}"), guard=False)
        # 还原回 range 起点，避免后续 MP4 从中间开始
        scene.frame_set(start)
        _guard_pngs(png_dir, [want_frames[0], want_frames[len(want_frames) // 2], want_frames[-1]])
        print(f"PNGS {png_dir} frames={want_frames}")
    else:
        bpy.ops.render.render(animation=True)
        _guard_pngs(png_dir, [start, (start + end) // 2, end])
        print(f"PNGS {png_dir}")

    # MP4（可选，--mp4 1）：Blender 5.2 的 image_format 枚举已去掉 FFMPEG，
    # 只有当环境仍支持时才直接渲视频；否则由调用方拿 PNG 序列去拼。
    fmt_items = {i.identifier for i in scene.render.image_settings.bl_rna.properties["file_format"].enum_items}
    if o.get("mp4") and "FFMPEG" in fmt_items:
        mp4 = os.path.abspath(os.path.join(outdir, f"{tag}.mp4"))
        scene.render.image_settings.file_format = "FFMPEG"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.constant_rate_factor = "MEDIUM"
        scene.render.ffmpeg.audio_codec = "NONE"
        scene.render.filepath = mp4
        bpy.ops.render.render(animation=True)
        print(f"VIDEO {mp4}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
