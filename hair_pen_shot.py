"""hair_pen_shot.py — 穿插取证图：把"发丝扎进躯干"画成能一眼看懂的尺寸图

    blender -b --factory-startup -P hair_pen_shot.py -- <blend> [--hair tripo_part_0]
        [--torso tripo_part_4] [--pose Head:45X] [--min-mm 8] [--out <dir>]

为什么要有这个：热力图和数字表回答"多少顶点"，回答不了"扎在哪、扎多深"。
这里把每个穿透顶点放一颗红球（深度越大球越大），再从最深点画一条标尺到躯干外表面，
底部 caption 直接写"穿点 N 个 / 最深 X.X mm / 上胸 y0.65-0.69"——像裁缝报腰围那样一句话说清。

注意口径：本图量的是**刚性摆姿**（骨骼摆好、无弹簧）。弹簧模拟后的网格数是另一把尺
（`spring_node/penetrate.mjs`），两者数值接近但不等，caption 里分开写。
"""
import math
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hair_cross import penetration_multi  # noqa: E402


def arg(name, default=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else default
    return default


def pose_arm(spec):
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
              key=lambda a: len([c for c in a.children if c.type == "MESH"]))
    for item in spec.split(","):
        name, rot = item.split(":")
        ang, axis = float(rot[:-1]), rot[-1]
        pb = arm.pose.bones[name]
        pb.rotation_mode = "XYZ"
        pb.rotation_euler[{"X": 0, "Y": 1, "Z": 2}[axis]] = math.radians(ang)
    bpy.context.view_layer.update()
    return arm


def colorize(obj, rgb, alpha=1.0):
    obj.color = (rgb[0], rgb[1], rgb[2], alpha)
    for slot in obj.material_slots:
        if slot.material:
            slot.material.diffuse_color = (rgb[0], rgb[1], rgb[2], alpha)


def make_marker(radius):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6, radius=radius,
                                         location=(0, 0, 0))
    return bpy.context.object


def run_spring(arm, settle, hold):
    """Blender 侧真物理：开 spring_bone1.enable_animation，用 frame_set 推进。

    以前 blend 里 SPRINGS=0（链只注进 .vrm），所以永远量的是刚性；
    要量物理必须先跑 hair_spring.py SAVE_BLEND=1 出带链的 blend。
    """
    sb = arm.data.vrm_addon_extension.spring_bone1
    if not len(sb.springs):
        print("PENSHOT_FAIL blend 里没有 spring 链（先跑 hair_spring.py SAVE_BLEND=1）")
        return False
    sb.enable_animation = True
    sc = bpy.context.scene
    for f in range(1, settle + 1):      # 先让重力把发梢垂下来
        sc.frame_set(f)
    return True


def settle_frames(settle, hold):
    sc = bpy.context.scene
    for f in range(settle + 1, settle + hold + 1):
        sc.frame_set(f)


