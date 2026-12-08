# -*- coding: utf-8 -*-
"""preview_parts.py — 分件/拆除预览：按对象或按连通壳涂色，正交渲多视图。

    blender -b x.blend --python-exit-code 2 -P _rigcheck/preview_parts.py -- \
        --outdir DIR --tag name [--views front,back,q34] [--res 700x900]
        [--faceset hair958.json --hi "#ff3b30"]    # 拆除集高亮：其余灰
        [--views front,side,back --sheet]           # 单模型三视图 + 原生拼图（含水印）
        [--front -Y]                                # 朝向相反的资产（默认按上轴给 +Y）

单模型三视图是默认推荐：正/背很容易漏掉侧面的发量，拆件时最容易错的就是侧后。

三种着色来源（优先级从高到低）：
  1) --faceset：面集里的面涂 --hi 色，其余涂灰（看「要拆掉的到底是哪块」）；
  2) 多 mesh 对象：每个对象一色；
  3) 单 mesh：焊 0.1mm 后按顶点连通壳涂色（同 part_color 口径）。

机位：y-up 模型，手工构造相机基（-Z=forward, +Y=世界 Y, +X=Y×Z），
不用 to_track_quat('-Z','Y')——它会把 up 对到世界 +Z，y-up 模型整图转 90°。
"""
import argparse, colorsys, json, os, sys, time
import bpy
from mathutils import Matrix, Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import preview_geom
from mesh_topo import union_find
from riglib import static_bbox as mesh_bbox

# 上轴自动判：包围盒最长轴。z-up（Blender 常规导入）与 y-up（OBJ 空间）都覆盖。
def up_axis(objs):
    lo, hi = mesh_bbox(objs)
    d = hi - lo
    return ["X", "Y", "Z"][max(range(3), key=lambda i: d[i])]


SIDE_LABEL = {"front": "front（正）", "side": "side（侧）", "back": "back（背）", "q34": "q34（3/4）"}


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--views", default="front,back,q34")
    ap.add_argument("--res", default="700x900")
    ap.add_argument("--weld", type=float, default=1e-4)
    ap.add_argument("--max-parts", type=int, default=64)
    ap.add_argument("--faceset", default="")
    ap.add_argument("--hi", default="#ff3b30")
    ap.add_argument("--only-obj", default="", help="只渲这个对象（faceset 模式默认最大件）")
    ap.add_argument("--front", default="", help="模型正面方向：+Y/-Y/+X/-X（默认按上轴给 +Y）")
    ap.add_argument("--sheet", action="store_true", help="渲完自动拼一张带水印的三视图")
    ap.add_argument("--shell-def", default="face", choices=["face", "vertex"],
                    help="壳的连通定义：face=面-边连通（与 split_risk 同口径）；vertex=顶点合并（旧口径，会把只共一个顶点的两片焊成一壳）")
    ap.add_argument("--layout", default="auto", choices=["auto", "row", "2x2"],
                    help="auto：双视图排一行；三视图及以上 2×2（3 视图时第 4 格放数据卡）")
    ap.add_argument("--title", default="", help="拼图标题，缺省由资产名生成")
    return ap.parse_args(argv)


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 * 2.2 for i in (0, 2, 4))  # 近似线性


def paint_object(obj, rgba):
    me = obj.data
    attr = me.color_attributes.get("pv")
    if not attr:
        attr = me.color_attributes.new("pv", "FLOAT_COLOR", "POINT")
    for i in range(len(me.vertices)):
        attr.data[i].color = rgba
    me.update()


def paint_face_hi(obj, face_ids, hi_rgba, gray=(0.12, 0.12, 0.14, 1.0)):
    me = obj.data
    attr = me.color_attributes.get("pv") or me.color_attributes.new("pv", "FLOAT_COLOR", "POINT")
    hit = set(me.polygons[f].vertices[0] for f in face_ids if f < len(me.polygons))
    # 顶点落在高亮面的顶点上色（近似即可，预览用）
    for p in me.polygons:
        if p.index in face_ids:
            hit.update(p.vertices)
    for i in range(len(me.vertices)):
        attr.data[i].color = hi_rgba if i in hit else gray
    me.update()
    return len(hit)


