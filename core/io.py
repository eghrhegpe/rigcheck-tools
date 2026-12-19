"""场景装载唯一实现：清空 → 导入 glTF → 取出主网格与骨架。

为什么单列：`load(path)` 曾在 6 个 anim/probe 脚本里各写一遍，差异只在
"要不要清 actions""要不要取消选中"——这类差异应该是**参数**，不是副本。
"""
import bpy


def _import_scene(path, reset_actions=False, deselect=False):
    """导入 `path` 到当前场景，返回场景对象列表（不选主网格）。"""
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    if reset_actions:
        for a in list(bpy.data.actions):
            bpy.data.actions.remove(a)
    bpy.ops.import_scene.gltf(filepath=path)
    objs = list(bpy.context.scene.objects)
    if deselect:
        for ob in bpy.context.selected_objects:
            ob.select_set(False)
    return objs


def load_rig(path, reset_actions=False, deselect=False):
    """导入 `path`，返回 (主网格, 骨架)；兼容旧单网格调用方。

    `reset_actions`：先清空 `bpy.data.actions`（导入带动画的 glb 前要清，否则旧动作残留）；
    `deselect`：导入后取消选中（导出/复制前要清，否则 `bpy.ops` 会带上选中集）。
    选网格口径改为 MeshScope(largest)：绑定到主骨架、顶点数最大（不再取对象列表第一个网格）；
    仅在场景里没有任何 Armature modifiers 时回退旧口径（首个 MESH/首个 ARMATURE）。
    """
    from core.mesh_scope import build_mesh_scope, MODE_LARGEST
    objs = _import_scene(path, reset_actions=reset_actions, deselect=deselect)
    scope = build_mesh_scope(objs, arm=None, mode=MODE_LARGEST)
    if scope.meshes and scope.armature is not None:
        return scope.meshes[0], scope.armature
    meshes = [x for x in objs if x.type == "MESH"]
    arms = [x for x in objs if x.type == "ARMATURE"]
    if not meshes or not arms:
        raise RuntimeError("load_rig: 场景缺少 MESH/ARMATURE: %s" % path)
    return meshes[0], arms[0]


def load_rig_scope(path, mode="all_bound", arm=None, reset_actions=False, deselect=False,
                   strict=False, allow_legacy_fallback=True):
    """导入 `path` 并返回角色级 MeshScope（默认全部绑定网格参与）。

    返回 `(scope, armature)`；scope 提供 meshes / mesh_groups / parts / source_hash / fingerprint。
    `strict=True` 时若作用域退化，抛 RigScopeError（code 为 NO_BOUND_MESH / AMBIGUOUS_RIG /
    EMPTY_SCOPE / LEGACY_FALLBACK）；`allow_legacy_fallback=True` 仅豁免 LEGACY_FALLBACK，
    其余退化仍显式失败。兼容调用保持默认 strict=False。
    """
    from core.mesh_scope import build_mesh_scope, diagnose_scope, RigScopeError
    objs = _import_scene(path, reset_actions=reset_actions, deselect=deselect)
    scope = build_mesh_scope(objs, arm=arm, mode=mode)
    issues = diagnose_scope(scope, objs)
    scope.diagnostics = issues
    if strict:
        fatal = [i for i in issues
                 if not (i["code"] == "LEGACY_FALLBACK" and allow_legacy_fallback)]
        if fatal:
            raise RigScopeError(fatal[0]["code"], issues)
    return scope, scope.armature


def load_rig_dom(path, reset_actions=False, deselect=False):
    """`load_rig` + 逐顶点主导骨（`core.rig.dominants`）。返回 (mesh, armature, dom)。"""
    from core.rig import dominants
    o, ao = load_rig(path, reset_actions=reset_actions, deselect=deselect)
    return o, ao, dominants(o)
