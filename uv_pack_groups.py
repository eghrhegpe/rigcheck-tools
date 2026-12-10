# -*- coding: utf-8 -*-
"""uv_pack_groups.py — 把切好的组 OBJ 逐组重打包到 0–1，不重展 UV。

    blender -b --factory-startup -P _rigcheck/uv_pack_groups.py -- \
        --dir <组 OBJ 目录> --outdir <packed 目录> [--margin 0.002] [--rotate 1]

为什么（docs/1112 §九/§十二）：原图集是整模共用，切组后每组只占原图集的一小块
（body 17.1%、face 0.08%）。送 Tripo/投影前必须把该组自己的岛铺满 0–1，
否则 2K 图里脸只有 65×65 px。重展（unwrap）会把 75 岛碎成 386 岛（§九实测），
所以这里只 `pack_islands`，不动岛内几何。

输出每组 `<outdir>/<group>.obj` + `pack_manifest.json`（UV 面积前/后、岛数、面数）。
岛数由外部 `uv_peek` 复核，不在 Blender 里另立一套口径。
"""
import json
import os
import sys

import bpy


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"dir": None, "outdir": None, "margin": 0.002, "rotate": True, "mode": "pack"}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--dir":
            a["dir"] = argv[i + 1]; i += 2
        elif k == "--outdir":
            a["outdir"] = argv[i + 1]; i += 2
        elif k == "--margin":
            a["margin"] = float(argv[i + 1]); i += 2
        elif k == "--mode":
            a["mode"] = argv[i + 1]; i += 2
        elif k == "--rotate":
            a["rotate"] = argv[i + 1] not in ("0", "false", "False"); i += 2
        else:
            print("unknown arg: %s" % k, file=sys.stderr)
            raise SystemExit(2)
    if not a["dir"] or not a["outdir"]:
        print("need --dir and --outdir", file=sys.stderr)
        raise SystemExit(2)
    return a


def uv_area(me):
    """当前 UV 层三角形面积和（0–1 图集口径；重叠按重复计，和 uv_peek 的占地区别）。"""
    uv = me.uv_layers.active.data
    total = 0.0
    for poly in me.polygons:
        idx = list(poly.loop_indices)
        if len(idx) < 3:
            continue
        p0 = uv[idx[0]].uv
        for j in range(1, len(idx) - 1):
            p1 = uv[idx[j]].uv
            p2 = uv[idx[j + 1]].uv
            total += abs((p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y)) / 2.0
    return total


def uv_bbox(me):
    uv = me.uv_layers.active.data
    us = [d.uv.x for d in uv]; vs = [d.uv.y for d in uv]
    return [min(us), min(vs), max(us), max(vs)]


def scale_one(path, outdir, margin):
    """整体等比缩放 UV 到 0–1，不动岛内布局：岛数/拓扑不变，面积按 s² 放大。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    obj = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    me = obj.data
    before = uv_area(me)
    bbox0 = uv_bbox(me)
    w = max(1e-9, bbox0[2] - bbox0[0]); h = max(1e-9, bbox0[3] - bbox0[1])
    s = (1.0 - 2.0 * margin) / max(w, h)
    cx = (bbox0[0] + bbox0[2]) / 2.0; cy = (bbox0[1] + bbox0[3]) / 2.0
    uv = me.uv_layers.active.data
    for d in uv:
        d.uv.x = 0.5 + (d.uv.x - cx) * s
        d.uv.y = 0.5 + (d.uv.y - cy) * s
    after = uv_area(me)
    out = os.path.join(outdir, os.path.basename(path))
    bpy.ops.wm.obj_export(filepath=out, export_uv=True, export_normals=True,
                          export_materials=True, export_selected_objects=True)
    return dict(group=os.path.splitext(os.path.basename(path))[0],
                faces=len(me.polygons), uv_area_before=round(before, 4),
                uv_area_after=round(after, 4),
                gain=round(after / before, 3) if before else None,
                bbox_before=[round(x, 3) for x in bbox0],
                bbox_after=[round(x, 3) for x in uv_bbox(me)], out=out)


def pack_one(path, outdir, margin, rotate):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    obj = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    me = obj.data
    before = uv_area(me)
    bbox0 = uv_bbox(me)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=rotate, margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    after = uv_area(me)
    bbox1 = uv_bbox(me)
    out = os.path.join(outdir, os.path.basename(path))
    bpy.ops.wm.obj_export(filepath=out, export_uv=True, export_normals=True,
                          export_materials=True, export_selected_objects=True)
    return dict(group=os.path.splitext(os.path.basename(path))[0],
                faces=len(me.polygons), uv_area_before=round(before, 4),
                uv_area_after=round(after, 4),
                gain=round(after / before, 3) if before else None,
                bbox_before=[round(x, 3) for x in bbox0],
                bbox_after=[round(x, 3) for x in bbox1], out=out)


def main():
    a = parse_args()
    os.makedirs(a["outdir"], exist_ok=True)
    recs = []
    for fn in sorted(os.listdir(a["dir"])):
        if not fn.lower().endswith(".obj"):
            continue
        if a["mode"] == "scale":
            rec = scale_one(os.path.join(a["dir"], fn), a["outdir"], a["margin"])
        else:
            rec = pack_one(os.path.join(a["dir"], fn), a["outdir"], a["margin"], a["rotate"])
        recs.append(rec)
        print("PACK %-6s faces=%5d area %.4f→%.4f (×%.2f) bbox %s" %
              (rec["group"], rec["faces"], rec["uv_area_before"], rec["uv_area_after"],
               rec["gain"] or 0, rec["bbox_after"]))
    man = dict(src=a["dir"], margin=a["margin"], rotate=a["rotate"], mode=a["mode"], groups=recs)
    mp = os.path.join(a["outdir"], "pack_manifest.json")
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    print("manifest →", mp)


if __name__ == "__main__":
    main()
