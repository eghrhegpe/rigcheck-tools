# AI生成
"""pmx_roundtrip.py — 用 mmd_tools 验 PMX 链路能不能保住物理层

为什么有：我们的资产在 Blender 里只有弹簧骨，没有刚体/关节。要判断「导出成 PMX 之后裙物理还在不在」，
先得确认工具链本身是不是无损的——拿一件已知有物理的 PMX 走一圈 import→export→import，比数。

装依赖（Blender 5.2 需一处本地补丁，见 references/u2-spring-shells.md）：
    blender -b --command extension install-file -r user_default add-on-mmd-tools-v4.5.14.zip

    blender -b --factory-startup -P pmx_roundtrip.py -- ref <in.pmx> <out.pmx>   # 对照件往返
    blender -b --factory-startup -P pmx_roundtrip.py -- ours <a.blend> <out.pmx> # 我们的资产能否导出

输出一行统计：骨 / 网格 / 刚体（动态数）/ 关节。对照件往返前后应完全一致。
"""
import os
import sys

import addon_utils
import bpy

addon_utils.enable("bl_ext.user_default.mmd_tools", default_set=True, persistent=True)
mode, src, out = sys.argv[sys.argv.index("--") + 1:][:3]


def stats(tag):
    arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    rb = [o for o in bpy.context.scene.objects if o.rigid_body]
    jt = [o for o in bpy.context.scene.objects if o.rigid_body_constraint]
    me = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    nb = len(arm[0].data.bones) if arm else 0
    dyn = sum(1 for o in rb if o.rigid_body.type == "ACTIVE")
    print("%s 骨=%d 网格=%d 刚体=%d(动态%d) 关节=%d" % (tag, nb, len(me), len(rb), dyn, len(jt)))


if mode == "ref":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mmd_tools.import_model(filepath=src, scale=0.08,
                                   types={"MESH", "ARMATURE", "PHYSICS", "DISPLAY", "MORPHS"}, clean_model=True)
    stats("IMPORT")
    bpy.ops.mmd_tools.export_pmx(filepath=out, copy_textures_mode="NONE")
    print("EXPORT_OK", os.path.exists(out), os.path.getsize(out) if os.path.exists(out) else 0)
else:
    bpy.ops.wm.open_mainfile(filepath=src)
    stats("OURS_IN")
    arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]
    for o in bpy.context.scene.objects:
        o.select_set(False)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    try:
        bpy.ops.mmd_tools.create_mmd_model_root_object(scale=1.0)
        print("ROOT_OK")
    except Exception as e:                                   # noqa: BLE001
        print("ROOT_FAIL", e)
    try:
        bpy.ops.mmd_tools.export_pmx(filepath=out, copy_textures_mode="NONE")
        print("EXPORT_OK", os.path.exists(out), os.path.getsize(out) if os.path.exists(out) else 0)
    except Exception as e:                                   # noqa: BLE001
        print("EXPORT_FAIL", type(e).__name__, e)
