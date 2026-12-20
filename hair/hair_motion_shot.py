"""hair_motion_shot.py — 把"真的会动"渲染成一段视频（逐帧 workbench + ffmpeg）

    blender -b --factory-startup -P hair_motion_shot.py -- <spring.blend> \
        [--out <dir>] [--view side|front] [--fend 96] [--res 640x800] [--spring 1]

要带 spring 链的 blend（`hair_spring.py SAVE_BLEND=1` 出的 `*_spring.blend`），
否则渲染出来是刚性的死发——这正是要对比的东西。

动作（24fps，全 96 帧）：1–20 静止 settle（能看到重力垂落）→ 20–30 低头 45° →
30–46 保持 → 46–56 回正 → 56–68 侧摆 20° → 68–80 回正 → 80–96 保持。
"""
import tempfile
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import run_capture  # noqa: E402
import bpy


def arg(name, default=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else default
    return default


def main():
    src = sys.argv[sys.argv.index("--") + 1]
    outdir = arg("--out", os.path.join(tempfile.gettempdir(), "lian", "motion"))
    view = arg("--view", "side")
    fend = int(arg("--fend", "96"))
    res = arg("--res", "640x800")
    use_spring = arg("--spring", "1") == "1"
    os.makedirs(os.path.join(outdir, "frames"), exist_ok=True)

    if use_spring:
        import addon_utils
        addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=src)
    sc = bpy.context.scene
    sc.render.fps = 24
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    hair = bpy.data.objects["tripo_part_0"]

    if use_spring:
        sb = arm.data.vrm_addon_extension.spring_bone1
        if not len(sb.springs):
            print("MOTION_FAIL blend 里没有 spring 链（先 hair_spring.py SAVE_BLEND=1）")
            return 2
        sb.enable_animation = True
        print("MOTION spring joints=%d" % sum(len(s.joints) for s in sb.springs))

    # 关键帧：低头 45 / 回正 / 侧摆 20 / 回正
    # 注意：角色朝 -Y，Head 局部 +X 旋转是「抬头」，低头必须取 -45（2026-12-11 修正）
    hp = arm.pose.bones["Head"]
    hp.rotation_mode = "XYZ"
    keys = [(1, 0, 0), (20, 0, 0), (30, -45, 0), (46, -45, 0),
            (56, 0, 0), (68, 0, 20), (80, 0, 0), (fend, 0, 0)]
    for f, ax, az in keys:
        hp.rotation_euler[0] = math.radians(ax)
        hp.rotation_euler[2] = math.radians(az)
        hp.keyframe_insert("rotation_euler", index=0, frame=f)
        hp.keyframe_insert("rotation_euler", index=2, frame=f)

    # 只留发件 + 上衣/领 + 头壳
    keep = ("tripo_part_0", "tripo_part_4", "tripo_part_16", "tripo_part_3")
    for o in bpy.data.objects:
        if o.type == "MESH" and not o.name.startswith(keep):
            o.hide_render = True
    hair.color = (0.90, 0.89, 0.87, 1)
    for nm, col in (("tripo_part_4", (0.62, 0.74, 0.88)), ("tripo_part_16", (0.72, 0.82, 0.94)),
                    ("tripo_part_3", (0.86, 0.84, 0.82))):
        if nm in bpy.data.objects:
            bpy.data.objects[nm].color = (*col, 1)

    MAT = os.environ.get("MAT", "0") not in ("0", "false", "off")
    if MAT:
        # 带材质/贴图渲染：workbench 的背面色会把「开放边界的轮廓」放大成尖刺，
        # 判「边界到底看不看得见」必须在真实材质下看（2026-12-11）
        for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                sc.render.engine = e
                break
            except TypeError:
                continue
        world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
        sc.world = world
        world.use_nodes = True
        bg = world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs[0].default_value = (0.92, 0.93, 0.95, 1)
            bg.inputs[1].default_value = 0.55
        sun_d = bpy.data.lights.new("Msun", type="SUN")
        sun_d.energy = 1.6
        sun = bpy.data.objects.new("Msun", sun_d)
        sun.rotation_euler = (math.radians(55), 0, math.radians(25))
        sc.collection.objects.link(sun)
        sc.render.film_transparent = False
        try:
            sc.eevee.taa_render_samples = int(os.environ.get("MAT_SAMPLES", "8"))
        except (ValueError, TypeError, AttributeError):
            pass      # MAT_SAMPLES 写错或是 EEVEE 版本没这个属性：用默认采样数渲，不中断
        sc.view_settings.view_transform = "AgX" if "AgX" in [v.name for v in sc.view_settings.bl_rna.properties["view_transform"].enum_items] else sc.view_settings.view_transform
    else:
        sc.render.engine = "BLENDER_WORKBENCH"
    if not os.environ.get("MAT"):
        sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.97, 0.97, 0.98)
    sc.display.shading.color_type = "OBJECT"
    sc.render.image_settings.file_format = "PNG"
    w, h = (int(x) for x in res.lower().split("x"))
    sc.render.resolution_x, sc.render.resolution_y = w, h
    sc.render.resolution_percentage = 100

    cam_data = bpy.data.cameras.new("Mcam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("Mcam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cz = 0.78
    cam_data.ortho_scale = 0.50
    if view == "side":
        cam.location = (1.6, 0.0, cz)
        cam.rotation_euler = (math.pi / 2, 0, math.pi / 2)
    else:
        cam.location = (1.15, -1.15, cz)
        cam.rotation_euler = (math.pi / 2, 0, math.pi / 4)

    for f in range(1, fend + 1):
        sc.frame_set(f)
        sc.render.filepath = os.path.join(outdir, "frames", "f%04d.png" % f)
        bpy.ops.render.render(write_still=True)
        if f % 24 == 0:
            print("MOTION frame %d/%d" % (f, fend))

    mp4 = os.path.join(outdir, "hair_%s.mp4" % view)
    r_mp4 = run_capture(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "24",
                 "-i", os.path.join(outdir, "frames", "f%04d.png"),
                 "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                 mp4], inherit=True)
    if r_mp4.returncode != 0:
        print("MOTION_FAIL mp4 encode rc=%d" % r_mp4.returncode)
        return 1
    gif = os.path.join(outdir, "hair_%s.gif" % view)
    r_gif = run_capture(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "24",
                 "-i", os.path.join(outdir, "frames", "f%04d.png"),
                 "-vf", "scale=360:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse",
                 gif], inherit=True)
    if r_gif.returncode != 0:
        print("MOTION_FAIL gif encode rc=%d" % r_gif.returncode)
        return 1
    print("MOTION_OUT", mp4, gif)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
