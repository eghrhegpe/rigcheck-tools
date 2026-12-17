# -*- coding: utf-8 -*-
"""cloth_sim / render_poke 共用 Workbench/EEVEE 棚拍场景：背景、面光、目标空物体与正交相机。"""
from __future__ import annotations


def setup_poke_studio(sc, *, ortho, bg=(0.05, 0.05, 0.06, 1), resolution=(560, 620),
                      light_location=(-1.2, -1.4, 1.7), camera_location=(0, -1.2, 0.475),
                      target_location=(0, 0, 0.475)):
    """建背景世界 + 140W 面光（朝躯干空物体）+ 正交相机，返回相机。"""
    import bpy
    sc.render.engine = "BLENDER_EEVEE"
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = bg
    sc.world = w
    ld = bpy.data.lights.new("k", "AREA")
    ld.energy = 140
    ld.size = 2.0
    lo = bpy.data.objects.new("k", ld)
    sc.collection.objects.link(lo)
    lo.location = light_location
    e = bpy.data.objects.new("e", None)
    e.location = (0, 0, 0.48)
    sc.collection.objects.link(e)
    c2 = lo.constraints.new("TRACK_TO")
    c2.target = e
    c2.track_axis = "TRACK_NEGATIVE_Z"
    c2.up_axis = "UP_Y"
    cam_d = bpy.data.cameras.new("c")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = ortho
    cam = bpy.data.objects.new("c", cam_d)
    sc.collection.objects.link(cam)
    tgt = bpy.data.objects.new("t", None)
    tgt.location = target_location
    sc.collection.objects.link(tgt)
    c = cam.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    cam.location = camera_location
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = resolution
    return cam
