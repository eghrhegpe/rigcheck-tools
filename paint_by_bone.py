"""paint_by_bone.py — 按主导骨给整个网格上色，正交渲染四视图

    blender -b asset.blend -P paint_by_bone.py -- --outdir DIR --tag bones [--bones hand.R,head]

用途：硬分段资产的「哪块归哪根骨」用数字看不出来，涂成色块一眼就明白
（比如一条长发是从头皮起就归手臂，还是只有末端被手拽住）。
给 --bones 时只高亮这几根骨，其余统一灰色，用来单独看某根骨的领地。
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mesh_tint import tint_by_vertex, use_vertex_color  # noqa: E402

import bpy

import numpy as np
from mathutils import Vector

PALETTE = [
    (0.95, 0.95, 0.95), (0.90, 0.30, 0.30), (0.95, 0.60, 0.15), (0.95, 0.90, 0.20),
    (0.45, 0.85, 0.25), (0.20, 0.80, 0.75), (0.25, 0.55, 0.95), (0.55, 0.35, 0.95),
    (0.90, 0.35, 0.85), (0.60, 0.40, 0.25), (0.35, 0.70, 0.85), (0.80, 0.75, 0.55),
    (0.30, 0.45, 0.30), (0.75, 0.45, 0.55), (0.40, 0.40, 0.75), (0.85, 0.55, 0.30),
    (0.45, 0.85, 0.60), (0.70, 0.20, 0.20),
]


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


from riglib import mesh_children  # noqa: E402  （R9-F3：与公共实现同体，不再内联）


def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "bones")
    # 关键词而非全名：Rigify 件顶点组叫 DEF-hand.R，写死 "hand.R" 会一个都选中（旧版静默全灰）
    only = [b.strip().lower() for b in o.get("bones", "").split(",") if b.strip()]
    only_hit = lambda n: (not only) or any(k in n.lower() for k in only)

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]

    lo_all = np.full(3, np.inf)
    hi_all = np.full(3, -np.inf)
    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        lo_all = np.minimum(lo_all, co.min(0))
        hi_all = np.maximum(hi_all, co.max(0))

        names = [g.name for g in ob.vertex_groups]
        dom = np.full(n, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            dom[v.index] = best

        # 逐顶点上色（旧版按面片投票选材质槽：面跨两根骨时整片只能挑一个，边界粗）
        cols = np.tile(np.array([0.72, 0.72, 0.72], np.float32), (len(me.vertices), 1))
        for gi, name in enumerate(names):
            if not only_hit(name):
                continue
            cols[dom == gi] = PALETTE[gi % len(PALETTE)]
        tint_by_vertex([ob], {ob.name: cols}, base=(0.72, 0.72, 0.72))
        print("  tint: " + ", ".join(n for n in names if only_hit(n)))

    center = (lo_all + hi_all) / 2
    scale = max(float(hi_all[2] - lo_all[2]), float(hi_all[0] - lo_all[0]),
                float(hi_all[1] - lo_all[1])) * 1.08

    cam_data = bpy.data.cameras.new("ORTHO")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = scale
    cam = bpy.data.objects.new("ORTHO", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
    bpy.context.scene.display.shading.light = "STUDIO"
    use_vertex_color(bpy.context.scene, flat=True)
    bpy.context.scene.display.shading.show_cavity = False
    bpy.context.scene.render.resolution_x = 900
    bpy.context.scene.render.resolution_y = 900
    bpy.context.scene.render.image_settings.file_format = "PNG"

    views = {
        "front": (Vector((0, -3, 0)), (np.pi / 2, 0, 0)),
        "back": (Vector((0, 3, 0)), (np.pi / 2, 0, np.pi)),
        "left": (Vector((-3, 0, 0)), (np.pi / 2, 0, -np.pi / 2)),
        "right": (Vector((3, 0, 0)), (np.pi / 2, 0, np.pi / 2)),
    }
    for vname, (offset, rot) in views.items():
        cam.location = Vector((center[0], center[1], center[2])) + offset
        cam.rotation_euler = rot
        bpy.context.scene.render.filepath = f"{outdir}/{tag}_{vname}.png"
        bpy.ops.render.render(write_still=True)
        print(f"RENDER {bpy.context.scene.render.filepath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
