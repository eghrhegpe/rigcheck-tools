"""core/edit_select.py — 进入 Blender 网格编辑模式的共用选择准备。"""
from __future__ import annotations


def enter_edge_edit(mesh):
    """只留该件选中、切到 EDGE 选择模式并进入编辑模式，清空当前选择。"""
    import bpy
    bpy.context.view_layer.objects.active = mesh
    for o in bpy.data.objects:
        if o.select_get() and o != mesh and o.type == "MESH":
            o.select_set(False)
    mesh.select_set(True)
    bpy.context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")



def activate_only(obj):
    """视口内只选中并激活 obj（进入编辑模式前的统一准备）。"""
    import bpy
    for o in bpy.context.view_layer.objects:
        o.select_set(o is obj)
    bpy.context.view_layer.objects.active = obj
