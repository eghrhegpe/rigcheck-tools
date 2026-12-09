# -*- coding: utf-8 -*-
"""uv_weld_pack.py — 先按 0.1mm 量化焊重合顶点，再把组 UV pack 到 0–1（不重展）。

    blender -b --factory-startup -P _rigcheck/uv_weld_pack.py -- \
        --dir <组 OBJ 目录> --outdir <输出目录> [--margin 0.002] [--mode pack|weld]

为什么（docs/1123）：Tripo 导出的 OBJ 有 20–36% 同坐标重复顶点。UV 缝在拓扑上
也是断开的，Blender 的 pack_islands 按“边连通图块”打包，每个图块各给 margin，
body 119 个真 UV 岛被切成 902 个图块。先按 0.1mm 量化焊顶点能把这些假缝合回去，
再 pack，岛数和面积都回到真实口径。

焊口径（docs/1069，唯一实现 `rigcheck_util.weld_key`）：round(coord, 4) 量化键，
**不是**距离阈值合并。导入后按 OBJ 顶点原序号建 `targetmap`，用 `bmesh.ops.weld_verts`
焊；不依赖 Blender 的坐标轴变换，也不受距离边界影响。

注意：焊点会改拓扑，只对**未绑权重**的生成源/切片组使用；已绑资产禁止。
"""
import json
import os
import sys

import bpy
import bmesh

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from weld_remap import round4_remap_obj  # noqa: E402  焊映射纯逻辑（round4，docs/1069）

TOOL_REV = 2


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"dir": None, "outdir": None, "margin": 0.002,
         "mode": "pack", "rotate": True}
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
    if a["mode"] not in ("pack", "weld"):
        print("--mode must be pack|weld", file=sys.stderr)
        raise SystemExit(2)
    return a


def uv_area(me):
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


def one(path, outdir, margin, rotate, mode):
    nv_obj, remap, weld_nv = round4_remap_obj(path)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    obj = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    me = obj.data
    nv0, nface0 = len(me.vertices), len(me.polygons)
    if nv0 != nv_obj:
        print("顶点数不一致：OBJ %d / 导入 %d，无法按序号焊" % (nv_obj, nv0), file=sys.stderr)
        raise SystemExit(2)
    area0 = uv_area(me)
    bm = bmesh.new(); bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    targetmap = {bm.verts[i - 1]: bm.verts[remap[i] - 1]
                 for i in range(1, nv_obj + 1) if remap[i] != i}
    if targetmap:
        bmesh.ops.weld_verts(bm, targetmap=targetmap)
    bm.to_mesh(me); bm.free(); me.update()
    nv1 = len(me.vertices)
    area_weld = uv_area(me)
    if mode == "pack":
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.pack_islands(rotate=rotate, margin=margin)
        bpy.ops.object.mode_set(mode="OBJECT")
    area1 = uv_area(me)
    out = os.path.join(outdir, os.path.basename(path))
    bpy.ops.wm.obj_export(filepath=out, export_uv=True, export_normals=True,
                          export_materials=True, export_selected_objects=True)
    return dict(group=os.path.splitext(os.path.basename(path))[0],
                faces=nface0, verts_before=nv0, verts_after=nv1,
                dup_pct=round(100.0 * (nv0 - nv1) / max(1, nv0), 1),
                uv_area_before=round(area0, 4), uv_area_after_weld=round(area_weld, 4),
                uv_area_final=round(area1, 4),
                gain=round(area1 / area0, 3) if area0 else None, out=out)


def main():
    a = parse_args()
    os.makedirs(a["outdir"], exist_ok=True)
    recs = []
    for fn in sorted(os.listdir(a["dir"])):
        if not fn.lower().endswith(".obj"):
            continue
        rec = one(os.path.join(a["dir"], fn), a["outdir"], a["margin"],
                  a["rotate"], a["mode"])
        recs.append(rec)
        print("WELD+PACK %-6s faces=%5d verts %5d→%5d (dup %.1f%%) area %.4f→%.4f (×%.2f)" %
              (rec["group"], rec["faces"], rec["verts_before"], rec["verts_after"],
               rec["dup_pct"], rec["uv_area_before"], rec["uv_area_final"], rec["gain"] or 0))
    man = dict(tool="uv_weld_pack", rev=TOOL_REV, src=a["dir"], weld="round4",
               margin=a["margin"], rotate=a["rotate"], mode=a["mode"], groups=recs)
    mp = os.path.join(a["outdir"], "weld_pack_manifest.json")
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    print("manifest →", mp)


if __name__ == "__main__":
    main()
