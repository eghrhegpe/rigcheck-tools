"""把一个 OBJ/GLB 网格导进来，正交渲几个视角，用来肉眼判「智能网格」质量。

用法（cwd 在资产根目录）：
  blender -b --factory-startup -P _rigcheck\mesh_render.py -- ^
      --in 朝武芳乃\朝武芳乃-v1.obj --outdir D:\...\reports\honami --tag v1 ^
      [--views front,right,back,left] [--res 800x1000] [--weld 0.0001] [--flat]

--weld 0.0001 会在渲染前做一次「按距离合并」，用来对比焊前/焊后。
--outdir 必须是绝对路径（相对路径会落到 Blender 的 cwd）。
"""
import bpy
import os
import sys

from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obj_facing  # noqa: E402  朝向判据（别再硬编码「正面朝 +X」，混元件朝 ±Z）


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"in": None, "outdir": None, "tag": "mesh", "views": "front,right,back",
         "res": "800x1000", "weld": None, "flat": False, "box": None}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--in":
            a["in"] = argv[i + 1]; i += 2
        elif k == "--outdir":
            a["outdir"] = argv[i + 1]; i += 2
        elif k == "--tag":
            a["tag"] = argv[i + 1]; i += 2
        elif k == "--views":
            a["views"] = argv[i + 1]; i += 2
        elif k == "--res":
            a["res"] = argv[i + 1]; i += 2
        elif k == "--weld":
            a["weld"] = float(argv[i + 1]); i += 2
        elif k == "--flat":
            a["flat"] = True; i += 1
        elif k == "--box":
            a["box"] = [float(x) for x in argv[i + 1].split(",")]; i += 2
        else:
            raise SystemExit("unknown arg: %s" % k)
    if not a["in"] or not a["outdir"]:
        raise SystemExit("need --in and --outdir")
    return a


def import_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise SystemExit("unsupported: %s" % ext)


def mesh_bbox(objs):
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objs:
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
    return lo, hi


def main():
    a = parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import_any(os.path.abspath(a["in"]))
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]

    if a["weld"]:
        for ob in objs:
            bpy.context.view_layer.objects.active = ob
            m = ob.modifiers.new("weld", "WELD")
            m.merge_threshold = a["weld"]
            bpy.ops.object.modifier_apply(modifier=m.name)
            me = ob.data
            me.polygons.foreach_set("use_smooth", [not a["flat"]] * len(me.polygons))
            me.update()

    if not a["flat"]:
        for ob in objs:
            me = ob.data
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            me.update()

    lo, hi = mesh_bbox(objs)
    if a["box"]:
        b = a["box"]  # x0,x1,y0,y1,z0,z1
        lo = Vector((b[0], b[2], b[4]))
        hi = Vector((b[1], b[3], b[5]))
    center = (lo + hi) / 2.0
    size = hi - lo
    tall = max(size.z, size.x, size.y)
    print("bbox lo=%s hi=%s size=%s" % (tuple(round(v, 4) for v in lo),
                                        tuple(round(v, 4) for v in hi),
                                        tuple(round(v, 4) for v in size)))

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = (0.80, 0.80, 0.82)
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.curvature_ridge_factor = 1.2
    sh.curvature_valley_factor = 1.2
    sh.show_object_outline = False
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.13, 0.13, 0.15)
    scene.display.render_aa = "16"

    w, h = (int(x) for x in a["res"].split("x"))
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    dist = tall * 4.0
    aspect = w / max(1, h)

    # 视角方向：从相机指向模型的单位向量。正面轴按 obj_facing 几何判据自动定，
    # 不再写死「OBJ 正面朝 +X」——Tripo 实测 +X、混元 3.x 实测 ±Z（docs/184）。
    # 判不出/低置信 → 保留默认 +X 视角并打印 WARN（宁可提示「可能背面」，不静默出错图）。
    _info = obj_facing.facing_from_scene()
    _views0 = {
        "front": (-1, 0, 0),
        "back": (1, 0, 0),
        "left": (0, 1, 0),
        "right": (0, -1, 0),
        "q34": (-0.75, -0.65, 0.10),
        "q34b": (0.75, -0.65, 0.10),
        "top": (0, 0.001, 1),
    }
    views, note = obj_facing.view_rot_for_facing(_info, _views0)
    print("FACING " + note)
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]

    os.makedirs(os.path.abspath(a["outdir"]), exist_ok=True)
    for name in a["views"].split(","):
        name = name.strip()
        if name not in views:
            continue
        forward = Vector(views[name]).normalized()      # 相机 → 模型
        cam.location = Vector(center) - forward * dist
        cam.rotation_euler = forward.to_track_quat("-Z", "Y").to_euler()
        rot = cam.rotation_euler.to_matrix()
        right = rot @ Vector((1, 0, 0))
        up = rot @ Vector((0, 1, 0))
        hw = max(abs((c - Vector(center)).dot(right)) for c in corners) * 2.0
        hh = max(abs((c - Vector(center)).dot(up)) for c in corners) * 2.0
        cam_data.ortho_scale = max(hh, hw / aspect) * 1.08
        print("DBG view=%s hw=%.3f hh=%.3f aspect=%.2f scale=%.3f" % (name, hw, hh, aspect, cam_data.ortho_scale))
        out = os.path.join(os.path.abspath(a["outdir"]), "%s_%s.png" % (a["tag"], name))
        scene.render.filepath = out
        bpy.ops.render.render(write_still=True)
        print("wrote", out)


main()
