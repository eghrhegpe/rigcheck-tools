# AI生成
"""weld_part4.py — 把连衣裙本体（part_4）的裂缝顶点焊起来

实测：part_4 有 3577 顶点却碎成 437 个连通体，最大一块只有 106 点——不是模型碎，
而是每条褶的边都重复了一份顶点（split seams）。所以布料解算当它是几十张独立薄片、
蒙皮一给不同骨就撕成细丝。焊 0.2mm 后变 1587 顶点 / 1 个连通体。

    blender -b --factory-startup -P weld_part4.py -- <in.blend> <out.blend> dist=0.0002
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import os
import sys

import bmesh
import bpy

argv = _argv()
src, out = argv[0], argv[1]
dist = 0.0002
for a in argv:
    if a.startswith("dist="):
        dist = float(a.split("=")[1])

bpy.ops.wm.open_mainfile(filepath=src)
ob = bpy.data.objects["tripo_part_4"]
before = len(ob.data.vertices)
bm = bmesh.new()
bm.from_mesh(ob.data)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
bm.to_mesh(ob.data)
bm.free()
ob.data.update()
print("WELD part_4 %d → %d 顶点 (%.2fmm)" % (before, len(ob.data.vertices), dist * 1000))
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=out)
print("WELDED", out)
