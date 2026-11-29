"""pose_render.py — 把资产摆到指定动作的指定帧，用正交相机渲前/后/右三张

    blender -b asset.blend -P pose_render.py -- --action Wave --frame 21 --outdir _rigcheck/reports --tag v4_wave21

用途：探针给的是毫米数字，看不出"到底好不好看"。这个脚本只干一件事——把那一帧渲出来。
Workbench + MATERIAL 颜色，不布光，几秒出图；取景按包围盒，三视图同一标尺，可前后对比。
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_armature, mesh_children, bind_action  # noqa: E402


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            if i + 1 < len(a) and not a[i + 1].startswith("--"):
                kv[a[i].lstrip("-")] = a[i + 1]
                i += 2
            else:
                kv[a[i].lstrip("-")] = "1"
                i += 1
        else:
            i += 1
    return kv


def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "pose")
    view_names = o.get("views", "front,back,right").split(",")

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)

    act_name = o.get("action")
    frame = int(o.get("frame", 1))
    if act_name:
        act = bpy.data.actions.get(act_name)
        if act is None:
            print(f"NO_ACTION {act_name}  have={[a.name for a in bpy.data.actions]}")
            return 2
        bind_action(arm, act)
        bpy.context.scene.frame_set(frame)
        print(f"ACTION {act_name} frame={frame}")
    else:
        print("REST pose")

    # 变形后的包围盒（先让 depsgraph 求值，否则拿的是静息位置）
    dg = bpy.context.evaluated_depsgraph_get()
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for ob in meshes:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(ob.matrix_world)
        co = co @ mw[:3, :3].T + mw[:3, 3]
        lo = np.minimum(lo, co.min(0))
        hi = np.maximum(hi, co.max(0))
        oe.to_mesh_clear()

    center = (lo + hi) / 2
    height = float(hi[2] - lo[2])
    width = float(max(hi[0] - lo[0], hi[1] - lo[1]))
    scale = max(height, width) * 1.08
    print(f"bbox center=({center[0]:.3f},{center[1]:.3f},{center[2]:.3f}) "
          f"h={height:.3f} w={width:.3f} scale={scale:.3f}")

    cam_data = bpy.data.cameras.new("ORTHO")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = scale
    cam = bpy.data.objects.new("ORTHO", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.display.shading.show_cavity = False
    sc.render.film_transparent = False
    sc.render.resolution_x = 900
    sc.render.resolution_y = 900
    sc.render.image_settings.file_format = "PNG"

    views = {
        "front": (Vector((0, -3, 0)), (np.pi / 2, 0, 0)),
        "back": (Vector((0, 3, 0)), (np.pi / 2, 0, np.pi)),
        "right": (Vector((3, 0, 0)), (np.pi / 2, 0, np.pi / 2)),
        "left": (Vector((-3, 0, 0)), (np.pi / 2, 0, -np.pi / 2)),
    }
    for vname in view_names:
        offset, rot = views[vname]
        cam.location = Vector((center[0], center[1], center[2])) + offset
        cam.rotation_euler = rot
        sc.render.filepath = os.path.join(outdir, f"{tag}_{vname}.png")
        bpy.ops.render.render(write_still=True)
        print(f"RENDER {sc.render.filepath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
