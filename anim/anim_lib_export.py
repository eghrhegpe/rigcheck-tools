"""anim_lib_export.py — 从 .blend 导交付 GLB（装完 clip 之后的最后一步）

    blender -b --factory-startup --python _rigcheck/animlib_export.py -- <in.blend> <out.glb>

为什么单独一个：`animlib_apply` 只负责「往 blend 里加一条 action」，导出参数散落在
`redo_idlewalk`（每资产写死常量）里。参数与 `redo_idlewalk` 逐字一致，别各写一套：
`export_format=GLB / use_selection / export_skins / export_animations / export_def_bones /
export_influence_nb=4 / export_yup / export_apply=False`。

两条纪律：
- **贴图必须先 pack**：交付 blend 里的图常常还指着一个 Temp 目录（芳乃指 `%%TEMP%%\\animzip\\...`），
  临时目录一清，导出就静默丢贴图。这里发现未 pack 且文件可达的一律 pack。
- **只选网格 + 骨架导出**（`use_selection`）：Rigify 的 WGT-* 控件形状、
  Metarig、以及 rtt 带进来的 `tripo_node*` 残留都不能进交付件（`116` 坑「交付前必查 meshes=1」）。
"""
from __future__ import annotations

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.cli import payload as _argv, fail as _fail  # noqa: E402
from riglib import export_glb, pick_biggest_mesh  # noqa: E402  （交付导出与主网格挑选唯一实现）


def _fail(msg):
    print(msg, file=sys.stderr)
    raise SystemExit(2)

def main():
    a = _argv()
    if len(a) < 2:
        print("用法: -- <in.blend> <out.glb> [--mesh NAME] [--arm NAME]", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    SRC, OUT = a[0], a[1]
    rest = a[2:]
    opt = lambda f, d: rest[rest.index(f) + 1] if f in rest else d  # noqa: E731
    MESH = opt("--mesh", None)
    ARM = opt("--arm", None)

    bpy.ops.wm.open_mainfile(filepath=SRC)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if ARM:
        arm = bpy.data.objects.get(ARM)
        if arm is None or arm.type != "ARMATURE":
            _fail("animlib_export: --arm=%r 不是场景里的 ARMATURE" % ARM)
    else:
        if not arms:
            _fail("animlib_export: 场景里没有 ARMATURE，无法导出蒙皮 GLB")
        arm = max(arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-")))
    skinned = [o for o in bpy.data.objects if o.type == "MESH"
               and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]
    if MESH:
        mesh = bpy.data.objects.get(MESH)
        if mesh is None or mesh.type != "MESH":
            _fail("animlib_export: --mesh=%r 不是场景里的 MESH" % MESH)
    else:
        if not skinned:
            _fail("animlib_export: 没有绑定到骨架 %r 的 MESH，拒绝导出空皮" % arm.name)
        mesh = pick_biggest_mesh(skinned)
    if not any(m.type == "ARMATURE" and m.object is arm for m in mesh.modifiers):
        _fail("animlib_export: 选中网格 %r 没有指向骨架 %r 的 Armature 修改器，绑定不成立"
                         % (mesh.name, arm.name))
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
    if failed:
        # 贴图缺失/不可达时导出会静默丢图；宁可失败也不产出看似成功的坏交付件
        _fail("animlib_export: %d 个贴图无法 pack（仅 %d 个成功），拒绝导出丢贴图 GLB"
                         % (failed, packed))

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
    export_glb(OUT)
    print("DONE|", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
