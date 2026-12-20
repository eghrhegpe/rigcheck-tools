# -*- coding: utf-8 -*-
"""IK/FK 开关读写与姿态求值（L0 场景原语，bpy 按需导入）。

多个领域的探针都需要「改开关后回滚、改完状态必须双 frame_set 求值」；
原地在 tools/rig/rig_health.py 导致 weight 等包为两个通用动作依赖 rig。
这里是唯一实现，rig.rig_health 保留同名转发以兼容既有调用。
"""
import re

FK_PROP_RE = r"^(IK_FK|FK_IK|IKFK)(\..*)?$"


def is_fk_prop(name):
    """判断自定义属性是否为 IK/FK 切换开关（值 0=IK、1=FK）。"""
    return bool(re.match(FK_PROP_RE, name, re.I))


def _fk_owners(rig):
    owners = [("<rig>", rig)]
    for pb in rig.pose.bones:
        owners.append((pb.name, pb))
    return owners


def find_fk_switches(rig):
    """收集 rig 与各 pose bone 上的 IK/FK 开关：[(owner_name, prop, value)]。"""
    out = []
    for owner_name, owner in _fk_owners(rig):
        for k in owner.keys():
            if is_fk_prop(k):
                out.append((owner_name, k, float(owner[k])))
    return out


def force_fk(rig):
    """把全部 IK/FK 开关置 1（FK），返回可回滚的 [(owner_name, prop, old)]。"""
    tokens = []
    owners = dict(_fk_owners(rig))
    for owner_name, prop, val in find_fk_switches(rig):
        if abs(val - 1.0) > 1e-6:
            tokens.append((owner_name, prop, val))
            owners[owner_name][prop] = 1.0
    return tokens


def settle():
    """两次 frame_set + 更新视图层：改完约束/开关后必须这么求值，否则拿到旧 pose。"""
    import bpy
    sc = bpy.context.scene
    sc.frame_set(sc.frame_current)
    sc.frame_set(sc.frame_current)
    bpy.context.view_layer.update()


def force_ik(rig):
    """把全部 IK/FK 开关置 0（IK），返回可回滚的 [(owner_name, prop, old)]。"""
    tokens = []
    owners = dict(_fk_owners(rig))
    for owner_name, prop, val in find_fk_switches(rig):
        if abs(val - 0.0) > 1e-6:
            tokens.append((owner_name, prop, val))
            owners[owner_name][prop] = 0.0
    return tokens


def restore_fk(rig, tokens):
    owners = dict(_fk_owners(rig))
    for owner_name, prop, old in tokens:
        owners[owner_name][prop] = old