# -*- coding: utf-8 -*-
"""uv_fill_audit.py — UV 口径审计：面积怎么算、填充率对不对、塌陷面是谁

## 为什么需要这个

`bake_probe` 报的「UV 面积占比」「掩膜占比」两个数被我混用过：一个是**相对整个画布**，
一个是**相对 UV 实占面积**，量纲不同，看起来就像差了十几倍。而且 `smart_project`
的 `island_margin` 会把整张 UV 压小，填充率只有 24% 时，烘出来的分辨率也就跟着掉。
不先把这几件事量清楚，后面任何「贴图上差多少」的结论都站不住。

## 三个独立读数（互相能对上才算靠谱）

1. `fill`：Σ 每个面的 UV 三角形面积。解析值，1.0 = 铺满画布。
2. `bbox`：UV 的包围盒。fill 小但 bbox 接近 1，说明是**岛间留白**；bbox 也小，说明**整体被压小**。
3. `emit_all`（可选）：把全网格刷白烘 EMIT，数白像素 → 实占 texel 比。
   fill 与 texel 比对不上就说明面积算法或 UV 应用有 bug（texel 因 margin 膨胀会略大）。

另有 `distortion`：逐面 UV 面积 / 3D 面积，用来找「3D 上有面积、UV 上塌成一条线」的面——
在诊断 UV 里这种面等于不可贴图，会静默拉低烘焙证据的分辨率。

## 用法

    blender -b --factory-startup -P _rigcheck/tools/tools/uv/uv_fill_audit.py -- \
        --src v4.obj --outdir D --tag uv [--margin 0.001] [--pack 0] [--emit-all 1] [--res 512]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json
import os
import sys

import bpy
import numpy as np

from proc_io import write_json  # noqa: E402

from core.uv_island import islands as uv_island_list   # noqa: E402  唯一 UV 岛实现，禁写第二份并查集

from core.cli import payload as _argv, probe_options as _kv
from core.mesh_io import load_probe_obj as load_obj


def build(name, V, F):
    me = bpy.data.meshes.new(name)
    me.from_pydata(V, [], [tuple(f) for f in F])
    me.validate()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    me.uv_layers.new(name="UVMap")
    me.update()
    return ob


def unwrap(ob, margin, pack, pack_margin, angle=1.15):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=angle, island_margin=margin, area_weight=0.0)
    if pack:
        bpy.ops.uv.pack_islands(margin=pack_margin, rotate=True)
    bpy.ops.object.mode_set(mode="OBJECT")


def areas(ob):
    """逐面 UV 面积与 3D 面积（都用多边形自己的 loop_indices / vertices）。"""
    me = ob.data
    ld = me.uv_layers.active.data
    uv_a, tri_a, uvs = [], [], []
    for poly in me.polygons:
        pts = [ld[i].uv for i in poly.loop_indices]
        uvs.extend([(p[0], p[1]) for p in pts])
        a = 0.0
        for k in range(1, len(pts) - 1):
            p0, p1, p2 = pts[0], pts[k], pts[k + 1]
            a += abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])) * 0.5
        uv_a.append(a)
        tri_a.append(poly.area)
    return uv_a, tri_a, uvs


def count_islands(ob):
    """岛数直接取 core.uv_island 的唯一实现（自己再写一份并查集会被 UF 门禁挡下，也不该写）。"""
    return len(uv_island_list(ob.data)[0])


def emit_all_fill(ob, res, path):
    """全网格刷白烘 EMIT，数白像素 —— 与解析面积互为校验。"""
    me = ob.data
    me.materials.clear()
    m = bpy.data.materials.new("w")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("white", res, res, alpha=False, float_buffer=False)
    tex.image = img
    nt.nodes.active = tex
    me.materials.append(m)

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1
    sc.render.bake.margin = 0
    sc.render.bake.use_clear = True
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.bake(type="EMIT")
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    px = np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)
    return float((px[..., 0] > 0.5).mean())


def _parse_options(kv):
    src, outdir = kv.get("src"), kv.get("outdir")
    if not (src and outdir):
        return None
    return {"src": src, "outdir": outdir, "tag": kv.get("tag", "uv"),
            "margin": float(kv.get("margin", 0.001)), "pack": int(kv.get("pack", 0)),
            "pack_margin": float(kv.get("pack_margin", 0.002)),
            "res": int(kv.get("res", 512)), "do_emit": int(kv.get("emit_all", "1")),
            "angle_deg": float(kv.get("angle_deg", 66.0))}


def _measure(ob, n_faces):
    uv_a, tri_a, uvs = areas(ob)
    fill = float(sum(uv_a))
    us = [p[0] for p in uvs]
    vs = [p[1] for p in uvs]
    bbox = [round(min(us), 4), round(min(vs), 4), round(max(us), 4), round(max(vs), 4)]
    bbox_area = (max(us) - min(us)) * (max(vs) - min(vs))
    deg = sum(1 for a in uv_a if a < 1e-6)
    collapsed_big = [i for i in range(n_faces) if uv_a[i] < 1e-6 and tri_a[i] > 1e-4]
    ratio = [uv_a[i] / tri_a[i] for i in range(n_faces) if tri_a[i] > 1e-9]
    ratio.sort()
    return {"fill": fill, "bbox": bbox, "bbox_area": bbox_area,
            "uv_islands": count_islands(ob), "degenerate_uv_faces": deg,
            "collapsed_but_3d_area_faces": len(collapsed_big),
            "uv_per_3d_p50": round(ratio[len(ratio) // 2], 6) if ratio else None,
            "uv_per_3d_p95": round(ratio[int(len(ratio) * 0.95)], 6) if ratio else None}


def _report(src, cfg, n_faces, metrics):
    out = {"src": os.path.abspath(src), "contract": "uv-fill-audit/2026-12-15",
           "margin": cfg["margin"], "angle_deg": cfg["angle_deg"],
           "pack": bool(cfg["pack"]), "pack_margin": cfg["pack_margin"] if cfg["pack"] else None,
           "faces": n_faces, "fill": round(metrics["fill"], 4), "bbox": metrics["bbox"],
           "bbox_area": round(metrics["bbox_area"], 4),
           "fill_of_bbox": (round(metrics["fill"] / metrics["bbox_area"], 4)
                            if metrics["bbox_area"] > 0 else None),
           "uv_islands": metrics["uv_islands"], "degenerate_uv_faces": metrics["degenerate_uv_faces"],
           "collapsed_but_3d_area_faces": metrics["collapsed_but_3d_area_faces"],
           "uv_per_3d_p50": metrics["uv_per_3d_p50"], "uv_per_3d_p95": metrics["uv_per_3d_p95"]}
    return out


def _emit_if_requested(ob, cfg, out, dest):
    if cfg["do_emit"]:
        out["emit_all_texel_ratio"] = round(emit_all_fill(
            ob, cfg["res"], os.path.join(dest, "%s_emit_all.png" % cfg["tag"])), 4)
        out["emit_vs_fill"] = round(out["emit_all_texel_ratio"] / out["fill"], 3) if out["fill"] else None


def _print_report(cfg, out, dest):
    print("UV margin %.4f angle %.0f° pack %s | fill %.3f（bbox 面积 %.3f，bbox 内占 %.1f%%）"
          % (cfg["margin"], out["angle_deg"], cfg["pack"], out["fill"], out["bbox_area"],
             100 * (out["fill"] / out["bbox_area"] if out["bbox_area"] else 0)))
    print("UV 岛数 %d | 塌陷面 %d 个（其中 3D 仍有面积 %d）| uv/3d p50 %s"
          % (out["uv_islands"], out["degenerate_uv_faces"], out["collapsed_but_3d_area_faces"],
             out["uv_per_3d_p50"]))
    if cfg["do_emit"]:
        print("UV EMIT 实占 texel %.3f | texel/fill = %s（≈1 才算面积算法与 UV 应用都对上）"
              % (out["emit_all_texel_ratio"], out["emit_vs_fill"]))
    print("UV → %s" % dest)


def main():
    cfg = _parse_options(_kv(_argv()))
    if cfg is None:
        print("uv_fill_audit: 需要 --src --outdir")
        return 2
    os.makedirs(cfg["outdir"], exist_ok=True)

    V, F = load_obj(cfg["src"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob = build("A", V, F)
    import math
    unwrap(ob, cfg["margin"], cfg["pack"], cfg["pack_margin"], math.radians(cfg["angle_deg"]))
    out = _report(cfg["src"], cfg, len(F), _measure(ob, len(F)))
    _emit_if_requested(ob, cfg, out, cfg["outdir"])

    dest = os.path.join(cfg["outdir"], "%s_audit.json" % cfg["tag"])
    write_json(dest, out, indent=1)
    _print_report(cfg, out, dest)
    return 0

if __name__ == "__main__":
    sys.exit(main())