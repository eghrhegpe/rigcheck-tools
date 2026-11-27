"""expr_render.py — 拨动资产自带的“表情控制器”自定义属性并渲图

    blender -b x.blend -P expr_render.py -- --ctrl DeepSeek_ExpressionControls \
        --set "blink=1,smile=1" --out _rigcheck/reports/x_smile.png [--face 1] [--res 1440x1800]

用途：这类 MMD 风格资产的表情全在形态键 + 驱动器上，命令行拨属性就能看见效果，
不必开 GUI 一个个点。--face 会复制场景相机、对准头部做特写（正交，标尺按头顶 22cm 算）。
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Vector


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


def eval_points(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in objs:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        n = len(me.vertices)
        if n:
            co = np.empty(n * 3)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            mw = np.array(ob.matrix_world)
            pts.append(co @ mw[:3, :3].T + mw[:3, 3])
        oe.to_mesh_clear()
    return np.concatenate(pts) if pts else np.zeros((0, 3))


def main():
    o = opts()
    out = o.get("out")
    if not out:
        print("need --out")
        return 2
    out = os.path.abspath(out)

    ctrl = bpy.data.objects.get(o.get("ctrl", ""))
    sets = {}
    for kvp in o.get("set", "").split(","):
        if "=" in kvp:
            k, v = kvp.split("=", 1)
            sets[k.strip()] = float(v)
    if sets and ctrl is None:
        print(f"NO_CTRL  have empties: {[e.name for e in bpy.data.objects if e.type == 'EMPTY'][:8]}")
        return 2
    for k, v in sets.items():
        try:
            ctrl[k] = v
        except KeyError:
            print(f"WARN 控制器无属性 {k}")

    # 驱动要下一帧才求值
    bpy.context.scene.frame_set(bpy.context.scene.frame_current)
    bpy.context.view_layer.update()
    vals = {k: round(ctrl[k], 3) for k in sets} if sets else {}
    print(f"SET {vals}")

    for name in [x.strip() for x in o.get("hide", "").split(",") if x.strip()]:
        ob = bpy.data.objects.get(name)
        if ob is None:
            print(f"WARN 无此物体 {name}")
        else:
            ob.hide_render = True
            print(f"HIDE {ob.name}")

    res = o.get("res")
    if res:
        w, h = res.lower().split("x")
        bpy.context.scene.render.resolution_x = int(w)
        bpy.context.scene.render.resolution_y = int(h)

    if o.get("face"):
        ms = [ob for ob in bpy.data.objects if ob.type == "MESH" and not ob.hide_render]
        pts = eval_points(ms)
        zmax = pts[:, 2].max()
        head = pts[pts[:, 2] > zmax - 0.22]
        center = (head.min(0) + head.max(0)) / 2
        span = float(max(np.ptp(head[:, 0]), np.ptp(head[:, 2]))) if len(head) else 0.3
        base = bpy.context.scene.camera
        cam = base.copy()
        cam.data = base.data.copy()
        cam.name = "FACE_CAM"
        bpy.context.scene.collection.objects.link(cam)
        fwd = (Vector(center) - base.location).normalized()
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = span * 1.35
        cam.location = Vector(center) - fwd * 1.2
        cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.camera = cam
        print(f"FACE center=({center[0]:.3f},{center[1]:.3f},{center[2]:.3f}) span={span:.3f}")

    sc = bpy.context.scene
    sc.render.filepath = out
    sc.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
    print(f"RENDER {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
