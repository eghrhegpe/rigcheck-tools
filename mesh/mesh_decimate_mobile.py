# 摘自 rigcheck-binding/千恋万花-朝武芳乃/绑定过程石山/decimate_mobile.py（绑定区清空，2026-12-10 抽入工具仓）
"""mesh_decimate_mobile.py — 移动档减面：quad decimate 52,334 → ~33,000 tri（2026-11-28）

已绑有权重的资产：只动网格密度，ARMATURE 修改器与顶点组原样保留；
decimate 后权重随顶点走，但密度变化会改变形变读数——必须重跑 glb_probe --poses 复测。
ratio 按 (33,000/52,334) 取 0.63，留余量过移动档 35,000 门禁。
用法：
  blender -b fangnai_rigged_uv.blend --python decimate_mobile.py -- --out fangnai_rigged_mobile.blend
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
import sys
import bpy

argv = _argv()
out_path = argv[argv.index("--out") + 1] if "--out" in argv else None

ob = bpy.data.objects["fangnai_v1_fixed"]
me = ob.data
bpy.context.view_layer.objects.active = ob

before_tri = sum(len(p.vertices) - 2 for p in me.polygons)
print("BEFORE tri:", before_tri)

# decimate 修改器：保留 UV（UV 接缝处不融合）
mod = ob.modifiers.new("DECIMATE", "DECIMATE")
mod.ratio = 0.63
mod.use_symmetry = False

bpy.ops.object.modifier_apply(modifier=mod.name)

after_tri = sum(len(p.vertices) - 2 for p in me.polygons)
print("AFTER tri:", after_tri)
w = sum(1 for v in me.vertices if any(g.weight > 1e-6 for g in v.groups))
print("weighted:", w, "/", len(me.vertices))

if out_path:
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("saved →", out_path)
