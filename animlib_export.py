"""animlib_export.py — 从 .blend 导交付 GLB（装完 clip 之后的最后一步）

    blender -b --factory-startup --python _rigcheck/animlib_export.py -- <in.blend> <out.glb>

为什么单独一个：`animlib_apply` 只负责「往 blend 里加一条 action」，导出参数散落在
`redo_idlewalk`（每资产写死常量）里。参数与 `redo_idlewalk` 逐字一致，别各写一套：
`export_format=GLB / use_selection / export_skins / export_animations / export_def_bones /
export_influence_nb=4 / export_yup / export_apply=False`。

两条纪律：
- **贴图必须先 pack**：交付 blend 里的图常常还指着一个 Temp 目录（芳乃指 `%TEMP%\animzip\...`），
  临时目录一清，导出就静默丢贴图。这里发现未 pack 且文件可达的一律 pack。
- **只选网格 + 骨架导出**（`use_selection`）：Rigify 的 WGT-* 控件形状、
  Metarig、以及 rtt 带进来的 `tripo_node*` 残留都不能进交付件（`116` 坑「交付前必查 meshes=1」）。
"""
from __future__ import annotations

import os
import sys

import bpy

a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if len(a) < 2:
    raise SystemExit("用法: -- <in.blend> <out.glb> [--mesh NAME] [--arm NAME]")
SRC, OUT = a[0], a[1]
rest = a[2:]
opt = lambda f, d: rest[rest.index(f) + 1] if f in rest else d  # noqa: E731
MESH = opt("--mesh", None)
ARM = opt("--arm", None)

bpy.ops.wm.open_mainfile(filepath=SRC)

arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = bpy.data.objects.get(ARM) if ARM else max(
    arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-")))
skinned = [o for o in bpy.data.objects if o.type == "MESH"
           and any(m.type == "ARMATURE" for m in o.modifiers)]
mesh = bpy.data.objects.get(MESH) if MESH else max(skinned, key=lambda o: len(o.data.vertices))
print(f"PICK|arm={arm.name} bones={len(arm.data.bones)} mesh={mesh.name} verts={len(mesh.data.vertices)}")

packed = failed = 0
for img in bpy.data.images:
    if img.packed_file is not None or img.source != "FILE":
        continue
    if not os.path.exists(bpy.path.abspath(img.filepath)):
        print(f"PACK_FAIL|{img.name}|missing {img.filepath}")
        failed += 1
        continue
    img.pack()
    packed += 1
print(f"PACK|packed={packed} failed={failed}")

# 残留检查：交付件只允许 1 个 skin 网格
stray = [o.name for o in bpy.data.objects if o.type == "MESH" and o not in skinned]
if stray:
    print(f"STRAY|{len(stray)} 个非蒙皮网格不会导出（未选中）：{stray[:4]}")
print("ACTIONS|", [x.name for x in bpy.data.actions])

bpy.ops.object.select_all(action="DESELECT")
mesh.select_set(True)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm

os.makedirs(os.path.dirname(os.path.abspath(OUT)) or ".", exist_ok=True)
bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", use_selection=True,
                          export_skins=True, export_animations=True, export_def_bones=True,
                          export_influence_nb=4, export_yup=True, export_apply=False)
print("DONE|", OUT, os.path.getsize(OUT), "bytes")
