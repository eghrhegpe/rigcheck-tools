# -*- coding: utf-8 -*-
"""core/bind_scope.py — 绑定工具链统一的「骨架 × 网格」作用域选择（纯逻辑，不 import bpy）。

2026-12-20 从 bind/bind_scope.py 下沉到 core（唯一实现，口径不变）：core 是地基，不得反向
import 领域包；`bind/bind_scope.py` 保留原路径转发（20+ 处 `from bind.bind_scope import …`
与 tests/test_bind_scope.py 不改）。新代码请 `from core.bind_scope import …`。

2026-12-19 收敛：此前 cov/audit/gate/views/contract/flow/priority 各自实现了一套
选骨架/选网格/辅助件过滤：
  - cov：按 modifier 指向的骨架选主骨架（最规范），但 unbound 前缀硬编码；
  - audit：只认 modifier 存在，不看 object 是否为空；
  - gate：按绑定顶点选主骨架（无共享实现）；
  - views：按**网格件数**选骨架，会被多个小配件骗走；
  - contract/flow：`pick_largest_armature` 按骨数最多选，可能挑中没被网格使用的骨架；
  - priority：直接拿第一根 ARMATURE。
多骨架文件（Metarig + RIG-* / 多副骨架）上，同一资产会被不同工具选到不同骨架/网格，
读数和判词互相对不上。本模块只定义一套口径：
  - 绑定 = MESH 的 ARMATURE modifier 明确指向非空骨架对象；
  - 主骨架 = 被绑定网格顶点总数最多者（并列由调用方 tie_break 决定）；
  - 未绑定网格 = 非辅助件且没有任何 Armature modifier 指向骨架；
  - 辅助件 = WGT-/VIS-/SECTION_* 等渲染/权重辅助体，不参与资产件统计。
"""
HELPER_PREFIXES = ("WGT-", "VIS-", "SECTION_CUT", "SECTION_HOT", "SECTION_VIEW")


def is_helper_mesh(name_or_obj):
    """辅助体判定：接受对象名或带 .name 的对象。"""
    name = (name_or_obj if isinstance(name_or_obj, str)
            else (getattr(name_or_obj, "name", "") or ""))
    return name.startswith(HELPER_PREFIXES)


def armature_target(mesh):
    """网格的 ARMATURE modifier 指向的骨架对象；没有或指向空返回 None。"""
    if getattr(mesh, "type", None) != "MESH":
        return None
    for md in (getattr(mesh, "modifiers", None) or ()):
        if getattr(md, "type", None) == "ARMATURE":
            tgt = getattr(md, "object", None)
            if tgt is not None:
                return tgt
    return None


def bound_pairs(objs):
    """[(mesh, armature)]：只认 Armature modifier 真正指向的骨架；忽略辅助体。"""
    out = []
    for o in objs:
        if getattr(o, "type", None) != "MESH" or is_helper_mesh(o):
            continue
        arm = armature_target(o)
        if arm is not None:
            out.append((o, arm))
    return out


def meshes_for_arm(objs, arm):
    """绑定到指定骨架的资产网格（按输入顺序；忽略辅助体）。"""
    return [o for o, a in bound_pairs(objs) if a is arm]


def pick_targets(objs, tie_break=None):
    """(主骨架, 绑定到它的全部网格)。主骨架 = 绑定顶点总数最多者（不是骨数/件数最多者）。
    tie_break(arm) 用于顶点数并列时再比较（例如形变骨数）。"""
    groups = {}
    for mesh, arm in bound_pairs(objs):
        key = id(arm)
        g = groups.setdefault(key, [arm, []])
        g[1].append(mesh)
    if not groups:
        return None, []
    def _key(t):
        tb = tie_break(t[0]) if tie_break is not None else 0
        return (sum(len(m.data.vertices) for m in t[1]), tb)
    arm, ms = max(groups.values(), key=_key)
    return arm, sorted(ms, key=lambda m: getattr(m, "name", ""))


def pick_primary_armature(objs, tie_break=None):
    """主骨架对象；没有绑定网格返回 None。"""
    arm, _ = pick_targets(objs, tie_break=tie_break)
    return arm


def unbound_meshes(objs):
    """非辅助件且没有任何 Armature modifier 指向骨架的网格名（排序）。"""
    bound = {id(m) for m, _ in bound_pairs(objs)}
    out = []
    for o in objs:
        if getattr(o, "type", None) != "MESH" or id(o) in bound or is_helper_mesh(o):
            continue
        out.append(getattr(o, "name", "") or "")
    return sorted(out)


def other_arm_meshes(objs, primary):
    """绑定到非主骨架的网格：按骨架名分组（主骨架体检不能静默漏掉它们）。"""
    out = {}
    for mesh, arm in bound_pairs(objs):
        if arm is primary:
            continue
        key = getattr(arm, "name", None) or str(id(arm))
        out.setdefault(key, []).append(mesh.name)
    return {k: sorted(v) for k, v in sorted(out.items())}


def mesh_scope(objs):
    """体检范围：(绑定网格对象列表, 未绑定网格名列表)。"""
    bound = [m for m, _ in bound_pairs(objs)]
    return bound, unbound_meshes(objs)


def scope_verdict(unbound, other):
    """作用域闸门判词：主骨架之外还有未绑定件或其他骨架件 → FAIL。"""
    return "FAIL" if unbound or other else "OK"


def scope_summary(objs, arm=None, tie_break=None):
    """一次取齐某个主骨架的完整作用域：{arm, meshes, unbound, other}。

    arm 显式给出时按它收集（用于调用方已按 --arm 指定骨架的场景）；否则用
    pick_targets 选主骨架。meshes 按名排序，保证各工具输出顺序一致。
    """
    if arm is None:
        arm, meshes = pick_targets(objs, tie_break=tie_break)
    else:
        meshes = meshes_for_arm(objs, arm)
    return {"arm": arm,
            "meshes": sorted(meshes, key=lambda m: getattr(m, "name", "")),
            "unbound": unbound_meshes(objs),
            "other": other_arm_meshes(objs, arm) if arm is not None else {}}
