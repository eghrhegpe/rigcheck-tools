# AI生成
"""pose_prims.py — 姿态操作原语（L0；旧 pose.pose_prims 仅转发）。

摆骨/清姿/刷视图/取世界坐标/取边长索引/件角色分类（含 --roles 覆盖态）。

为什么从 pose_sweep 拆出来（2026-12-12）：`riglib.pose_by_world` 与 `riglib.measure_poses`
要用 `_clear/_flush/_pose2/_co/_edges`，于是 riglib 反向 import pose_sweep，与
pose_sweep→riglib、bone_inside→riglib、facing→riglib 构成 4 元环。
原语下沉后：pose_prims 只依赖 pose_util / core.*（零内部分层依赖），
pose_sweep 与 riglib 都从这取，环消除。

注意：`BASE` 是 T 姿态底姿状态，`set_tpose` 写、`_pose2` 读——两者必须同模块，
否则底姿会被复制成两份互不相认。
"""
from __future__ import annotations

import math
import sys

import numpy as np

from core import pose_util
from core import pose as _cp        # 二轴叠角唯一实现（core.pose.apply_deg）
from core import partclass as _pc    # 件角色分类唯一实现（core.partclass）

SKIN = _pc.SKIN
HAIR = _pc.HAIR
CONTROL = _pc.CONTROL
_ROLE_CLASS = {}


def klass(name):
    """件 → 形变桶；几何 role 覆盖态与单独消费本模块的调用方共用同一份缓存。"""
    if _ROLE_CLASS:
        c = _ROLE_CLASS.get(name)
        if c:
            return c
    return _pc.classify(name)


def set_role_classes(cls):
    """更新几何 role 覆盖表（由 pose_sweep.enable_role_classification 调用）。"""
    _ROLE_CLASS.clear()
    _ROLE_CLASS.update(cls or {})

def _co(ob):
    """世界坐标（惰性 import：顶层不拉 bpy，这个模块的纯函数要能在 CI 里跑）。"""
    from core.eval import vert_array32 as _v
    return _v(ob)


def _flush(n=3):
    """刷 n 次依赖图。**不 import bpy**：只在已加载 Blender 的会话里刷，
    纯 python（CI 跑判据）下静默 no-op——那里本来没有窗口可刷。"""
    bpy = sys.modules.get("bpy")
    if bpy is None:
        return
    for _ in range(n):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def _clear(arm):
    pose_util.unmute_all()          # 先还原约束，再清姿势（顺序反了会把静音状态带进下一格）
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    _flush()


BASE = {}          # bone -> 局部四元数：把 arm 摆到 T 姿态的「底姿」


def tpose_base(arm, bone, out_dir=1.0, down_deg=0.0):
    """算「把这根骨从 rest（丛雨是交叉手）摆到 T 姿态」所需的**局部**旋转四元数。

    做法：取骨的 rest 世界朝向 d（bone 的 Y 轴），目标 t = 向外水平（±X，带 --tpose-down 下垂），
    世界空间旋转 R = d→t；局部 basis B 满足 世界旋转 = M·B·M⁻¹，所以 B = M⁻¹·R·M。
    这样不会碰任何几何，只把骨架摆开。
    ⚠ 2026-12-07 更正：**原版 Tripo OBJ 本来是 T 姿态**（152,868 顶点，臂尖 y=±0.39 @ z 0.73）。
    我们这条 flow 的输入是 `congyu_sym_animated.blend`（25,901 顶点、501 骨、5 个 action）——
    **已经被摆过姿势的版本**（手抬到嘴边）。所以 「rest 交叉手」是输入资产的姿势，不是模型原貌；
    T 姿态不该靠摆，应该直接拿 T 原版 OBJ 绑。见 docs/1003 §十六之八。
    """
    import mathutils
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return None
    M = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    d = (M @ mathutils.Vector((0.0, 1.0, 0.0))).normalized()
    hx = (arm.matrix_world @ pb.bone.head_local).x
    sx = 1.0 if hx >= 0 else -1.0
    t = mathutils.Vector((sx * math.cos(math.radians(down_deg)), 0.0,
                          -math.sin(math.radians(down_deg)))).normalized()
    R = d.rotation_difference(t).to_matrix()
    B = M.inverted() @ R @ M
    return B.to_quaternion()


def set_tpose(arm, bones, down_deg=0.0):
    BASE.clear()
    for b in bones:
        q = tpose_base(arm, b, down_deg=down_deg)
        if q is not None:
            BASE[b] = q
    return dict(BASE)


def _pose2(arm, bone, ax_deg, az_deg):
    """二轴叠加（唯一实现：core.pose.apply_deg，批22）。"""
    _clear(arm)
    ok = _cp.apply_deg(arm, bone, ax_deg, 0.0, az_deg, base=BASE, mute_fn=pose_util.mute)
    _flush()
    return ok


def _pose2_xyz(arm, bone, ax_deg, ay_deg, az_deg):
    """三轴叠加（唯一实现：core.pose.apply_deg，批22）。"""
    _clear(arm)
    ok = _cp.apply_deg(arm, bone, ax_deg, ay_deg, az_deg, base=BASE, mute_fn=pose_util.mute)
    _flush()
    return ok


def _edges(meshes):
    out = {}
    for o in meshes:
        e = np.array([x.vertices[:] for x in o.data.edges]) if len(o.data.edges) else None
        if e is not None and len(e):
            out[o.name] = e
    return out


# --- 视图刷新（原 riglib.flush_view，下沉后被 riglib re-export，避免两处实现漂移）---

def flush_view(n=3):
    """刷 n 次依赖图（lib 侧不 import bpy；见 _flush 说明）。"""
    _flush(n)
