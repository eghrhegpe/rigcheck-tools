"""tools/viewer/smart_render.py — ARP AI 三视图渲染器（smart_metarig 流程第 1 步）

对生成件网格按 ARP `_screenshot_char`（auto_rig_smart.py:2933）的相机公式
出 front/side/top 三张 256×256 正交 JPG + bbox.json，供 smart_joints.py
反解 3D 关节坐标。

坐标系约定（复刻 ARP）：
  角色归一化到 +Z 上、面向 -Y（Blender 惯例，ARP 训练输入）。
  front 相机在 -Y 远端看 +Y，side 在 +X 远端看 -X，top 在 +Z 高空看 -Z。
  ortho_scale = 面内最长边 × margin(1.05)。

跑法（blender 5.2，--factory-startup）：
  blender -b --factory-startup -P _rigcheck\\tools/viewer/smart_render.py -- \
      --in <obj> --outdir <绝对路径> [--weld 0.0001] [--yaw 180]
--yaw 180 = 导入后按 stageA 惯例转正（rx90,rz90，角色面朝 +Y），
再绕 Z 转 180° 面朝 -Y 供 ARP 推理；joints.json 输出 ARP 帧坐标，
smart_metarig.py 负责转回 stageA 帧。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import bpy
import json
import math
import os
import sys
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from tools.viewer import render_common as RC  # noqa: E402  出图/相机唯一实现（T2b）
from core.obj_import import import_obj_welded  # noqa: E402

argv = _argv()


def _req(name):
    """取必需参数；漏参给用法提示后以 rc=2 退出（R38-F55：argv.index 漏参原本抛
    ValueError 裸 traceback，Blender 下打印全堆栈、退出码也不是约定的 2）。"""
    if name not in argv:
        print(f"用法：blender -b --factory-startup -P tools/viewer/smart_render.py -- "
              f"--in <obj|glb> --outdir <绝对路径> [--weld 0.0001] [--yaw 180]")
        print(f"缺必需参数 {name}")
        sys.exit(2)
    return argv[argv.index(name) + 1]


IN = _req("--in")
OUTDIR = _req("--outdir")
WELD = float(argv[argv.index("--weld") + 1]) if "--weld" in argv else 0.0001
YAW_DEG = float(argv[argv.index("--yaw") + 1]) if "--yaw" in argv else 180.0
MARGIN = 1.05
RES = 256
import os as _os
from infrastructure.registry import limits as LIM
RES=int(_os.environ.get('SMART_RES','256'))
COLOR=_os.environ.get('SMART_COLOR')

# ---------- 导入 + 焊接 + 转正（与 stageA_place.py 相同惯例） ----------
mesh = import_obj_welded(IN, WELD)
mesh.rotation_euler = (math.radians(90), 0, math.radians(90))
bpy.ops.object.transform_apply(rotation=True)
if YAW_DEG:
    mesh.rotation_euler = (0, 0, math.radians(YAW_DEG))
    bpy.ops.object.transform_apply(rotation=True)

zs = [(mesh.matrix_world @ v.co).z for v in mesh.data.vertices]
print(f"[smart_render] verts={len(mesh.data.vertices)} z[{min(zs):.3f},{max(zs):.3f}]")
if LIM.over("smart_render", "z_range_m", max(zs) - min(zs)) or LIM.over("smart_render", "z_min_m", min(zs)):
    print("[smart_render] WARN: 网格不像站立角色（z 范围异常），检查 --yaw")

# ---------- bbox（ARP 公式，auto_rig_smart.py:2942-2965） ----------
bb = [mesh.matrix_world @ Vector(v) for v in mesh.bound_box]
x1, x2 = min(p.x for p in bb), max(p.x for p in bb)
y1, y2 = min(p.y for p in bb), max(p.y for p in bb)
z1, z2 = min(p.z for p in bb), max(p.z for p in bb)
dim_x, dim_y, dim_z = abs(x2 - x1), abs(y2 - y1), abs(z2 - z1)
midx, midy, midz = (x1 + x2) * 0.5, (y1 + y2) * 0.5, (z1 + z2) * 0.5
larger_dim = max(dim_x, dim_z)          # front 视图跨度
larger_dimy = max(dim_y, dim_z)         # side 视图跨度
larger_dimtop = max(dim_y, dim_x)       # top 视图跨度
lower_y, greater_x, greater_z = y1, x2, z2

# ---------- 渲染环境：Workbench 单色 + 胶片透明 ----------
scn = bpy.context.scene
scn.render.engine = 'BLENDER_WORKBENCH'
scn.display.shading.light = 'STUDIO'
scn.display.shading.color_type = 'TEXTURE' if _os.environ.get('SMART_COLOR') else 'SINGLE'
scn.display.shading.show_cavity = True
scn.render.film_transparent = True
scn.render.resolution_x = RES
scn.render.resolution_y = RES
scn.render.resolution_percentage = 100
scn.render.image_settings.file_format = 'JPEG'
scn.render.image_settings.quality = 98

# ---------- 相机（ARP 公式，auto_rig_smart.py:2974-3071） ----------
cam, cam_data = RC.create_ortho_cam(scn, "smart_cam")
cam_data.clip_end = 50000


def shoot(name, location, rotation, ortho_scale):
    cam.location = location
    cam.rotation_euler = rotation
    cam_data.ortho_scale = ortho_scale
    bpy.context.view_layer.update()
    path = os.path.join(OUTDIR, name + ".jpg")
    RC.render_to(scn, path, guard=False)
    print(f"[smart_render] {name}: cam=({location[0]:.2f},{location[1]:.2f},{location[2]:.2f}) "
          f"ortho={ortho_scale:.3f} -> {path}")


shoot("front", (midx, lower_y - dim_y * 10, midz), (math.pi / 2, 0, 0), larger_dim * MARGIN)
shoot("side", (greater_x + dim_x * 10, midy, midz), (math.pi / 2, 0, math.pi / 2), larger_dimy * MARGIN)
shoot("top", (midx, midy, greater_z + dim_z * 10), (0, 0, 0), larger_dimtop * MARGIN)

bbox = {
    "midx": midx, "midy": midy, "midz": midz,
    "x1": x1, "x2": x2, "y1": y1, "y2": y2, "z1": z1, "z2": z2,
    "dim_x": dim_x, "dim_y": dim_y, "dim_z": dim_z,
    "larger_dim": larger_dim, "larger_dimy": larger_dimy,
    "larger_dimtop": larger_dimtop,
    "margin": MARGIN, "res": RES, "yaw": YAW_DEG,
    "source": os.path.abspath(IN),
}
write_json(os.path.join(OUTDIR, "bbox.json"), bbox, indent=2)
print(f"[smart_render] bbox.json -> {OUTDIR}")
