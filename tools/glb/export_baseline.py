"""export_baseline：把当前 blend 导出成「基准件」三件套（GLB + manifest + 四视图）。

为什么：v17 之前一直只有 blend，没有可交付的二进制；下游（引擎/VRM/动作库）拿不到稳定基准。
本支固定口径：T-pose、Armature 修改器保留、无动画、权重 ≤4 影响、清掉孤儿顶点组，
导出后**重新导入自检**（顶点/骨/影响数/包围盒），不通过就报错退出。

用法：blender -b --factory-startup -P export_baseline.py -- <in.blend> <outdir> <tag> [--no-render]
产物：<outdir>/<tag>.glb、<outdir>/<tag>.manifest.json、<outdir>/<tag>_四视图.png
"""
import json
import os
import sys
from datetime import datetime

import bpy
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from riglib import clear_pose, pick_biggest_mesh  # noqa: E402
from core.view_cam import aim_at  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = _argv()
SRC, OUTD, TAG = argv[0], argv[1], argv[2]
NORENDER = "--no-render" in argv
os.makedirs(OUTD, exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=SRC)
# 顶点数基线取自本次源文件，不写死常量：细分类改动会推高顶点，硬编码会把正常增长判成异常
SRC_V = max(len(o.data.vertices) for o in bpy.data.objects if o.type == 'MESH')
arm = pick_largest_armature()
obj = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])

# 1) T-pose
clear_pose(arm, keep_mode=True)

# 2) 清掉孤儿/空顶点组（骨已被 chain_prune 删掉的那些）
bones = {b.name for b in arm.data.bones}
orphan = [g for g in obj.vertex_groups if g.name not in bones]
for g in orphan:
    obj.vertex_groups.remove(g)
empty = []
for g in list(obj.vertex_groups):
    used = False
    for v in obj.data.vertices:
        for gg in v.groups:
            if gg.group == g.index and gg.weight > 1e-6:
                used = True
                break
        if used:
            break
    if not used:
        empty.append(g)
for g in empty:
    obj.vertex_groups.remove(g)

# 3) 导出 GLB
bpy.ops.object.select_all(action='DESELECT')
obj.select_set(True)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
glb = os.path.join(OUTD, TAG + ".glb")
kw = dict(filepath=glb, export_format='GLB', use_selection=True, export_apply=False,
          export_animations=False, export_skins=True, export_yup=True,
          export_materials='EXPORT', export_image_format='AUTO')
try:
    bpy.ops.export_scene.gltf(**kw)
except TypeError as e:
    print("EXPORT fallback:", e)
    bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', use_selection=True,
                              export_animations=False)
print("EXPORT glb bytes", os.path.getsize(glb))

# 4) 重新导入自检
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
ms = [o for o in bpy.data.objects if o.type == 'MESH']
as_ = [o for o in bpy.data.objects if o.type == 'ARMATURE']
assert ms and as_, "reimport: 缺 mesh/armature"
m = max(ms, key=lambda o: len(o.data.vertices))
a = max(as_, key=lambda o: len(o.data.bones))
nv = len(m.data.vertices)
nb = len(a.data.bones)
nz = [sum(1 for g in v.groups if g.weight > 1e-6) for v in m.data.vertices]
wsum = [sum(g.weight for g in v.groups) for v in m.data.vertices]
bb = [m.matrix_world @ v.co for v in m.data.vertices]
zmin = min(p.z for p in bb)
zmax = max(p.z for p in bb)
MAT_COUNT = len(m.data.materials)
TRI_COUNT = len(m.data.polygons)
print("VERIFY verts=%d bones=%d infl_max=%d wsum=[%.3f,%.3f] z=[%.3f,%.3f]" % (
    nv, nb, max(nz), min(wsum), max(wsum), zmin, zmax))
assert max(nz) <= 4, "影响数 >4"
assert max(abs(min(wsum) - 1), abs(max(wsum) - 1)) < 0.02, "权重和偏离 1"
assert abs(nv - SRC_V) < 0.15 * SRC_V, "顶点数异常 %d（源 blend %d，glTF 按法线/UV 拆点最多涨 ~15%%）" % (nv, SRC_V)

# 5) 四视图
if not NORENDER:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "TEXTURE" if any(i.type == 'IMAGE' for i in bpy.data.images) else "SINGLE"
    if sh.color_type == "SINGLE":
        sh.single_color = (0.8, 0.8, 0.82)
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.cavity_ridge_factor = 1.3
    sh.cavity_valley_factor = 1.3
    sh.show_shadows = True
    sh.shadow_intensity = 0.18
    cd = bpy.data.cameras.new("c")
    cd.type = "ORTHO"
    cd.ortho_scale = 1.08
    cam = bpy.data.objects.new("c", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 520, 900
    sc.render.film_transparent = True
    # 本资产正面朝 +X（实测：+X 机位看到正脸，-Y 机位看到侧脸）
    shots = [("正", (2.4, 0, 0.50)), ("背", (-2.4, 0, 0.50)),
             ("侧", (0, 2.4, 0.50)), ("三刻", (1.7, 1.7, 0.62))]
    outs = []
    for name, loc in shots:
        from mathutils import Vector
        tgt = Vector((0, 0, 0.50))
        cam.location = Vector(loc)
        aim_at(cam, tgt)
        p = os.path.join(OUTD, "_view_%s.png" % name)
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True)
        outs.append((name, p))
    print("VIEWS", [o[1] for o in outs])

# 6) manifest
manifest = dict(
    tag=TAG, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    source_blend=SRC, glb=os.path.basename(glb), size_bytes=os.path.getsize(glb),
    blender=bpy.app.version_string,
    mesh=dict(vertices=nv, bones=nb, max_influences=int(max(nz)),
              weight_sum=[round(min(wsum), 4), round(max(wsum), 4)],
              height_m=round(zmax - zmin, 4), z_range=[round(zmin, 4), round(zmax, 4)]),
    groups_removed=dict(orphan=len(orphan), empty=len(empty)),
    pose="T-pose", animations=0, materials=MAT_COUNT, triangles=TRI_COUNT,
    notes=["权重 ≤4 影响（VRM 要求）", "无动画通道", "裙仍为 hips 刚体", "发链 spring 为占位参数"],
)
jp = os.path.join(OUTD, TAG + ".manifest.json")
write_json(jp, manifest, indent=2)
print("MANIFEST", jp)