def shells_paint(obj, weld, max_parts, shell_def="face", gray=(0.18, 0.18, 0.20, 1.0)):
    me = obj.data
    if weld:
        bpy.context.view_layer.objects.active = obj
        m = obj.modifiers.new("weld", "WELD"); m.merge_threshold = weld
        bpy.ops.object.modifier_apply(modifier=m.name)
        me = obj.data
    if shell_def == "vertex":
        find, union = union_find(len(me.vertices))
        for p in me.polygons:
            b = p.vertices[0]
            for v in p.vertices[1:]:
                union(b, v)
        comp = {}
        for v in range(len(me.vertices)):
            comp.setdefault(find(v), []).append(v)
        groups = sorted(comp.values(), key=len, reverse=True)
    else:
        # 面-边连通：两个面共享一条边才算同壳（与 split_risk.py 同口径）
        find, union = union_find(len(me.polygons))
        edge_faces = {}
        for p in me.polygons:
            for ek in p.edge_keys:
                edge_faces.setdefault(ek, []).append(p.index)
        for fs in edge_faces.values():
            for i in range(1, len(fs)):
                union(fs[0], fs[i])
        comp = {}
        for p in me.polygons:
            comp.setdefault(find(p.index), []).append(p.index)
        groups = sorted(comp.values(), key=len, reverse=True)
    n = min(len(groups), max_parts)
    if shell_def == "vertex":
        attr = me.color_attributes.new("pv", "FLOAT_COLOR", "POINT")
        for gi, g in enumerate(groups):
            c = gray
            if gi < n:
                h = (gi * 0.618) % 1.0
                c = colorsys.hls_to_rgb(h, 0.45 + 0.18 * ((gi % 3) / 2.0), 0.55) + (1.0,)
            for v in g:
                attr.data[v].color = c
    else:
        attr = me.color_attributes.new("pv", "FLOAT_COLOR", "CORNER")
        for gi, g in enumerate(groups):
            c = gray
            if gi < n:
                h = (gi * 0.618) % 1.0
                c = colorsys.hls_to_rgb(h, 0.45 + 0.18 * ((gi % 3) / 2.0), 0.55) + (1.0,)
            for pi in g:
                for li in me.polygons[pi].loop_indices:
                    attr.data[li].color = c
    me.update()
    sizes = [len(g) for g in groups[:n]]
    return len(groups), sizes


def render(a, objs):
    lo, hi = mesh_bbox(objs)
    center = (lo + hi) / 2; size = hi - lo
    tall = max(size.x, size.y, size.z)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"; sh.color_type = "VERTEX"; sh.show_cavity = True
    sh.cavity_type = "BOTH"; sh.show_object_outline = False
    sh.background_type = "VIEWPORT"; sh.background_color = (.08, .08, .10)
    sc.display.render_aa = "16"
    w, h = (int(x) for x in a.res.split("x"))
    sc.render.resolution_x = w; sc.render.resolution_y = h
    cd = bpy.data.cameras.new("cam"); cd.type = "ORTHO"
    cam = bpy.data.objects.new("cam", cd); sc.collection.objects.link(cam); sc.camera = cam
    dist = tall * 4; aspect = w / h
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    up = up_axis(objs)
    VF = {k: Vector(v) for k, v in preview_geom.view_dirs(up, a.front).items()}
    UP = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}[up]
    print("UP", up)
    os.makedirs(os.path.abspath(a.outdir), exist_ok=True)
    for name in a.views.split(","):
        fwd = Vector(VF[name.strip()]).normalized()
        z = -fwd
        y = (UP - fwd * UP.dot(fwd)).normalized()
        x = y.cross(z)
        rot = Matrix((x, y, z)).transposed()
        cam.matrix_world = Matrix(((x.x, y.x, z.x, center.x - fwd.x * dist),
                                   (x.y, y.y, z.y, center.y - fwd.y * dist),
                                   (x.z, y.z, z.z, center.z - fwd.z * dist),
                                   (0, 0, 0, 1)))
        right = rot @ Vector((1, 0, 0)); up = rot @ Vector((0, 1, 0))
        hw = max(abs((c - Vector(center)).dot(right)) for c in corners) * 2
        hh = max(abs((c - Vector(center)).dot(up)) for c in corners) * 2
        cd.ortho_scale = max(hh, hw / aspect) * 1.08
        out = os.path.join(os.path.abspath(a.outdir), "%s_%s.png" % (a.tag, name.strip()))
        sc.render.filepath = out
        bpy.ops.render.render(write_still=True)
        print("wrote", out)


