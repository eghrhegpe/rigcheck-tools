"""riglib.py — 几个 Blender 探针共用的小工具

    import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from riglib import mesh_children, xform, rest_arrays, clear_pose, bind_action

只放「各脚本都要写一遍」的东西，不放判据。判据留在各自脚本里，一处定义一处可查。
"""
from __future__ import annotations

import numpy as np


def mesh_children(arm):
    """所有通过 Armature 修改器绑到该骨架的网格（顺序稳定）"""
    import bpy

    out = []
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in ob.modifiers:
            if m.type == "ARMATURE" and getattr(m, "object", None) == arm:
                out.append(ob)
                break
    return out


def pick_armature():
    """形变骨最多的那个骨架（有网格绑定才算）"""
    import bpy

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    if not arms:
        return None
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    return arms[0]


def xform(mw, co):
    m = np.array(mw)
    return co @ m[:3, :3].T + m[:3, 3]


def rest_arrays(ob):
    """rest 空间的顶点坐标与边索引（numpy）"""
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    return co.reshape(-1, 3), ed.reshape(-1, 2)


def clear_pose(arm, keep_mode=False):
    """清姿态回 rest。keep_mode=True 时不改 rotation_mode。

    默认把模式强设 XYZ 是给「手写 rotation_euler」的合成姿态探针用的
    （probe_deform 自带同名实现，不走这里）。播放四元数动画（anim_probe）时
    必须 keep_mode=True：把 QUATERNION 改成 XYZ 会让 rotation_quaternion 通道
    的 fcurve 当场失效，逐帧读数全 0（2026-11-28 小春 idle/walk 实测踩中）。
    """
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        if not keep_mode:
            pb.rotation_mode = "XYZ"


def neutralize_double_deform(meshes):
    """关掉 Blender 的「双重形变」，返回被改的网格名。

    `parent_type == 'ARMATURE'` 是 Blender 早期的人形父级变形，它和 Armature 修改器
    会**叠加**：同一根骨转 45°，顶点被搬两次。glTF / Unity / three.js 只有一份。
    丛雨实测：同一姿势胸前顶点位移 .blend 530 mm / GLB 287 mm（1.85 倍），
    把 parent_type 改成 OBJECT 后 .blend 立刻回落到 249.4 mm，与 GLB 一致。

    改之前先存世界矩阵，改完写回去，保证 rest 几何不动。
    """
    fixed = []
    for ob in meshes:
        if ob.parent_type != "ARMATURE":
            continue
        if not any(m.type == "ARMATURE" for m in ob.modifiers):
            continue
        mw = ob.matrix_world.copy()
        ob.parent_type = "OBJECT"
        ob.matrix_world = mw
        fixed.append(ob.name)
    return fixed


def edge_lengths(verts, edges):
    """边长（rest 或 posed 顶点坐标均可），探针们的规范实现。

    probe_deform / defect_export / anim_defect_export 经 probe_deform 转用；
    worst_edges / frame_worst / pose_edge_by_obj / anim_probe 直接从这里 import
    （此前 5 处各写一遍 np.linalg.norm 内联）。
    """
    d = verts[edges[:, 0]] - verts[edges[:, 1]]
    return np.linalg.norm(d, axis=1)


def fetch_tris(meshes, dg):
    """每网格的三角索引（evaluated，全局序）。无三角（纯线框件）返回空。

    defect_export 与 anim_defect_export 此前逐字各一份，收敛到这里。
    """
    import bpy  # noqa: F401  签名语境：dg 来自 bpy.context

    out = {}
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        if n:
            t = np.empty(n * 3, dtype=np.int64)
            me.loop_triangles.foreach_get("vertices", t)
            out[ob.name] = t.reshape(-1, 3)
        eo.to_mesh_clear()
    return out


