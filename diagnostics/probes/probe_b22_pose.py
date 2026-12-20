# -*- coding: utf-8 -*-
"""probe_b22_pose — 批22：底姿铺开 / 叠角原语收进 core.pose 后逐位对数（需 Blender）。

旧实现不是抄来的片段，而是**把 HEAD 版 pose_sweep.py 整份当模块导入**（/tmp/pose_sweep_old.py），
两边共用同一副合成骨架、同一个 BASE 字典，比的是 Blender 里的真实状态：

  rotation_mode / rotation_quaternion / rotation_euler / matrix_basis(16 个 float，逐位) /
  每条约束的 mute / 函数返回值

为什么不用真件：这一步只关心"写了哪些字段、按什么顺序"，合成骨架（两根臂骨 + 一根脊柱 +
一个 COPY_TRANSFORMS 约束）就够，且能把"骨不存在""骨不在 BASE 里"两条分支都摆出来。
真件上的一致性由 probe_helpers_equiv.check_pose_by_world 那条链继续管。

用法：$RIGCHECK_BLENDER -b --factory-startup -P probe_b22_pose.py
"""
import tempfile
import importlib
import math
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, tempfile.gettempdir())

import bpy
from mathutils import Matrix, Quaternion

import core.pose as CP
from pose import pose_sweep as NEW
from core import pose_util
import riglib

OLD = importlib.import_module("pose_sweep_old")

fails, n = [], 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fails.append("%s %s" % (tag, detail))


def build_rig():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ad = bpy.data.armatures.new("A")
    arm = bpy.data.objects.new("Arm", ad)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    spec = [("spine", (0, 0, 1.0), (0, 0, 1.2), None),
            ("arm_L", (0.15, 0, 1.45), (0.45, 0, 1.45), None),
            ("arm_R", (-0.15, 0, 1.45), (-0.45, 0, 1.45), "spine")]
    for name, h, t, parent in spec:
        b = ad.edit_bones.new(name)
        b.head, b.tail = h, t
        if parent:
            b.parent = ad.edit_bones[parent]
    bpy.ops.object.mode_set(mode="POSE") if False else None
    bpy.ops.object.mode_set(mode="OBJECT")
    pb = arm.pose.bones["arm_R"]
    c = pb.constraints.new("COPY_TRANSFORMS")
    c.target, c.subtarget = arm, "spine"
    return arm


def f32(v):
    return struct.pack("f", float(v)).hex()


def snap(arm):
    out = {}
    for pb in arm.pose.bones:
        out[pb.name] = (
            pb.rotation_mode,
            tuple(f32(x) for x in pb.rotation_quaternion),
            tuple(f32(x) for x in pb.rotation_euler),
            tuple(f32(x) for x in (pb.matrix_basis[i][j] for i in range(4) for j in range(4))),
            tuple(bool(c.mute) for c in pb.constraints),
        )
    return out


def reset(arm):
    pose_util.unmute_all()
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()


BASE = {"arm_L": Quaternion((0.9238795, 0.0, 0.0, 0.3826834)),
        "arm_R": Quaternion((0.9238795, 0.0, 0.0, -0.3826834))}

arm = build_rig()
OLD.BASE.clear(); OLD.BASE.update(BASE)
NEW.BASE.clear(); NEW.BASE.update(BASE)

cases = [
    ("pose2.in_base", lambda m: m._pose2(arm, "arm_L", 30.0, -45.0)),
    ("pose2.not_in_base", lambda m: m._pose2(arm, "spine", 30.0, -45.0)),
    ("pose2.missing", lambda m: m._pose2(arm, "nope", 30.0, -45.0)),
    ("pose2_xyz.in_base", lambda m: m._pose2_xyz(arm, "arm_R", 12.0, -7.0, 33.0)),
    ("pose2_xyz.not_in_base", lambda m: m._pose2_xyz(arm, "spine", 12.0, -7.0, 33.0)),
    ("pose2_xyz.missing", lambda m: m._pose2_xyz(arm, "nope", 1.0, 2.0, 3.0)),
    ("base_only", lambda m: m._pose_base_only(arm)),
]
for tag, fn in cases:
    reset(arm)
    pose_util.SAVED.clear()
    r_old = fn(OLD)
    s_old = snap(arm)
    m_old = pose_util.muted_bones()
    reset(arm)
    pose_util.SAVED.clear()
    r_new = fn(NEW)
    s_new = snap(arm)
    m_new = pose_util.muted_bones()
    chk(tag + ".ret", r_old == r_new, "%r vs %r" % (r_old, r_new))
    chk(tag + ".muted", m_old == m_new, "%r vs %r" % (m_old, m_new))
    for bone in sorted(s_old):
        chk("%s.state.%s" % (tag, bone), s_old[bone] == s_new[bone],
            "\n  old=%r\n  new=%r" % (s_old[bone], s_new[bone]))

