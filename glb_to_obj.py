"""glb_to_obj.py — 交付 GLB → 开发阶段 OBJ（保留 UV），补齐缺 OBJ 的三问件。

用法（cwd 任意，Blender 5.2+）：
  blender -b --factory-startup -P _rigcheck\\glb_to_obj.py -- <in.glb> <out.obj>

背景（2026-12-04，docs/750）：判读页 three 视图希望开发阶段统一素材库为 OBJ，
但 35 条三问读数里 6 条有同源 GLB 却缺同 stem OBJ（全是 *_sym_animated 绑定工作区件）。
这 5 个 GLB 都带 TEXCOORD_0 + 骨架 + 动作；OBJ 格式不存骨架/动画，本工具只取**静态几何 + UV**，
供 obj_peek / obj_three / 判读页开发视图消费——动作仍以原 GLB 为准，不拿 OBJ 冒充交付件。

轴口径：与 fbx_to_obj.py 一致（forward_axis=NEGATIVE_Z, up_axis=Y），让导出的 OBJ
与项目里 Tripo 原始 OBJ 同系；glTF 导入 Blender 后是 Z-up，OBj 导出转回 Y-up。

实测见 docs/750：5 件转出 OBJ 的顶点数 / vt 数 / 岛数与 GLB 读数对齐，obj_three 可直接吃。
"""
import bpy
import os
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if len(argv) < 2:
    print("用法: blender -b --factory-startup -P glb_to_obj.py -- <in.glb> <out.obj>", file=sys.stderr)
    raise SystemExit(2)   # run.py 只拦 rc≥2；字符串 SystemExit 是 rc=1，会被当成功（docs/218）
src, dst = os.path.abspath(argv[0]), os.path.abspath(argv[1])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not meshes:
    print("GLB 无 MESH: " + src, file=sys.stderr)
    raise SystemExit(2)
print("IMPORT meshes=%d polys=%d verts=%d" % (
    len(meshes),
    sum(len(m.data.polygons) for m in meshes),
    sum(len(m.data.vertices) for m in meshes)))
uv_layers = {len(m.data.uv_layers) for m in meshes}
print("UV layers per mesh:", sorted(uv_layers))

os.makedirs(os.path.dirname(dst), exist_ok=True)
bpy.ops.wm.obj_export(
    filepath=dst,
    export_selected_objects=False,
    export_uv=True,                       # 开发阶段判读要 UV，必须带出 vt
    export_normals=True,
    export_materials=False,               # 材质走 uvmap 分色图，不依赖 mtl
    export_triangulated_mesh=False,       # 保留原拓扑
    apply_modifiers=True,                 # 骨架静态姿势烘进几何；动作不进 OBJ
    global_scale=1.0,
    forward_axis="NEGATIVE_Z",
    up_axis="Y",
)
print("EXPORT", dst, os.path.getsize(dst))