def bind_action(arm, act):
    """把 act 挂到骨架上，并挑「确实属于这个骨架」的 slot。

    Blender 4.4+ 的动作是分 slot 的，只设 animation_data.action 而不管 slot，
    会出现「换了动作、画面没换」。但反过来乱挑 slot 也错：一个 blend 里可能同时存着
    相机动作（slot 形如 OBCam_Showcase），把它绑到骨架上等于让骨架去播相机曲线。
    所以按「OB + 骨架名」精确匹配，匹配不到就返回 None，让调用方如实记为「跳过」。
    """
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    slots = list(getattr(act, "slots", []) or [])
    if not slots:
        return ad, None
    want = f"OB{arm.name}"
    target = next((s for s in slots if getattr(s, "identifier", "") == want), None)
    if target is None and len(slots) == 1:
        # 只有一个 slot 时允许兜底，但它若已绑到别的对象（例如相机）就不许抢
        tid = getattr(slots[0], "target_id", None)
        if tid is None or tid == arm:
            target = slots[0]
    ad.action_slot = target
    return ad, target


def export_glb(out_path, *, animation_mode=None):
    """交付 GLB 导出（deform-only 骨、≤4 影响、Y-up、不应用修改器）。

    收敛 Tripo 线 5 处逐字重复的导出参数（tripo_anim_apply / tripo_finale /
    tripo_move_to_sym / animlib_export / redo_idlewalk）。参数含义：
    export_def_bones 只出形变骨；export_influence_nb=4 与打键侧
    vertex_group_limit_total(4) 配套；export_apply=False 修改器栈不烘（引擎不导出，
    AGENTS「.blend 视口 ≠ GLB」）；animation_mode="ACTIONS" 仅 tripo_finale
    （多动作分轨导出）需要，单 NLA 轨交付传默认。
    """
    import bpy

    kw = dict(filepath=out_path, export_format="GLB", use_selection=True,
              export_def_bones=True, export_apply=False,
              export_animations=True, export_skins=True, export_yup=True)
    if animation_mode is not None:
        kw["export_animation_mode"] = animation_mode
    bpy.ops.export_scene.gltf(**kw)


def pick_biggest_mesh(meshes):
    """按顶点数挑主网格（不按名字，118 坑：finale 曾删错网格只留 3.9k 碎块）。

    此前 6 处各写一遍 max(..., key=len(o.data.vertices))。
    """
    return max(meshes, key=lambda o: len(o.data.vertices))


def depsgraph_bbox(meshes, dg):
    """变形后联合包围盒（世界坐标，numpy）→ (lo, hi)。

    depsgraph 先求值再读 evaluated mesh；此前 pose_render / hilite_render /
    shot_turnaround / ref_overlay_render 四处各写一遍同款循环。
    """
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for ob in meshes:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(ob.matrix_world)
        co = co @ mw[:3, :3].T + mw[:3, 3]
        lo = np.minimum(lo, co.min(0))
        hi = np.maximum(hi, co.max(0))
        oe.to_mesh_clear()
    return lo, hi


def setup_ortho_camera(scene, center, scale, res=900):
    """建正交相机 + Workbench MATERIAL 渲染设置（渲图脚本样板，R14-F5）。

    返回相机对象；位置/朝向由调用方逐视角设（正面轴判据在各脚本，不放这里）。
    此前 pose_render / hilite_render 等各自手写同款 12 行。
    """
    import bpy

    cam_data = bpy.data.cameras.new("ORTHO")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = scale
    cam = bpy.data.objects.new("ORTHO", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = False
    scene.render.film_transparent = False
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.image_settings.file_format = "PNG"
    return cam


def retarget_frame_loop(pairs, f0, f1):
    """逐帧重定向核心循环（Tripo 线规范实现）。

    d = L(f)·R⁻¹ 的本地增量转移纯旋转：先挂 action 再 keyframe（117 坑 1）。
    此前 rtt_tripo / tripo_finale 两处逐字复制该循环（animlib_apply 的 d 预计算
    自 clip JSON，不走 pose bone 源侧，不适用）。
    pairs = [(源 pose bone, 目标 pose bone)]；调用方负责挂 action 与 frame_set。
    """
    import bpy
    import mathutils

    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for spb, tpb in pairs:
            rs = spb.bone.matrix_local.to_3x3().to_quaternion()
            ls = mathutils.Matrix.LocRotScale(
                spb.location, spb.rotation_quaternion, spb.scale).to_3x3().to_quaternion()
            d = ls @ rs.inverted()
            rt = tpb.bone.matrix_local.to_3x3().to_quaternion()
            tpb.rotation_quaternion = d @ rt
            tpb.keyframe_insert("rotation_quaternion", frame=f)
