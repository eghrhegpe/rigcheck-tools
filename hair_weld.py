# -*- coding: utf-8 -*-
"""hair_weld.py — 把「按片切开后复制顶点」的发件焊回连续皮（绑定前处理）

为什么：`shell_weld_probe` 实测莲发件 7707 个边界顶点里 7592（98.5%）在**其他壳上
有 0.0000mm 的精确配点**——813 个壳本来就是一张皮被切开、顶点被复制。不焊的话，
每一片的权重只能各算各的，骨一转身，切口两侧权重不同 → 缝张开（露缝/尖刺），
这是权重治不了的（权重只能让两侧尽量一致，不能保证相等）。

焊完的效果：壳数 813 → 1，边界边 7707 → ~221，位移 0（纯合并，不改形状）。
贴图不受影响：UV 按 loop 存，缝两侧仍各用各的 UV/纹素，只是几何不再裂开。

用法:
  blender -b --factory-startup in.blend -P hair_weld.py -- <obj> [阈值mm] [out.blend]
默认阈值 0.10mm；只焊指定件，其余件原样保存。
"""
import sys

import bpy
import bmesh

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
name = argv[0] if argv else "tripo_part_0"
th = (float(argv[1]) if len(argv) > 1 else 0.10) / 1000.0
out = argv[2] if len(argv) > 2 else None
import os
sharp_deg = float(os.environ.get("SHARP_DEG", "0"))   # >0 = 焊后按二面角恢复硬边（不设就全平滑，会糊）

ob = bpy.data.objects[name]
me = ob.data
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
n0 = len(bm.verts)
bb0 = [ob.matrix_world @ v.co for v in bm.verts]
bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=th)
if sharp_deg > 0:
    # 焊接把切口两侧的分裂法线并成一个顶点：不补硬边，发绺会「化掉」（2026-12-11 实测）
    import math
    thr = math.radians(sharp_deg)
    for f in bm.faces:
        f.smooth = True
    n_sharp = 0
    for e in bm.edges:
        if len(e.link_faces) == 2:
            try:
                e.smooth = not (e.calc_face_angle() > thr)
            except ValueError:
                e.smooth = True
            if not e.smooth:
                n_sharp += 1
    print("HAIRWELD_SHARP deg=%.0f edges=%d" % (sharp_deg, n_sharp))
bm.to_mesh(me)
bm.free()
me.update()

bb1 = [ob.matrix_world @ v.co for v in me.vertices]
dx = max(max(abs(a[i] - b[i]) for i in range(3)) for a, b in zip(bb0[:len(bb1)], bb1)) if bb1 else 0
print("HAIRWELD %s verts %d -> %d  max_shift %.4fmm  groups %d"
      % (name, n0, len(me.vertices), dx * 1000, len(ob.vertex_groups)))
if out:
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("HAIRWELD_SAVED %s" % out)
