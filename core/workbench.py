"""core/workbench.py — Workbench 正交顶点色出图的共用场景设置。"""
from __future__ import annotations

import math

ORTHO_VIEWS = {
    "front": ((0.0, -3.0, 0.0), (math.pi / 2, 0.0, 0.0)),
    "back": ((0.0, 3.0, 0.0), (math.pi / 2, 0.0, math.pi)),
    "left": ((-3.0, 0.0, 0.0), (math.pi / 2, 0.0, -math.pi / 2)),
    "right": ((3.0, 0.0, 0.0), (math.pi / 2, 0.0, math.pi / 2)),
}


def ortho_views(names=("front", "back", "left", "right")):
    """返回指定视图名对应的 (相机偏移, 旋转欧拉) 预设字典（保持传入顺序）。"""
    return {k: ORTHO_VIEWS[k] for k in names}


def setup_vertex_color_ortho(scene, scale, name="ORTHO", size=900):
    """建正交相机、切 Workbench+顶点色并设 1:1 PNG 输出；返回相机对象。"""
    import bpy
    from mesh.mesh_tint import use_vertex_color
    cam_data = bpy.data.cameras.new(name)
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = scale
    cam = bpy.data.objects.new(name, cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    use_vertex_color(scene, flat=True)
    scene.display.shading.show_cavity = False
    scene.render.resolution_x = size
    scene.render.resolution_y = size
    scene.render.image_settings.file_format = "PNG"
    return cam
