#!/usr/bin/env python3
"""cut_head.py — 本地头身分离（Blender bisect + 补洞），产出可单独上传 Tripo 的头件。

用法:
  blender -b --factory-startup --python cut_head.py -- <obj> <outdir> [--cut 0.78]

切面 = 高度分数 cut（up 轴自动判，取包围盒最长轴）；切面上方 = 头件，下方 = 身体件，
切面 `bmesh.ops.holes_fill` 封口，导出按仓库 Y-up OBJ 约定。

抽入说明（2026-12-10）：原在 `rigcheck-binding/…/uv_conncomp_20261202/cut_head.py`，随绑定区清理迁入。
算法与常量一行未改，只把 `sys.argv` 手撸解析换成 argparse，并把顶层跑动包进 main()。

**用途上限要说清**：它切的是几何，不解决比例。把头件单独拿去 Tripo 重生成，能换头形/发量，
但头身比 = 头高 / 身高；只动头不改身高时，头越长头身比越小。改之前先量（`head_ratio.py`）。
"""
import argparse
import json
import os
import sys

import bpy
import bmesh
import mathutils

CUT_DEFAULT = 0.78


def parse(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("outdir")
    ap.add_argument("--cut", type=float, default=CUT_DEFAULT, help="切面高度分数（0–1，默认 0.78）")
    return ap.parse_args(argv)


def bbox_of_scene():
    mn = mathutils.Vector((1e9,) * 3)
    mx = mathutils.Vector((-1e9,) * 3)
    for o in [x for x in bpy.context.scene.objects if x.type == "MESH"]:
        for v in o.data.vertices:
            w = o.matrix_world @ v.co
            for i in range(3):
                mn[i] = min(mn[i], w[i])
                mx[i] = max(mx[i], w[i])
    return mn, mx


def build(obj, z_cut, name, keep_above):
    """导入原网格 → 按 z_cut 切开 → 补洞封口 → 返回对象"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=obj)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    # 导入的 Y-up→Z-up 旋转在对象变换里，先烘进网格，否则切面平面与网格坐标系不一致
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.scene.objects:
        x.select_set(False)
    o.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
    bmesh.ops.bisect_plane(bm, geom=geom, plane_co=(0, 0, z_cut), plane_no=(0, 0, 1),
                           clear_outer=(not keep_above), clear_inner=keep_above)
    open_edges = [e for e in bm.edges if len(e.link_faces) == 1]
    if open_edges:
        bmesh.ops.holes_fill(bm, edges=open_edges, sides=0)
    bm.to_mesh(o.data)
    bm.free()
    o.name = name
    return o


def to_y_up(o):
    """把网格绕 X 转 -90°：Blender 的 +Z(高度) → 导出的 OBJ 里 +Y(高度)，
    保持仓库 Y-up OBJ 约定（面朝 +X 不变）。"""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    mat = mathutils.Matrix.Rotation(-1.5707963267948966, 4, "X")
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=mat)
    bm.to_mesh(o.data)
    bm.free()


def export(o, path):
    to_y_up(o)
    bpy.ops.wm.obj_export(filepath=path, export_selected_objects=True,
                          export_materials=True, forward_axis="NEGATIVE_Z", up_axis="Y")
    print("→", path)


def stats(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.scene.objects:
        x.select_set(False)
    o.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    seen = set()
    comps = 0
    area = 0.0
    for f in bm.faces:
        if f.index in seen:
            continue
        comps += 1
        stack = [f]
        seen.add(f.index)
        while stack:
            cur = stack.pop()
            area += cur.calc_area()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
    bm.free()
    return {"shells": comps, "area": round(area, 6),
            "verts": len(o.data.vertices), "faces": len(o.data.polygons)}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = parse(argv)
    obj = os.path.abspath(a.obj)
    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=obj)
    mn, mx = bbox_of_scene()
    ext = [mx[i] - mn[i] for i in range(3)]
    up = int(max(range(3), key=lambda i: ext[i]))
    H = ext[up]
    z_cut = mn[up] + a.cut * H
    print("up", "XYZ"[up], "H", round(H, 4), "cut_at", round(z_cut, 4))

    head = build(obj, z_cut, "head_part", True)
    head_path = os.path.join(outdir, "head_part.obj")
    export(head, head_path)

    body = build(obj, z_cut, "body_part", False)
    body_path = os.path.join(outdir, "body_part.obj")
    export(body, body_path)

    res = {"src": os.path.basename(obj), "cut_frac": a.cut, "up_axis": "XYZ"[up],
           "cut_at_blender_z": round(z_cut, 4),
           "head": stats(head_path), "body": stats(body_path)}
    json.dump(res, open(os.path.join(outdir, "cut_stats.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("CUT " + json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
