"""tools/part/fbx_to_obj.py — FBX（四边面默认导出）→ 焊后 OBJ，供工具链消费（docs/714）

用法（cwd 任意，Blender 5.2+）：
  blender -b --factory-startup -P _rigcheck\\tools/part/fbx_to_obj.py -- <in.fbx> <out.obj>

背景：FBX 是 Kaydara 二进制，纯 stdlib 读不了；工具链（status_scan/part_peek/
变体页）只认 OBJ/GLB。本工具用 Blender 的 bpy.ops.import_scene.fbx 解析，再
wm.obj_export 导出——导出时保留四边面（不三角化）、**保留 UV（vt）**、
关闭法线/材质，拿到的是「白模几何 + 生成端原生 UV」。

2026-12-07：export_uv 从 False 改为 True。旧口径「纯白模几何」把 UV 丢在转换这一步，
而 UV 是生成端原生数据（Tripo 网页展 UV 后导出的 FBX 自带 UV），丢了之后
uv_peek/g1gate 只能读到 vt=0，白模和 UV 件的读数分不出来（甜品店服头4/下2 实测）。
不带 UV 的 FBX 导出后仍无 vt，几何口径不变。

实测（docs/714）：四版 Tripo P2 的 FBX 转出 OBJ 与原 OBJ 焊后拓扑逐项一致
（面数 / tri+quad / 尺寸 / 连通块 / 边界边 / 非流形），FBX 导出自带焊接，
转出的 OBJ 重合顶点 0——比原 OBJ 少 6k–8k 未焊点。

轴变换：FBX 导入后按 FBX 内记录的轴信息处理；导出用 NEGATIVE_Z forward /
Y up 抵消，实测包围盒与原 OBJ 一致（docs/714 第三节）。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
import bpy
import os
import sys

argv = _argv()
if len(argv) < 2:
    print("用法: blender -b --factory-startup -P tools/part/fbx_to_obj.py -- <in.fbx> <out.obj>",
          file=sys.stderr)
    raise SystemExit(2)          # rc=2 才是硬失败（SystemExit(字符串) 会退成 1 假绿）
src, dst = os.path.abspath(argv[0]), os.path.abspath(argv[1])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
print("IMPORT meshes=%d polys=%d verts=%d" % (
    len(meshes),
    sum(len(m.data.polygons) for m in meshes),
    sum(len(m.data.vertices) for m in meshes)))

os.makedirs(os.path.dirname(dst), exist_ok=True)
bpy.ops.wm.obj_export(
    filepath=dst,
    export_selected_objects=False,
    export_uv=True,                   # 保留生成端原生 UV（2026-12-07 修：丢 vt 会让 UV 件读成白模）
    export_normals=False,
    export_materials=False,
    export_triangulated_mesh=False,   # 保留四边面，与原 OBJ 同口径
    apply_modifiers=False,
    global_scale=1.0,
    forward_axis="NEGATIVE_Z",        # Blender -> OBJ 标准轴，抵消 FBX 导入轴变换
    up_axis="Y",
)
print("EXPORT", dst, os.path.getsize(dst))
