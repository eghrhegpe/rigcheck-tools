"""场景装载唯一实现：清空 → 导入 glTF → 取出主网格与骨架。

为什么单列：`load(path)` 曾在 6 个 anim/probe 脚本里各写一遍，差异只在
"要不要清 actions""要不要取消选中"——这类差异应该是**参数**，不是副本。
"""
import bpy


def load_rig(path, reset_actions=False, deselect=False):
    """导入 `path`，返回 (mesh, armature)。

    `reset_actions`：先清空 `bpy.data.actions`（导入带动画的 glb 前要清，否则旧动作残留）；
    `deselect`：导入后取消选中（导出/复制前要清，否则 `bpy.ops` 会带上选中集）。
    """
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    if reset_actions:
        for a in list(bpy.data.actions):
            bpy.data.actions.remove(a)
    bpy.ops.import_scene.gltf(filepath=path)
    objs = bpy.context.scene.objects
    o = [x for x in objs if x.type == "MESH"][0]
    ao = [x for x in objs if x.type == "ARMATURE"][0]
    if deselect:
        for ob in bpy.context.selected_objects:
            ob.select_set(False)
    return o, ao


def load_rig_dom(path, reset_actions=False, deselect=False):
    """`load_rig` + 逐顶点主导骨（`core.rig.dominants`）。返回 (mesh, armature, dom)。"""
    from core.rig import dominants
    o, ao = load_rig(path, reset_actions=reset_actions, deselect=deselect)
    return o, ao, dominants(o)
