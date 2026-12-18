# -*- coding: utf-8 -*-
"""视图/相机共享原语：按包围盒定视图轴、正交机位与正交相机创建。"""
from __future__ import annotations


def view_setup(V):
    """按包围盒定轴出机位：最长轴=身高(up)、次长=臂展(span)、最短=身体厚度(depth)。

    角色面朝 +depth。接受 tuple 或 mathutils.Vector（只做下标访问）。
    """
    from mathutils import Vector
    lo = Vector((min(v[0] for v in V), min(v[1] for v in V), min(v[2] for v in V)))
    hi = Vector((max(v[0] for v in V), max(v[1] for v in V), max(v[2] for v in V)))
    c = (lo + hi) / 2.0
    ext = hi - lo
    order = sorted(range(3), key=lambda i: -ext[i])
    ax = []
    for pos in range(3):
        v = Vector((0.0, 0.0, 0.0))
        v[order[pos]] = 1.0
        ax.append(v)
    up, span, depth = ax
    views = {"front": depth, "back": -depth, "left": span,
             "right": -span, "top": up, "bottom": -up}
    return c, ext[order[0]], views, up


def place_cam(cam, c, d, dist, up):
    """机位：相机沿 +d 方向放到 c+d*dist，光轴指向 c，图像上方向 = 世界 +Z（顶/底视图改 +Y）。"""
    from mathutils import Matrix, Vector
    zc = d.normalized()                       # 相机 +Z（朝后）
    up = Vector(up)
    if abs(zc.dot(up)) > 0.99:                # 顶/底视图：换一根与光轴不平行的上方向
        up = Vector((0.0, 1.0, 0.0)) if abs(zc.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    xc = up.cross(zc).normalized()
    yc = zc.cross(xc).normalized()
    m = Matrix((xc, yc, zc)).transposed().to_4x4()
    m.translation = c + zc * dist
    cam.matrix_world = m


def aim_at(obj, target, up="Y", *, quat=False):
    """让 obj 的 -Z 光轴指向世界系 target（相机/灯光通用）。

    原式在 16 个脚本里各写一遍 `(target - obj.location).to_track_quat("-Z", up)`；
    俯视等退化视角需由调用方传不同的 up（如 "X"）。
    """
    from mathutils import Vector
    q = (Vector(target) - obj.location).to_track_quat("-Z", up)
    if quat:
        obj.rotation_quaternion = q
    else:
        obj.rotation_euler = q.to_euler()


def new_ortho_camera(sc=None, name="c"):
    """建一台正交相机并挂到场景；clip_start/end 按小场景探针固定 1e-4/100。"""
    import bpy
    sc = bpy.context.scene if sc is None else sc
    cam_d = bpy.data.cameras.new(name)
    cam_d.type = "ORTHO"
    cam_d.clip_start = 1e-4
    cam_d.clip_end = 100.0
    cam = bpy.data.objects.new(name, cam_d)
    bpy.context.collection.objects.link(cam)
    sc.camera = cam
    return cam
