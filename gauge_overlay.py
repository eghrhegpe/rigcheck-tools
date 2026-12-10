# -*- coding: utf-8 -*-
"""gauge_overlay.py — 把三围量具"量的是哪里"画在身上

读数看不到出处，就永远不知道尺子搭在哪。这个工具把一次测量的三件事直接画到人身上：

1. **参与计算的顶点**染橙（本体 + 落在测量切片窗口内）；
2. **裙/发**染蓝灰（明确"这些没算"）——这是 §11.47 那次 676/843 错值的根源；
3. **每个切片实际取的凸包轮廓**画成细线：窗口内 5 条灰线 + 中线一条粗线（红=腰、蓝=臀）。
   凸包轮廓就是周长的定义本身，所以线画在哪、周长就是哪里的周长。

用法：
    blender -b -P gauge_overlay.py -- <glb> <outdir> [--waist-z 0.580] [--hip-z 0.520] \
        [--band 0.030] [--views front,side]
出图：gauge_front.png / gauge_side.png + gauge.json（各切片周长、中位、凸包点）
"""
import bpy
import sys
import os
import json
import math
import pathlib
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import body_metrics as BM


def hull_pts(o, idx, z, band=0.012):
    pts = []
    for i in idx:
        c = o.matrix_world @ o.data.vertices[i].co
        if abs(c.z - z) <= band:
            pts.append((c.x - BM.CENTER.x, c.y - BM.CENTER.y, c.z))
    if len(pts) < 6:
        return []
    poly = BM.hull2d([(p[0], p[1]) for p in pts])
    return [(x + BM.CENTER.x, y, sum(p[2] for p in pts) / len(pts)) for x, y in poly]


def tube(name, pts, color, depth=0.0022):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = depth
    cu.bevel_resolution = 2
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


def vcol(o, body, measured):
    me = o.data
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    ca = me.color_attributes[0]
    for i, v in enumerate(me.vertices):
        if i in measured:
            c = (1.0, 0.42, 0.06, 1.0)     # 参与计算的顶点
        elif i in body:
            c = (0.80, 0.80, 0.83, 1.0)    # 本体但不在窗口内
        else:
            c = (0.34, 0.46, 0.66, 1.0)    # 裙/发：没算
        ca.data[i].color = c
    return ca.name


def render(o, out, view):
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cd)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cd.type = "ORTHO"
    cd.ortho_scale = 1.05
    if view == "front":      # 面朝 +X：从 +X 看回去
        cam.location = (3.0, 0, 0.52)
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
    else:                    # 侧面：从 +Y 看
        cam.location = (0, 3.0, 0.52)
        cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "VERTEX"
    sh.show_cavity = True
    sh.cavity_type = "WORLD"
    sc.render.resolution_x = 760
    sc.render.resolution_y = 900
    sc.render.film_transparent = False
    sc.world = sc.world or bpy.data.worlds.new("W")
    sc.world.color = (0.95, 0.95, 0.95)
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, outdir = argv[0], argv[1]
    g = lambda k, d=None: (argv[argv.index("--" + k) + 1] if "--" + k in argv else d)
    wz = float(g("waist-z", 0.580))
    hz = float(g("hip-z", 0.520))
    band = float(g("band", 0.030))
    views = g("views", "front,side").split(",")
    pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)

    o = BM.load(src)
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    bi = BM.body_vert_idx(o)
    if bi is None:
        print("FAIL 无顶点组，拒绝出图（会画到衣服上）")
        return
    res = {"src": src, "waist_z": wz, "hip_z": hz, "band": band, "rings": {}}
    measured = set()
    for tag, z, col in (("waist", wz, (0.85, 0.10, 0.10)), ("hip", hz, (0.10, 0.35, 0.90))):
        slices = []
        for t in (-1.0, -0.5, 0.0, 0.5, 1.0):
            zz = round(z + t * band, 4)
            pts = hull_pts(o, bi, zz)
            c = BM.circ(o, bi, zz, band=0.012)
            if pts:
                measured.update(i for i in bi
                                if abs((o.matrix_world @ o.data.vertices[i].co).z - zz) <= band
                                or abs((o.matrix_world @ o.data.vertices[i].co).z - zz) <= 0.012)
                tube("%s_%.3f" % (tag, zz), pts,
                     (0.62, 0.62, 0.64) if t else (0.25, 0.25, 0.28), depth=0.0016 if t else 0.0030)
            slices.append(dict(z=zz, mm=round(c * 1000) if c else None))
        mid = [s for s in slices if abs(s["z"] - z) < 1e-6][0]
        hull_mid = hull_pts(o, bi, z)
        if hull_mid:
            tube(tag, hull_mid, col, depth=0.0042)
        vals = sorted(s["mm"] for s in slices if s["mm"])
        res["rings"][tag] = dict(z=z, slices=slices,
                                 median=vals[len(vals) // 2] if vals else None,
                                 min=vals[0] if vals else None, max=vals[-1] if vals else None)
        print("%s z=%.3f 五切片 %s → 中位 %dmm（%d..%d）" % (
            tag.upper(), z, [s["mm"] for s in slices], res["rings"][tag]["median"],
            res["rings"][tag]["min"], res["rings"][tag]["max"]))

    vcol(o, bi, measured)
    for v in views:
        render(o, str(pathlib.Path(outdir) / ("gauge_%s.png" % v)), v)
        print("SHOT", pathlib.Path(outdir) / ("gauge_%s.png" % v))
    (pathlib.Path(outdir) / "gauge.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