def main():
    src = sys.argv[sys.argv.index("--") + 1]
    hair_name = arg("--hair", "tripo_part_0")
    torso_name = arg("--torso", "tripo_part_4")
    pose = arg("--pose", "Head:45X")
    min_mm = float(arg("--min-mm", "8"))
    outdir = arg("--out", "/tmp/lian/pen_shot")
    os.makedirs(outdir, exist_ok=True)

    spring_settle = int(arg("--spring", "0"))
    if spring_settle:
        import addon_utils
        addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=src)
    hair = bpy.data.objects[hair_name]
    torso = [o for o in bpy.data.objects if o.type == "MESH" and o.name == torso_name]
    mode = "刚性摆姿（无弹簧）"
    if spring_settle:
        arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
        if not run_spring(arm, spring_settle, 0):
            return 2
        pose_arm(pose)
        settle_frames(spring_settle, 60)
        mode = "VRM 弹簧物理（静止 %d 帧 + 摆姿后 60 帧）" % spring_settle
    else:
        pose_arm(pose)
    r = penetration_multi(hair, "", torso, min_w=0.05, posed=True)
    if r is None:
        print("PENSHOT_FAIL 没有穿透读数")
        return 2
    inside = r["inside"]
    depth = r["depth"]
    verts_w = r["verts_w"]
    marks = sorted([i for i in inside if depth.get(i, 0) >= min_mm], key=lambda i: -depth[i])
    print("PENSHOT pose=%s mode=%s inside=%d 标出(>=%.0fmm)=%d 最深=%.2fmm"
          % (pose, mode, len(inside), min_mm, len(marks), max(depth.values()) if depth else 0))

    sc = bpy.context.scene
    # 只留发件、躯干、标记球
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name not in (hair.name, torso_name):
            o.hide_render = True
    colorize(hair, (0.93, 0.92, 0.90))
    colorize(torso[0], (0.55, 0.68, 0.82), 1.0)
    # 躯干画成线框（X 光）：穿点本来就在壳**里面**，实心渲染会把红球全挡住
    torso[0].display_type = "WIRE"

    proto = make_marker(1.0)
    proto.data.materials.clear()
    proto.hide_render = True
    base_r = 0.0045
    for i in marks:
        d = depth[i]
        s = base_r * (1.0 + min(d, 60.0) / 25.0)
        ob = bpy.data.objects.new("mark_%d" % i, proto.data)
        sc.collection.objects.link(ob)
        ob.location = verts_w[i]
        ob.scale = (s, s, s)
        colorize(ob, (0.90, 0.10, 0.10))
        ob.hide_render = False

    # 标尺：最深点 → 该点沿 -穿透方向到躯干表面（用最近点近似，竖直朝下画到躯干下缘更直观）
    if marks:
        deep_i = marks[0]
        dp = verts_w[deep_i]
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0016, depth=1.0, location=(0, 0, 0))
        rod = bpy.context.object
        rod.name = "ruler"
        rod.scale = (1, 1, 0.001)  # 占位，下面按长度重设
        length = depth[deep_i] / 1000.0
        rod.scale = (1, 1, length)
        rod.location = (dp.x, dp.y - 0.028, dp.z - length / 2.0)
        colorize(rod, (0.95, 0.62, 0.05))
        rod.hide_render = False

    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.display.shading.cavity_type = "BOTH"
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.97, 0.97, 0.98)
    sc.display.shading.color_type = "OBJECT"
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_x, sc.render.resolution_y = 720, 900
    sc.render.film_transparent = False
    sc.render.image_settings.color_mode = "RGBA"

    cam_data = bpy.data.cameras.new("Pcam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("Pcam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam

    # 取景：发件下半 + 上胸（z 0.58..0.95），以穿点密集区为中心
    zlo, zhi = 0.58, 0.95
    cz = (zlo + zhi) / 2.0
    cam_data.ortho_scale = (zhi - zlo) * 1.12
    # 两遍渲染再合成：实体图（好看）+ 标记图（穿透可见）。
    # 单遍做不到——穿透点在壳**里面**，实体渲染必然被挡，只能做 X 光叠加。
    mark_objs = [o for o in bpy.data.objects if o.name.startswith("mark_") or o.name == "ruler"]
    solids = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.startswith("mark_")
              and o.name not in ("ruler", "Sphere")]
    shots = []
    # 该模型面朝 +X（实测：相机在 +X 看到五官），故 front 取 +X
    for view, loc, rot in (("front", (2.0, 0.0, cz), (math.pi / 2, 0, math.pi / 2)),
                           ("side", (0.0, 2.0, cz), (math.pi / 2, 0, math.pi)),
                           ("back", (-2.0, 0.0, cz), (math.pi / 2, 0, -math.pi / 2))):
        cam.location = loc
        cam.rotation_euler = rot
        sc.render.film_transparent = False
        for o in mark_objs:
            o.hide_render = True
        fp = os.path.join(outdir, "pen_%s.png" % view)
        sc.render.filepath = fp
        bpy.ops.render.render(write_still=True)
        shots.append(fp)
        sc.render.film_transparent = True
        for o in solids:
            o.hide_render = True
        for o in mark_objs:
            o.hide_render = False
        mp = os.path.join(outdir, "pen_marks_%s.png" % view)
        sc.render.filepath = mp
        bpy.ops.render.render(write_still=True)
        for o in solids:
            o.hide_render = False
        print("SHOT", fp, mp)

    # 拼表 + caption
    import subprocess
    helper = os.path.join(HERE, "make_pen_sheet.py")
    rc = subprocess.call(["python3", helper, outdir, pose, str(len(inside)),
                          "%.1f" % (max(depth.values()) if depth else 0), "%.0f" % min_mm, mode])
    print("SHEET_RC", rc)
    return 0

    try:
        from PIL import Image, ImageDraw, ImageFont
        font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
        f_big = ImageFont.truetype(font, 26)
        f_small = ImageFont.truetype(font, 19)
        ims = [Image.open(p).convert("RGB") for p in shots]
        w, h = ims[0].size
        cap = 118
        sheet = Image.new("RGB", (w * len(ims), h + cap), (250, 250, 252))
        for k, im in enumerate(ims):
            sheet.paste(im, (k * w, 0))
        d = ImageDraw.Draw(sheet)
        d.line([(0, h + 1), (sheet.width, h + 1)], fill=(200, 200, 205), width=2)
        head = ("低头 %s · 发丝扎进躯干：%d 个顶点，最深 %.1f mm"
                % (pose.replace("Head:", "").replace("X", "°"), len(inside),
                   max(depth.values()) if depth else 0))
        sub = ("红球=穿透点（球越大越深，仅标 ≥%.0fmm）；黄尺=最深点 %.1fmm  Depth；"
               "灰=发件，浅蓝=上衣+手袖" % (min_mm, max(depth.values()) if depth else 0))
        sub2 = "口径：刚性摆姿（无弹簧）；弹簧模拟后的网格数为另一把尺，见 ADR 二十.177"
        d.text((18, h + 12), head, font=f_big, fill=(28, 28, 32))
        d.text((18, h + 50), sub, font=f_small, fill=(70, 70, 78))
        d.text((18, h + 78), sub2, font=f_small, fill=(120, 120, 130))
        out = os.path.join(outdir, "pen_sheet.png")
        sheet.save(out)
        print("SHEET", out)
    except Exception as e:
        print("SHEET_FAIL", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
