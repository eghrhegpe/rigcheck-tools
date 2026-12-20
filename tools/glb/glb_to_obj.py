"""glb_to_obj.py — GLB → 开发阶段 OBJ（保留 UV），按需转档，不建库。

用法（cwd 任意，Blender 5.2+）：
  blender -b --factory-startup -P _rigcheck\\glb_to_obj.py -- <in.glb> [out.obj]

不给 out.obj 时输出到同目录同 stem 的 .obj。重复调用同内容 no-op（临时文件比对 + 原子落盘），
不刷新目标 mtime，避免误触发按 mtime 缓存的下游（viewer_serve.py 的 obj_three）。

定位（2026-12-04，docs/750）：与 tools/part/fbx_to_obj.py 同级的按需转档工具——用户给什么格式就当场
转成 OBJ 用什么，不维护 OBJ 库。库无消费者，且会与权威 GLB 分叉出两套事实（与 genintake
对 FBX 的处理同源）。OBJ 只服务 obj_peek / obj_three / 变体页等素模判读；动作与内嵌贴图
仍以原 GLB 为准，不拿 OBJ 冒充交付件。

轴口径：与 tools/part/fbx_to_obj.py 一致（forward_axis=NEGATIVE_Z, up_axis=Y），让导出的 OBJ
与项目里 Tripo 原始 OBJ 同系；glTF 导入 Blender 后是 Z-up，OBJ 导出转回 Y-up。

实测见 docs/750：5 件转出 OBJ 的顶点数 / vt 数 / 岛数与 GLB 读数对齐，obj_three 可直接吃。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import os
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if not 1 <= len(argv) <= 2:
    print("用法: blender -b --factory-startup -P glb_to_obj.py -- <in.glb> [out.obj]", file=sys.stderr)
    raise SystemExit(2)   # run.py 只拦 rc≥2；字符串 SystemExit 是 rc=1，会被当成功（docs/218）
src = os.path.abspath(argv[0])
dst = os.path.abspath(argv[1] if len(argv) == 2 else os.path.splitext(src)[0] + ".obj")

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
tmp = dst + ".tmp%d" % os.getpid()        # 先写临时文件：同内容 no-op、失败不留半个 OBJ
bpy.ops.wm.obj_export(
    filepath=tmp,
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


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


payload = _read_bytes(tmp)
old = _read_bytes(dst) if os.path.isfile(dst) else None
if old == payload:
    os.unlink(tmp)
    print("NOOP", dst, len(payload))       # 内容一致就不碰 mtime（按 mtime 缓存的下游不会被误触发）
else:
    os.replace(tmp, dst)                   # 原子替换，防半截文件
    print("EXPORT", dst, len(payload))
