"""core/workbench.py — Workbench 正交顶点色出图的共用场景设置（唯一实现在本模块，纯 Python + bpy 场景对象）。

2026-12-20：`use_vertex_color` 从 mesh/mesh_tint.py 下沉到 core（mesh_tint 保留同名转发）——
它只是「scene.display.shading 切 VERTEX 着色」的环境设置，不依赖 mesh 领域任何东西；
放在 mesh 里会让 core 反向 import 领域（被依赖方向契约冻结的越界边）。
"""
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


def use_vertex_color(scene, flat=False):
    """切 Workbench 到 VERTEX 着色（调用前要确认 scene.render.engine 已设）

    `view_transform="Standard"`：默认 AgX/Filmic 会把纯色压灰压暗，色块图会看不出区别。"""
    sh = scene.display.shading
    sh.color_type = "VERTEX"
    sh.light = "FLAT" if flat else "STUDIO"
    # 用枚举先问一句，不靠 try/except 吞：老版本 Blender 没有 Standard 时要知道自己没切成
    try:
        prop = scene.view_settings.bl_rna.properties["view_transform"]
        ok = "Standard" in [i.identifier for i in prop.enum_items]
    except (KeyError, AttributeError):
        ok = True                      # 拿不到枚举就别挡道，按原样赋
    if ok:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"


def setup_vertex_color_ortho(scene, scale, name="ORTHO", size=900):
    """建正交相机、切 Workbench+顶点色并设 1:1 PNG 输出；返回相机对象。"""
    import bpy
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