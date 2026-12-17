# -*- coding: utf-8 -*-
"""smart_metarig / smart_render 共用：空场景导入 OBJ、焊点并可选统一法线。"""
from __future__ import annotations


def import_obj_welded(path, weld, *, fix_normals=False):
    """read_factory_settings(empty) → obj_import → 选中导入网格 → 焊点；返回该 mesh 对象。"""
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    mesh = bpy.context.selected_objects[0]
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=weld)
    if fix_normals:
        try:
            bpy.ops.mesh.normals_make_consistent(inside=False)
        except Exception as e:
            print(f"[normals] skipped: {e}")
    bpy.ops.object.mode_set(mode="OBJECT")
    return mesh
