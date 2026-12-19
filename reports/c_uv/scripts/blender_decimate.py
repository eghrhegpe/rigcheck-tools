#!/usr/bin/env python3
"""C 组 Blender 侧：Decimate-5k 低模导出（R1 保留 UV / 其余纯几何）。

用法：
  blender -b --python blender_decimate.py -- --src IN.obj --out-geo G.obj --out-r1 R1.obj \
      [--protect 1] [--target 5000]

说明：
  - COLLAPSE 比例 = min(1, target / 原面数)，参数与 full/scripts/run_decimate_full.py 一致；
  - --protect 1：把原可信 UV 接缝（chart 边界边）顶点加入权重 1 的顶点组，Decimate 不塌陷；
  - out-geo：纯几何（UV 关闭），供 R2/R3/R5 挂 UV；
  - out-r1：带 UV 的低模（Blender 塌陷时插值 UV 属性），即 R1 产物。
"""
import argparse
import os
import sys

import bpy


def parse(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out-geo", required=True)
    ap.add_argument("--out-r1", required=True)
    ap.add_argument("--protect", type=int, default=0)
    ap.add_argument("--target", type=int, default=5000)
    return ap.parse_args(argv)


def seam_vertices(obj):
    """UV 不连续边（chart 边界）两端顶点集合。"""
    me = obj.data
    uv = me.uv_layers.active.data
    edge = {}
    for poly in me.polygons:
        lis = list(poly.loop_indices)
        for k in range(len(lis)):
            a = me.loops[lis[k]].vertex_index
            b = me.loops[lis[(k + 1) % len(lis)]].vertex_index
            edge.setdefault((min(a, b), max(a, b)), []).append((lis[k], lis[(k + 1) % len(lis)]))
    seam = set()
    for (a, b), holders in edge.items():
        if len(holders) != 2:
            continue
        (l0, l1), (m0, m1) = holders
        u0 = uv[l0].uv
        u1 = uv[m0].uv
        if abs(u0[0] - u1[0]) > 1e-4 or abs(u0[1] - u1[1]) > 1e-4:
            seam.add(a)
            seam.add(b)
    return seam


def main():
    a = parse(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=a.src)
    obs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    ob = obs[0]
    bpy.context.view_layer.objects.active = ob
    for o in obs:
        o.select_set(o is ob)

    n0 = len(ob.data.polygons)
    ratio = min(1.0, a.target / max(1, n0))

    vgroup = None
    if a.protect:
        seam = seam_vertices(ob)
        vgroup = ob.vertex_groups.new(name="uv_seam_protect")
        vgroup.add(list(seam), 1.0, "REPLACE")

    mod = ob.modifiers.new("dec", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = ratio
    if vgroup is not None:
        mod.vertex_group = vgroup.name
    bpy.ops.object.modifier_apply(modifier=mod.name)

    os.makedirs(os.path.dirname(a.out_geo) or ".", exist_ok=True)
    bpy.ops.wm.obj_export(filepath=a.out_geo, export_selected_objects=True,
                          export_uv=False, export_normals=False, export_materials=False)
    bpy.ops.wm.obj_export(filepath=a.out_r1, export_selected_objects=True,
                          export_uv=True, export_normals=False, export_materials=False)
    print("DEC C faces=%d -> %d ratio=%.3f protect=%d" % (n0, len(ob.data.polygons), ratio, a.protect))


if __name__ == "__main__":
    main()
