# -*- coding: utf-8 -*-
"""pose/pose_roundtrip.py — long_edge_cut / procedural_weight_probe 共用的 GLB 往返姿态基线 + skin 网格选择。

2026-12-20 从 core/pose_roundtrip.py 移入 pose 族：它依赖 pose.pose_sweep 且只有 bpy 环境用，
放在 core 等于让地基反向依赖领域（当时两条越界边被依赖方向契约冻结在 dependency_direction_baseline.json）。
"""
from __future__ import annotations


def skin_meshes(arm):
    import bpy
    from pose import pose_sweep as ps
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) == "skin"]


def pose_roundtrip_glb(arm, poses, out_path):
    """逐骨摆出世界旋转基线 → 清姿态 → 导出 GLB → 空场景导入 → 还原目标姿态。

    返回 (arm2, meshes2, gposes)，gposes 与 poses 同序；某姿态摆失败时保留原角度。
    """
    from pathlib import Path
    import bpy
    from core.xform import world_rot
    from pose import pose_sweep as ps
    from riglib import pick_arm_by_meshes

    world_R = []
    for bone, deg in poses:
        ok = ps._pose2(arm, bone, deg, 0.0)
        world_R.append(world_rot(arm, bone) if ok else None)
    ps._clear(arm)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    glb = out.with_suffix(".glb")
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_skins=True,
                              export_all_influences=True, export_materials="NONE",
                              use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    arm2 = pick_arm_by_meshes()
    meshes2 = skin_meshes(arm2)
    gposes = [(b, (world_R[i] if world_R[i] is not None else d))
              for i, (b, d) in enumerate(poses)]
    return arm2, meshes2, gposes
