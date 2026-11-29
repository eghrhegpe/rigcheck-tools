"""paint_by_bone.py — 按主导骨给整个网格上色，正交渲染四视图

    blender -b asset.blend -P paint_by_bone.py -- --outdir DIR --tag bones [--bones hand.R,head]

用途：硬分段资产的「哪块归哪根骨」用数字看不出来，涂成色块一眼就明白
（比如一条长发是从头皮起就归手臂，还是只有末端被手拽住）。
给 --bones 时只高亮这几根骨，其余统一灰色，用来单独看某根骨的领地。
"""
import sys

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


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv


def mesh_children(arm):
    return [ob for ob in bpy.data.objects if ob.type == "MESH"
            and any(m.type == "ARMATURE" and getattr(m, "object", None) == arm for m in ob.modifiers)]


def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "bones")
    only = [b.strip() for b in o.get("bones", "").split(",") if b.strip()]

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

        me.materials.clear()
        slots = []
        grey = bpy.data.materials.new("GREY")
        grey.diffuse_color = (0.72, 0.72, 0.72, 1.0)
        me.materials.append(grey)
        for gi, name in enumerate(names):
            if only and name not in only:
                continue
            m = bpy.data.materials.new(f"M_{name}")
            m.diffuse_color = (*PALETTE[gi % len(PALETTE)], 1.0)
            me.materials.append(m)
            slots.append((gi, len(me.materials) - 1))
        print("  slots: " + ", ".join(f"{names[gi]}→{si}" for gi, si in slots))

        lut = np.zeros(len(names), dtype=np.int32)
        for gi, si in slots:
            lut[gi] = si
        np_p = len(me.polygons)
        starts = np.empty(np_p, dtype=np.int32)
        totals = np.empty(np_p, dtype=np.int32)
        me.polygons.foreach_get("loop_start", starts)
        me.polygons.foreach_get("loop_total", totals)
        lv = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)

        # 每个面取「多数顶点的主导骨」
        onehot = np.zeros((len(me.loops), max(1, len(names))), dtype=np.float32)
        valid = dom[lv] >= 0
        onehot[np.nonzero(valid)[0], dom[lv][valid]] = 1.0
        cnt = np.add.reduceat(onehot, starts)
        win = cnt.argmax(1)
        me.polygons.foreach_set("material_index", lut[win])
        me.update()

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
    bpy.context.scene.display.shading.color_type = "MATERIAL"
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
