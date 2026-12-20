# -*- coding: utf-8 -*-
"""body_sheet.py — 一张图回答"这个数是量身上哪儿来的"

每个读数配四格：正面穿衣 / 正面剥衣 / 侧面穿衣 / 侧面剥衣。
- 橙面 = 参与计算的顶点（本体 + 落到测量窗口内的）
- 蓝灰 = 裙/发，明确"没算"
- 粗环 = 该 z 的角分箱轮廓（周长就是这个多边形的长度），细环 = 窗口边界
- 数字由外部 PIL 标注（Blender 内无 PIL）

用法：
    blender -b -P body_sheet.py -- <glb> <outdir> [--waist-z 0.58] [--hip-z 0.52] [--half 0.05]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import os
import json
import math
import pathlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from proc_io import write_json  # noqa: E402
import bmesh
import body_metrics as BM


def part(o, keep, name, color):
    """按顶点集合切出一个独立对象并上色（workbench 的 MATERIAL 模式比顶点色可靠）"""
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    kill = [v for v in bm.verts if v.index not in keep]
    if kill:
        bmesh.ops.delete(bm, geom=kill, context="VERTS")
    if not bm.verts:
        bm.free()
        return None
    nm = bpy.data.meshes.new(name)
    bm.to_mesh(nm)
    bm.free()
    ob = bpy.data.objects.new(name, nm)
    bpy.context.scene.collection.objects.link(ob)
    ob.matrix_world = o.matrix_world.copy()
    m = bpy.data.materials.new(name)
    m.use_nodes = False
    m.diffuse_color = (*color, 1.0)
    nm.materials.append(m)
    return ob


def tube(name, pts, color, depth=0.0032):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = depth
    cu.bevel_resolution = 1
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        sp.points[i].co = (p[0], p[1], p[2], 1.0)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(ob)
    m = bpy.data.materials.new(name)
    m.use_nodes = False
    m.diffuse_color = (*color, 1.0)
    ob.data.materials.append(m)
    return ob


def hide(o, keep_body_only):
    """剥衣：把裙/发顶点删掉（另建对象），保留本体"""
    if not keep_body_only:
        return o
    me = o.data
    gi = {g.index: g.name for g in o.vertex_groups}
    bad = ("DEF-skirt", "DEF-hair", "DEF-braid")
    bm_verts = []
    for v in me.vertices:
        b, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        if b.startswith(bad):
            bm_verts.append(v.index)
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in bm_verts], context="VERTS")
    nm = bpy.data.meshes.new("body_only")
    bm.to_mesh(nm)
    bm.free()
    ob = bpy.data.objects.new("body_only", nm)
    bpy.context.scene.collection.objects.link(ob)
    ob.matrix_world = o.matrix_world.copy()
    o.hide_render = True
    o.hide_viewport = True
    # 继承顶点色
    return ob


def render(out, view):
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cd)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cd.type = "ORTHO"
    cd.ortho_scale = 1.12
    if view == "front":
        cam.location = (3.0, 0, 0.52)
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
    elif view == "side":
        cam.location = (0, 3.0, 0.52)
        cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    else:  # q34：45° 斜视，环才看得出来是环
        cam.location = (2.1, 2.1, 0.56)
        cam.rotation_euler = (math.radians(88), 0, math.radians(135))
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "MATERIAL"
    sh.show_cavity = True
    sh.cavity_type = "WORLD"
    sc.render.resolution_x = 620
    sc.render.resolution_y = 900
    sc.world.color = (0.96, 0.96, 0.96)
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, outdir = argv[0], argv[1]
    g = lambda k, d=None: (argv[argv.index("--" + k) + 1] if "--" + k in argv else d)
    wz = float(g("waist-z", 0.580))
    hz = float(g("hip-z", 0.520))
    half = float(g("half", 0.05))
    pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)

    o = BM.load(src)
    bi = BM.body_vert_idx(o)
    if bi is None:
        print("FAIL 无顶点组")
        return
    # 顶点色
    me = o.data
    inw = {i for i in bi if abs((o.matrix_world @ me.vertices[i].co).z - wz) <= half} | \
          {i for i in bi if abs((o.matrix_world @ me.vertices[i].co).z - hz) <= half}
    gar = set(range(len(me.vertices))) - bi
    rest = bi - inw
    part(o, inw, "measured", (1.0, 0.42, 0.06))
    part(o, rest, "body_rest", (0.83, 0.83, 0.85))
    part(o, gar, "garment", (0.36, 0.48, 0.70))
    o.hide_render = True
    o.hide_viewport = True

    res = {}
    for tag, z, col in (("waist", wz, (0.80, 0.06, 0.06)), ("hip", hz, (0.06, 0.28, 0.85))):
        poly = BM.girth_poly(o, bi, z, half=0.05)
        gg = BM.girth(o, bi, z, half=0.05)
        lo = BM.girth_poly(o, bi, z, half=0.012)
        res[tag] = dict(z=z, mm=round(gg * 1000) if gg else None, n_poly=len(poly))
        if poly:
            tube(tag, poly, col, 0.0040)
        # 窗口边界
        for zz in (z - half, z + half):
            p2 = BM.girth_poly(o, bi, zz, half=0.006)
            if p2:
                tube("%s_b%+.2f" % (tag, zz - z), p2, (0.55, 0.55, 0.58), 0.0012)
        print("%s z=%.3f girth=%s mm（多边形 %d 点）" % (tag.upper(), z, res[tag]["mm"], len(poly)))

    for v in ("front", "side", "q34"):
        render(str(pathlib.Path(outdir) / ("gauge_dressed_%s.png" % v)), v)
    body_parts = [b for b in bpy.context.scene.objects if b.name.startswith("body_rest")]
    for b in bpy.context.scene.objects:
        if b.type == "MESH" and b.name.startswith("garment"):
            b.hide_render = True
            b.hide_viewport = True
    for v in ("front", "side", "q34"):
        render(str(pathlib.Path(outdir) / ("gauge_body_%s.png" % v)), v)
    write_json(pathlib.Path(outdir) / "gauge.json", dict(src=src, waist_z=wz, hip_z=hz, half=half, rings=res), indent=1)
    print("SHEET", outdir)


if __name__ == "__main__":
    main()
