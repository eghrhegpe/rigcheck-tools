"""hilite_render.py — 不能用 GUI 时：把可疑顶点涂色，用正交相机渲染前/后/侧三张

    blender -b asset.blend -P hilite_render.py -- --outdir _rigcheck/reports --tag hilite

红 = 主导骨 hand.* 且离骨轴 >80mm；蓝 = 主导骨 thigh.* 且离骨轴 >80mm。
Workbench 引擎 + MATERIAL 颜色（取材质 viewport 色），不需要灯光，几秒出图。
"""
import sys

import bpy
import numpy as np
from mathutils import Vector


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
    tag = o.get("tag", "hilite")
    tol = float(o.get("tol", 0.08))

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    red_names = {"hand.L", "hand.R"}
    blue_names = {"thigh.L", "thigh.R"}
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
        dist = np.full(n, np.inf)
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0 or name not in segs:
                continue
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co[idx] - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            dist[idx] = np.linalg.norm(p - u[:, None] * d, axis=1)
        far = dist > tol
        red = far & np.isin(dom, [names.index(x) for x in red_names if x in names])
        blue = far & np.isin(dom, [names.index(x) for x in blue_names if x in names])
        print(f"  {ob.name}: red={int(red.sum())} blue={int(blue.sum())}")

        def mk(name, rgb):
            m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
            m.diffuse_color = (*rgb, 1.0)
            return m

        me.materials.append(mk("HILITE_RED", (1.0, 0.02, 0.02)))
        me.materials.append(mk("HILITE_BLUE", (0.05, 0.3, 1.0)))
        ir, ib = len(me.materials) - 2, len(me.materials) - 1
        np_p = len(me.polygons)
        starts = np.empty(np_p, dtype=np.int32)
        totals = np.empty(np_p, dtype=np.int32)
        me.polygons.foreach_get("loop_start", starts)
        me.polygons.foreach_get("loop_total", totals)
        lv = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        red_c = np.add.reduceat(red[lv].astype(np.float32), starts)
        blue_c = np.add.reduceat(blue[lv].astype(np.float32), starts)
        mi = np.zeros(np_p, dtype=np.int32)
        tr = red_c * 2 >= totals
        tb = (blue_c * 2 >= totals) & ~tr
        mi[tr], mi[tb] = ir, ib
        me.polygons.foreach_set("material_index", mi)
        me.update()

    center = (lo_all + hi_all) / 2
    height = float(hi_all[2] - lo_all[2])
    width = float(max(hi_all[0] - lo_all[0], hi_all[1] - lo_all[1]))
    scale = max(height, width) * 1.08
    print(f"  bbox center={center} height={height:.3f} scale={scale:.3f}")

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
    bpy.context.scene.render.film_transparent = False
    bpy.context.scene.render.resolution_x = 900
    bpy.context.scene.render.resolution_y = 900
    bpy.context.scene.render.image_settings.file_format = "PNG"

    views = {
        "front": (Vector((0, -3, 0)), (np.pi / 2, 0, 0)),
        "back": (Vector((0, 3, 0)), (np.pi / 2, 0, np.pi)),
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
