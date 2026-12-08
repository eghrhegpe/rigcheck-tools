"""turntable_render.py — 模型静止（rest pose）+ 相机绕圈，出转台展示视频

    blender -b asset.blend -P _rigcheck/turntable_render.py -- \
        --outdir _rigcheck/reports/anim_video --tag fangnai_turntable --frames 96

用途：展示「模型本身长什么样」，零形变风险。相机绕联合包围盒中心水平转一圈，
正交投影取景（不透视变形）。清空所有动作/NLA 回 rest pose，只转相机。
输出 PNG 序列（外接 ffmpeg 拼 MP4/GIF，同 anim_render.py 后处理）。
"""
import os
import sys

import bpy
import numpy as np

from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from riglib import pick_armature, mesh_children, clear_pose  # noqa: E402




def setup_scene(scene, meshes, o):
    """清动画回 rest pose + 亮白背景 + 三点布光 + 返回包围盒中心与尺寸。"""
    arm = pick_armature()
    if arm is not None:
        clear_pose(arm)
        for obj in bpy.data.objects:
            ad = obj.animation_data
            if ad:
                try:
                    ad.action_slot = None
                except Exception:
                    pass
                ad.action = None
                for t in list(ad.nla_tracks):
                    ad.nla_tracks.remove(t)
    scene.frame_set(1)

    pts = []
    for m in meshes:
        for corner in m.bound_box:
            pts.append(m.matrix_world @ Vector(corner))
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2
    size = hi - lo

    world = bpy.data.worlds.new("tt_bg")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.85, 0.85, 0.85, 1)
        bg.inputs[1].default_value = 1.0

    key_data = bpy.data.lights.new("tt_key", "SUN")
    key_data.energy = 4.0
    key_data.angle = np.radians(30)
    key = bpy.data.objects.new("tt_key", key_data)
    scene.collection.objects.link(key)
    key.rotation_euler = (np.radians(60), 0, np.radians(-15))

    fill_data = bpy.data.lights.new("tt_fill", "AREA")
    fill_data.energy = 150
    fill_data.size = 2.0
    fill = bpy.data.objects.new("tt_fill", fill_data)
    scene.collection.objects.link(fill)
    fill.location = center + Vector((-1.0, -1.0, 0.3))
    fill.rotation_euler = (center - fill.location).to_track_quat("-Z", "Y").to_euler()

    return center, size


def main():
    o = opts()
    outdir = o["outdir"]
    tag = o.get("tag", "turntable")
    n_frames = int(o.get("frames", 96))
    fps = int(o.get("fps", 24))
    os.makedirs(outdir, exist_ok=True)

    scene = bpy.context.scene
    arm = pick_armature()
    meshes = mesh_children(arm)
    if not meshes:
        print("NO_MESH")
        return 2

    center, size = setup_scene(scene, meshes, o)

    cam_data = bpy.data.cameras.new("tt_cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = max(size.x, size.z) * 1.2
    cam = bpy.data.objects.new("tt_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = int(o.get("size", 768))
    scene.render.resolution_y = int(o.get("size", 768))
    scene.render.image_settings.file_format = "PNG"

    png_dir = os.path.abspath(os.path.join(outdir, tag + "_frames"))
    os.makedirs(png_dir, exist_ok=True)

    # 相机绕中心水平转一整圈
    radius = max(size.x, size.y, size.z) * 3.0
    for i in range(n_frames):
        angle = 2 * np.pi * i / n_frames
        offset = Vector((radius * np.sin(angle), radius * np.cos(angle), 0.0))
        cam.location = center + offset
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.frame_set(1)
        scene.render.filepath = os.path.join(png_dir, f"f{i + 1:04d}")
        bpy.ops.render.render(write_still=True)

    # 序列抽帧守门（docs/1167 §4 序列组）：只判有没有东西，不判构图（绕圈贴边正常）
    from shot_util import assert_sequence_samples
    picks = [os.path.join(png_dir, "f%04d.png" % i)
             for i in (1, max(1, n_frames // 2), n_frames)]
    picks = [p for p in picks if os.path.isfile(p)]
    if picks:
        assert_sequence_samples(picks)
    print(f"TT_PNGS {png_dir} frames={n_frames} guarded={len(picks)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