# sweep / sweep_union 里那段内联：`if BASE: _clear; 铺底姿; _flush`
def block_old():
    OLD._clear(arm)
    for b, q in OLD.BASE.items():
        pb0 = arm.pose.bones.get(b)
        if pb0 is not None:
            pb0.rotation_mode = "QUATERNION"
            pb0.rotation_quaternion = q
    OLD._flush()


def block_new():
    NEW._clear(arm)
    if NEW.BASE:
        CP.apply_base(arm, NEW.BASE)
        NEW._flush()


reset(arm); pose_util.SAVED.clear(); block_old(); s_old = snap(arm)
reset(arm); pose_util.SAVED.clear(); block_new(); s_new = snap(arm)
for bone in sorted(s_old):
    chk("sweep_block.%s" % bone, s_old[bone] == s_new[bone], "%r vs %r" % (s_old[bone], s_new[bone]))

# 外部件那三份（heat_dump / weight_heat / spike_saliency 的 _base）：无 mute 的铺底姿
def ext_old():
    for b, q in OLD.BASE.items():
        pb = arm.pose.bones.get(b)
        if pb is not None:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = q


def ext_new():
    return CP.apply_base(arm, NEW.BASE)


reset(arm); ext_old(); s_old = snap(arm)
reset(arm); cnt = ext_new(); s_new = snap(arm)
chk("ext.count", cnt == 2, cnt)
for bone in sorted(s_old):
    chk("ext.%s" % bone, s_old[bone] == s_new[bone], "%r vs %r" % (s_old[bone], s_new[bone]))

# BASE 里有骨架不存在的骨：两边都得静默跳过，且不许把别的骨落下
OLD.BASE["ghost"] = Quaternion((1, 0, 0, 0))
NEW.BASE["ghost"] = Quaternion((1, 0, 0, 0))
reset(arm); pose_util.SAVED.clear(); OLD._pose_base_only(arm); s_old = snap(arm)
reset(arm); pose_util.SAVED.clear(); NEW._pose_base_only(arm); s_new = snap(arm)
for bone in sorted(s_old):
    chk("ghost.%s" % bone, s_old[bone] == s_new[bone], "%r vs %r" % (s_old[bone], s_new[bone]))
chk("ghost.new_returns", CP.apply_base(arm, NEW.BASE) == 2, "应只铺到 2 根真实存在的骨")
OLD.BASE.pop("ghost"); NEW.BASE.pop("ghost")

# 多角度循环：确认"底姿 × 增量"的合成顺序（q = base · qd）不是碰巧对上
for ax, ay, az in ((0.0, 0.0, 0.0), (90.0, 0.0, 0.0), (0.0, 0.0, 90.0), (-33.0, 21.0, 47.0), (180.0, 0.0, 0.0)):
    reset(arm); pose_util.SAVED.clear(); OLD._pose2_xyz(arm, "arm_R", ax, ay, az); s_old = snap(arm)
    reset(arm); pose_util.SAVED.clear(); NEW._pose2_xyz(arm, "arm_R", ax, ay, az); s_new = snap(arm)
    chk("order.%s_%s_%s" % (ax, ay, az), s_old["arm_R"] == s_new["arm_R"],
        "%r vs %r" % (s_old["arm_R"], s_new["arm_R"]))

# 空 BASE / None：新原语要多跑一遍也不许炸
reset(arm)
chk("empty.none", CP.apply_base(arm, None) == 0)
chk("empty.dict", CP.apply_base(arm, {}) == 0)
chk("deg.empty_base", CP.apply_deg(arm, "arm_L", 10, 0, 0, base={}) is True)

print("FAILS %d / %d" % (len(fails), n))
for f in fails[:6]:
    print("  ", f)
print("RESULT", "PASS" if not fails else "FAIL")
