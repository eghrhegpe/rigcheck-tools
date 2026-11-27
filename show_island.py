"""show_island.py — 只把「某个连通块」涂红，其余灰色，四视图渲染

    blender -b asset.blend -P show_island.py -- --outdir DIR --tag isl --rank 1

--rank 按顶点数从大到小排（0 = 最大块，也就是身体；1 = 第二大的孤岛）。
用于回答「这块到底是什么」——数字分不出来的东西，图能分。
"""
import sys

import bpy
import numpy as np
from mathutils import Vector


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    i = 0
    while i < len(a):
        k = a[i].lstrip("-")
        if i + 1 < len(a) and not a[i + 1].startswith("--"):
            kv[k] = a[i + 1]
            i += 2
        else:
            kv[k] = True
            i += 1
    return kv


def mesh_children(arm):
    return [ob for ob in bpy.data.objects if ob.type == "MESH"
            and any(m.type == "ARMATURE" and getattr(m, "object", None) == arm for m in ob.modifiers)]


def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "island")
    rank = int(o.get("rank", 1))

    arm = next((a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)), None)
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        lo = np.minimum(lo, co.min(0))
        hi = np.maximum(hi, co.max(0))
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)

        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in ed:
            ra, rb = find(int(a)), find(int(b))
            if ra != rb:
                parent[rb] = ra
        roots = np.array([find(i) for i in range(n)], dtype=np.int64)
        uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
        order = np.argsort(-cnt)
        pick = int(order[rank])
        sel = inv == pick
        zs = co[sel, 2]
        print(f"  {ob.name} rank={rank} verts={int(cnt[pick])} "
              f"z=[{zs.min() * 1000:.0f},{zs.max() * 1000:.0f}]mm "
              f"x=[{co[sel, 0].min() * 1000:.0f},{co[sel, 0].max() * 1000:.0f}] "
              f"y=[{co[sel, 1].min() * 1000:.0f},{co[sel, 1].max() * 1000:.0f}]")

        me.materials.clear()
        grey = bpy.data.materials.new("CTX")
        grey.diffuse_color = (0.62, 0.62, 0.62, 1.0)
        red = bpy.data.materials.new("PICK")
        red.diffuse_color = (0.95, 0.12, 0.12, 1.0)
        me.materials.append(grey)
        me.materials.append(red)
        np_p = len(me.polygons)
        starts = np.empty(np_p, dtype=np.int32)
        totals = np.empty(np_p, dtype=np.int32)
        me.polygons.foreach_get("loop_start", starts)
        me.polygons.foreach_get("loop_total", totals)
        lv = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        c = np.add.reduceat(sel[lv].astype(np.float32), starts)
        mi = np.where(c * 2 >= totals, 1, 0).astype(np.int32)
        me.polygons.foreach_set("material_index", mi)
        me.update()

    center = (lo + hi) / 2
    scale = max(float(hi[2] - lo[2]), float(hi[0] - lo[0]), float(hi[1] - lo[1])) * 1.08
    cam_data = bpy.data.cameras.new("O")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = scale
    cam = bpy.data.objects.new("O", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
    bpy.context.scene.display.shading.light = "STUDIO"
    bpy.context.scene.display.shading.color_type = "MATERIAL"
    bpy.context.scene.display.shading.show_cavity = False
    bpy.context.scene.render.resolution_x = 900
    bpy.context.scene.render.resolution_y = 900
    bpy.context.scene.render.image_settings.file_format = "PNG"

    for vname, (off, rot) in {
        "front": (Vector((0, -3, 0)), (np.pi / 2, 0, 0)),
        "back": (Vector((0, 3, 0)), (np.pi / 2, 0, np.pi)),
        "left": (Vector((-3, 0, 0)), (np.pi / 2, 0, -np.pi / 2)),
    }.items():
        cam.location = Vector((center[0], center[1], center[2])) + off
        cam.rotation_euler = rot
        bpy.context.scene.render.filepath = f"{outdir}/{tag}_{vname}.png"
        bpy.ops.render.render(write_still=True)
        print(f"RENDER {bpy.context.scene.render.filepath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
