# -*- coding: utf-8 -*-
"""group_color.py — 把按壳清单切出的组 OBJ 逐组涂纯色，渲四视图（P6 目检件）。

    blender -b --factory-startup -P _rigcheck/group_color.py -- \
        --dir _rigcheck/.work/trials/t3_shells/fanai_私服 --outdir .../group_color \
        --tag fanai_groups [--views front,back,right,q34] [--res 1024x1024] [--facing +X]

为什么：壳清单的“组”是启发式标签，数字对不代表语义对。把 9 组各涂一色，
四视图里一眼能看出“body 里是不是还包着刘海/脸皮”“hair 是不是只有马尾”。
配色按组名固定，换资产也一致；不描边，避免盖住组缝。

朝向：默认按 +X（本件脸件质心 x≈+8.7cm，正面朝 +X）。`--facing -X` 时整体转 180°。
不再调 obj_facing 自动判——多对象场景里它对这件判成了 -X，front/back 会反。
"""
import colorsys
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import static_bbox as mesh_bbox  # noqa: E402

PALETTE = {
    "body": 0.00, "legs": 0.08, "hair": 0.15, "hand": 0.33,
    "acc": 0.50, "shoe": 0.58, "skirt": 0.72, "belt": 0.83, "face": 0.95,
}


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"dir": None, "outdir": None, "tag": "groups", "facing": "+X",
         "views": "front,back,right,q34", "res": "1024x1024"}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--dir":
            a["dir"] = argv[i + 1]; i += 2
        elif k == "--outdir":
            a["outdir"] = argv[i + 1]; i += 2
        elif k == "--tag":
            a["tag"] = argv[i + 1]; i += 2
        elif k == "--views":
            a["views"] = argv[i + 1]; i += 2
        elif k == "--res":
            a["res"] = argv[i + 1]; i += 2
        elif k == "--facing":
            a["facing"] = argv[i + 1]; i += 2
        else:
            print("unknown arg: %s" % k, file=sys.stderr)
            raise SystemExit(2)
    if not a["dir"] or not a["outdir"]:
        print("need --dir and --outdir", file=sys.stderr)
        raise SystemExit(2)
    return a


def setup_scene(a):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "VERTEX"
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.show_object_outline = False
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.10, 0.10, 0.12)
    scene.display.render_aa = "16"
    w, h = (int(x) for x in a["res"].split("x"))
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.image_settings.file_format = "PNG"
    return scene, w / max(1, h)


def render(a, objs):
    scene, aspect = setup_scene(a)
    lo, hi = mesh_bbox(objs)
    center = (lo + hi) / 2.0
    tall = max(hi.z - lo.z, hi.x - lo.x, hi.y - lo.y)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    dist = tall * 4.0
    views = {"front": (-1, 0, 0), "back": (1, 0, 0),
             "left": (0, 1, 0), "right": (0, -1, 0),
             "q34": (-0.75, -0.65, 0.10), "q34b": (0.75, -0.65, 0.10)}
    if a["facing"].upper() == "-X":
        views = {k: tuple(-x for x in v) for k, v in views.items()}
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    os.makedirs(os.path.abspath(a["outdir"]), exist_ok=True)
    for name in a["views"].split(","):
        name = name.strip()
        if name not in views:
            continue
        forward = Vector(views[name]).normalized()
        cam.location = Vector(center) - forward * dist
        cam.rotation_euler = forward.to_track_quat("-Z", "Y").to_euler()
        rot = cam.rotation_euler.to_matrix()
        right = rot @ Vector((1, 0, 0)); up = rot @ Vector((0, 1, 0))
        hw = max(abs((c - Vector(center)).dot(right)) for c in corners) * 2.0
        hh = max(abs((c - Vector(center)).dot(up)) for c in corners) * 2.0
        cam_data.ortho_scale = max(hh, hw / aspect) * 1.08
        out = os.path.join(os.path.abspath(a["outdir"]), "%s_%s.png" % (a["tag"], name))
        scene.render.filepath = out
        bpy.ops.render.render(write_still=True)
        print("wrote", out)


def main():
    a = parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = []
    for fn in sorted(os.listdir(a["dir"])):
        if not fn.lower().endswith(".obj"):
            continue
        group = os.path.splitext(fn)[0]
        before = set(bpy.context.scene.objects)
        bpy.ops.wm.obj_import(filepath=os.path.join(a["dir"], fn))
        new = [o for o in bpy.context.scene.objects if o.type == "MESH" and o not in before]
        if not new:
            print(f"导入没有网格：{fn}", file=sys.stderr)
            raise SystemExit(2)
        for o in new:
            o.name = group
            me = o.data
            attr = me.color_attributes.new("part_color", "FLOAT_COLOR", "POINT")
            sat = 0.62 if group != "face" else 0.05
            r, g, b = colorsys.hsv_to_rgb(PALETTE.get(group, 0.0), sat, 0.92)
            for v in attr.data:
                v.color = (r, g, b, 1.0)
            me.color_attributes.active_color = attr
            objs.append(o)
    print("GROUPS " + ",".join(sorted({o.name for o in objs})) + " FACING " + a["facing"])
    render(a, objs)


if __name__ == "__main__":
    main()
