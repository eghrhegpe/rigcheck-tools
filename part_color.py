"""part_color.py — 逐件纯色渲染：焊 0.1mm 后按连通块给每件纯色，正交渲几个视角。

    blender -b --factory-startup -P _rigcheck\part_color.py -- ^
        --in 朝武芳乃\朝武芳乃-v2.obj --outdir D:\...\reports\honami --tag v2parts ^
        [--views front,q34,right,back] [--res 700x900] [--weld 0.0001]

为什么：seam_slip 只给 mm 数字（第五条接缝检测），数字看不出哪块件脱离主体。
连通件逐件纯色后，跑动/摆姿时若某件颜色与邻件缝张开 = 跨件错位现形，件归属一目了然。
配合 part_peek 的件清单：part_peek 出「哪件可疑」，本脚本出「可疑件长什么样、在身体哪个部位」。

配色法：每件一个 HSL 均匀分布的色相（按件顶点数排序，大件先挑），亮度按件序号微调保证相邻件可区分。
件边界靠颜色差看，不靠描边（Workbench object outline 关掉，避免描边盖住颜色缝）。
"""
import bpy
import colorsys
import os
import sys

from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obj_facing  # noqa: E402  朝向判据（别再硬编码「正面朝 +X」，混元件朝 ±Z）


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"in": None, "outdir": None, "tag": "parts", "views": "front,q34,right,back",
         "res": "700x900", "weld": 0.0001, "max_parts": 64, "meta": False}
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
        elif k == "--max-parts":
            a["max_parts"] = int(argv[i + 1]); i += 2
        elif k == "--meta":
            a["meta"] = True; i += 1
        else:
            raise SystemExit("unknown arg: %s" % k)
    if not a["in"] or not a["outdir"]:
        raise SystemExit("need --in and --outdir")
    return a


def import_obj(path):
    bpy.ops.wm.obj_import(filepath=path)
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def mesh_bbox(objs):
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objs:
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i]); hi[i] = max(hi[i], w[i])
    return lo, hi


def assign_part_colors(obj, weld, max_parts):
    """焊接 → 按连通块分组 → 每块纯色 vertex color。返回 (件数, 每件顶点数列表)。"""
    me = obj.data
    # 1) 焊接（按距离合并）——不焊就是 929 个补丁，每补丁一色等于没信息
    if weld:
        bpy.context.view_layer.objects.active = obj
        m = obj.modifiers.new("weld", "WELD")
        m.merge_threshold = weld
        bpy.ops.object.modifier_apply(modifier=m.name)
        me = obj.data

    nv = len(me.vertices)
    # 2) 并查集按共享边合并（顶点连通分量）
    parent = list(range(nv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for poly in me.polygons:
        vs = poly.vertices
        base = vs[0]
        for v in vs[1:]:
            union(base, v)

    comp = {}
    for v in range(nv):
        r = find(v)
        comp.setdefault(r, []).append(v)

    # 3) 按件顶点数降序，超 max_parts 的小件合并成灰色（避免 900 个补丁各一色=噪声）
    groups = sorted(comp.values(), key=len, reverse=True)
    n_major = min(len(groups), max_parts)
    colors = [None] * n_major
    for i in range(n_major):
        h = (i * 0.6180339887) % 1.0   # 黄金分割配色，相邻件色相差最大
        l = 0.45 + 0.18 * ((i % 3) / 2.0)  # 亮度三档，进一步区分
        r, g, b = colorsys.hls_to_rgb(h, l, 0.55)
        colors[i] = (r, g, b)
    gray = (0.30, 0.30, 0.32)

    vcolor_attr = me.color_attributes.new("part_color", "FLOAT_COLOR", "POINT")
    part_sizes = []
    for gi, group in enumerate(groups):
        c = colors[gi] if gi < n_major else gray
        for v in group:
            vcolor_attr.data[v].color = (c[0], c[1], c[2], 1.0)
        if gi < n_major:
            part_sizes.append(len(group))

    me.update()
    return len(groups), part_sizes


def setup_and_render(a, objs):
    lo, hi = mesh_bbox(objs)
    center = (lo + hi) / 2.0
    size = hi - lo
    tall = max(size.z, size.x, size.y)

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "VERTEX"          # 关键：读 vertex color（我们逐件涂的色）
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.show_object_outline = False    # 描边会盖住颜色缝，关掉
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.10, 0.10, 0.12)
    scene.display.render_aa = "16"

    w, h = (int(x) for x in a["res"].split("x"))
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.image_settings.file_format = "PNG"

    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    dist = tall * 4.0
    aspect = w / max(1, h)

    # 正面轴按 obj_facing 几何判据自动定（Tripo +X / 混元 ±Z，docs/184）；判不出保留默认并 WARN
    _info = obj_facing.facing_from_scene()
    _views0 = {
        "front": (-1, 0, 0), "back": (1, 0, 0),
        "left": (0, 1, 0), "right": (0, -1, 0),
        "q34": (-0.75, -0.65, 0.10), "q34b": (0.75, -0.65, 0.10),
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
    objs = import_obj(os.path.abspath(a["in"]))
    total_parts, sizes = assign_part_colors(objs[0], a["weld"], a["max_parts"])
    print("PARTS total=%d (rendered top %d, %d small merged to gray)" %
          (total_parts, min(total_parts, a["max_parts"]), max(0, total_parts - a["max_parts"])))
    print("PARTS top sizes:", sizes[:16])
    # 142/E1e：--meta → 件数记录落 <outdir>/<tag>_meta.json。
    # 此前「有图无 JSON」：PNG 在盘但件数只 print 到 stdout，viewer F3 分件页无法图↔件对应。
    outdir = os.path.abspath(a["outdir"])
    if a["meta"]:
        import json as _json
        os.makedirs(outdir, exist_ok=True)
        meta = {"in": os.path.basename(a["in"]), "tag": a["tag"],
                "total_parts": total_parts, "top_sizes": sizes[:a["max_parts"]],
                "small_merged": max(0, total_parts - a["max_parts"]),
                "weld": a["weld"], "views": a["views"].split(","),
                "pngs": ["%s_%s.png" % (a["tag"], v) for v in a["views"].split(",")]}
        mp = os.path.join(outdir, "%s_meta.json" % a["tag"])
        with open(mp, "w", encoding="utf-8") as f:
            _json.dump(meta, f, ensure_ascii=False, indent=1)
        print("meta →", mp)
    setup_and_render(a, objs)


main()