def make_sheet(a, meta):
    import shutil, subprocess as sp
    here = os.path.dirname(os.path.abspath(__file__))
    py = shutil.which("python3") or "/usr/bin/python3"
    outdir = os.path.abspath(a.outdir)
    views = [v.strip() for v in a.views.split(",") if v.strip()]
    title = a.title or ("%s · %s · %d视图" % (a.tag, meta["mode"], len(views)))
    if meta["mode"] == "faceset":
        sub = "hi=%d 面 / %d 顶点" % (meta.get("faceset_faces", 0), meta.get("hi_vertices", 0))
    elif meta["mode"] == "object":
        sub = "objects=%d" % len(meta.get("objects", []))
    else:
        sub = "壳 %d" % meta.get("shells", 0)
    layout = a.layout
    if layout == "auto":
        layout = "row" if len(views) <= 2 else "2x2"
    cols = len(views) if layout == "row" else 2
    panels = [{"path": os.path.join(outdir, "%s_%s.png" % (a.tag, v)),
               "label": SIDE_LABEL.get(v, v), "sub": sub} for v in views]
    if layout == "2x2" and len(views) % 2 == 1:      # 奇数格：补一张数据卡
        card = {"type": "text", "title": "读数",
                "label": "数据卡", "sub": ""}
        card["lines"] = [
            "asset  %s" % os.path.basename(bpy.data.filepath or "?"),
            "mode   %s" % meta["mode"],
            "up     %s" % up_axis([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]),
            "front  %s" % (a.front or "auto"),
        ]
        if meta["mode"] == "faceset":
            card["lines"] += ["faces  %d（hi）" % meta.get("faceset_faces", 0),
                              "verts  %s" % meta.get("hi_vertices", 0),
                              "set    %s" % os.path.basename(a.faceset),
                              "sha16  %s" % meta.get("faceset_sha16", "?")]
        elif meta["mode"] == "object":
            card["lines"] += ["pieces %d" % len(meta.get("objects", [])),
                              "top    %s" % ", ".join(str(o["faces"]) for o in meta["objects"][:4])]
        else:
            card["lines"] += ["shells %s（%s）" % (meta.get("shells"), meta.get("shell_def", "?")),
                              "top    %s" % ", ".join(str(x) for x in meta.get("top_sizes", [])[:4])]
        card["lines"] += ["views  %s" % a.views, "date   %s" % time.strftime("%Y-%m-%d")]
        panels.append(card)
    spec = {"title": title,
            "cols": cols,
            "panels": panels,
            "footer": ["asset=%s  mode=%s  up=%s  front=%s" %
                       (os.path.basename(bpy.data.filepath or "?"), meta["mode"],
                        up_axis([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]),
                        a.front or "auto"),
                       "blender=%s  正交机位（手工基）  views=%s" % (bpy.app.version_string, a.views),
                       "tool=preview_parts.py + preview_sheet.py"]}
    sp_path = os.path.join(outdir, "%s_sheet_spec.json" % a.tag)
    os.makedirs(outdir, exist_ok=True)
    json.dump(spec, open(sp_path, "w"), ensure_ascii=False, indent=1)
    out = os.path.join(outdir, "%s_sheet.png" % a.tag)
    try:
        r = sp.run([py, os.path.join(here, "preview_sheet.py"), "--spec", sp_path, "--out", out],
                   capture_output=True, text=True, timeout=120)
        print(r.stdout.strip() or r.stderr.strip())
    except Exception as e:
        print("SHEET SKIP（%s）" % e, file=sys.stderr)


def main():
    a = args()
    objs = [o for o in bpy.data.objects
            if o.type == "MESH" and len(o.data.polygons) and not o.name.startswith("WGT-")]
    objs.sort(key=lambda o: len(o.data.polygons), reverse=True)
    meta = {"tag": a.tag, "objects": [], "mode": None}
    if a.faceset:
        fs = json.load(open(a.faceset, encoding="utf-8"))
        ids = fs["faces"] if isinstance(fs, dict) else fs
        tgt = next((o for o in objs if o.name == a.only_obj), objs[0])
        if a.only_obj and tgt.name != a.only_obj:
            raise SystemExit("找不到对象 %s" % a.only_obj)
        hv = paint_face_hi(tgt, set(ids), hex2rgb(a.hi) + (1.0,))
        for o in objs:
            if o is not tgt:
                paint_object(o, (0.12, 0.12, 0.14, 1.0))
        meta["mode"] = "faceset"; meta["faceset_faces"] = len(ids)
        import hashlib
        meta["faceset_sha16"] = hashlib.sha256(open(a.faceset, "rb").read()).hexdigest()[:16]
        meta["hi_obj"] = tgt.name; meta["hi_vertices"] = hv
    elif len(objs) > 1:
        meta["mode"] = "object"
        for i, o in enumerate(objs):
            c = (colorsys.hls_to_rgb((i * 0.618) % 1.0, 0.5, 0.6) + (1.0,)) if i < a.max_parts \
                else (0.2, 0.2, 0.22, 1.0)
            paint_object(o, c)
            meta["objects"].append({"name": o.name, "faces": len(o.data.polygons),
                                    "color": "#%02x%02x%02x" % tuple(int(min(1, v) * 255) for v in c[:3])})
    else:
        meta["mode"] = "shells"
        n, sizes = shells_paint(objs[0], a.weld, a.max_parts, a.shell_def)
        meta["shells"] = n; meta["top_sizes"] = sizes; meta["shell_def"] = a.shell_def
        meta["objects"].append({"name": objs[0].name, "faces": len(objs[0].data.polygons)})
    if a.faceset:  # faceset 模式也记录对象清单
        for o in objs:
            if o.name not in [x["name"] for x in meta["objects"]]:
                meta["objects"].append({"name": o.name, "faces": len(o.data.polygons)})
    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)
    json.dump(meta, open(os.path.join(outdir, "%s_meta.json" % a.tag), "w"),
              ensure_ascii=False, indent=1)
    print("PREVIEW", a.tag, meta["mode"], "objects=%d" % len(objs))
    render(a, objs)
    if a.sheet:
        make_sheet(a, meta)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback; traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush(); os._exit(97)
