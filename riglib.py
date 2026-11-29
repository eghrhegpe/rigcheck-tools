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
