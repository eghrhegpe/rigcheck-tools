# -*- coding: utf-8 -*-
"""真实 Blender 多骨架 A→B→A 连续审计隔离探针。

同一个 Blender 进程、同一个场景里放两套骨名完全相同但姿态配置不同的骨架：
  - ArmA：DEF-upper_arm.L=QUATERNION，DEF-spine.003=XYZ，约束 A_ACTIVE/A_MUTED，IK_FK 0.25/0.75；
  - ArmB：DEF-upper_arm.L=XYZ，DEF-spine.003=QUATERNION，约束 B_ON/B_OFF（静音相反），IK_FK 0.6/0.1。
连续执行三轮 A→B→A 的 bind_audit（--arm 显式选中），每步比较两套骨架的 mode / matrix_basis /
约束 mute / IK_FK / 逐骨求值世界矩阵；再对 B 注入中途异常，验证 A 仍不被污染且 B 自身也恢复。
"""
import contextlib
import io
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_audit as ba  # noqa: E402
from core import pose_state  # noqa: E402

arm_a = bpy.data.objects["ArmA"]
arm_b = bpy.data.objects["ArmB"]
ARMS = {"ArmA": arm_a, "ArmB": arm_b}


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def pose_snapshot(arm):
    flush()
    return {
        "arm": arm.name,
        "arm_data": arm.data.name,
        "modes": {pb.name: pb.rotation_mode for pb in arm.pose.bones},
        "basis": {pb.name: [round(float(v), 5) for row in pb.matrix_basis for v in row]
                  for pb in arm.pose.bones},
        "constraints": {pb.name: [[c.name, bool(c.mute)] for c in pb.constraints]
                        for pb in arm.pose.bones},
        "ik_fk": {pb.name: round(float(pb["IK_FK"]), 6)
                  for pb in arm.pose.bones if "IK_FK" in pb.keys()},
        "world": {pb.name: [round(float(v), 5)
                            for row in (arm.matrix_world @ pb.matrix) for v in row]
                  for pb in arm.pose.bones},
    }


def clear_pose(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def add_constraints(pb, first, first_mute, second, second_mute):
    c1 = pb.constraints.new("LIMIT_LOCATION")
    c1.name = first
    c1.mute = first_mute
    c2 = pb.constraints.new("LIMIT_ROTATION")
    c2.name = second
    c2.mute = second_mute


clear_pose(arm_a)
clear_pose(arm_b)

# ArmA 基线：混合四元数/欧拉 + 平移 + 一启用一静音约束 + 非零 IK_FK
a_ua = arm_a.pose.bones["DEF-upper_arm.L"]
a_ua.rotation_mode = "QUATERNION"
a_ua.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(25.0))
a_ua.location = (0.02, -0.01, 0.03)
add_constraints(a_ua, "A_ACTIVE", False, "A_MUTED", True)
a_ua["IK_FK"] = 0.25

a_sp = arm_a.pose.bones["DEF-spine.003"]
a_sp.rotation_mode = "XYZ"
a_sp.rotation_euler = (0.2, -0.1, 0.15)

a_th = arm_a.pose.bones["DEF-thigh.L"]
a_th.rotation_mode = "QUATERNION"
a_th.rotation_quaternion = Quaternion((0.0, 1.0, 0.0), math.radians(-18.0))
a_th.location = (0.01, -0.02, 0.03)
a_th["IK_FK"] = 0.75

# ArmB 基线：与 A 故意不同（同骨名、不同旋转模式/矩阵/约束静音/IK_FK）
b_ua = arm_b.pose.bones["DEF-upper_arm.L"]
b_ua.rotation_mode = "XYZ"
b_ua.rotation_euler = (0.35, -0.25, 0.15)
b_ua.location = (-0.03, 0.02, 0.01)
add_constraints(b_ua, "B_ON", True, "B_OFF", False)
b_ua["IK_FK"] = 0.6

b_sp = arm_b.pose.bones["DEF-spine.003"]
b_sp.rotation_mode = "QUATERNION"
b_sp.rotation_quaternion = Quaternion((0.0, 0.0, 1.0), math.radians(12.0))

b_th = arm_b.pose.bones["DEF-thigh.L"]
b_th.rotation_mode = "QUATERNION"
b_th.rotation_quaternion = Quaternion((0.3, 0.2, 0.5), 0.4)
b_th.location = (-0.01, 0.02, -0.02)
b_th["IK_FK"] = 0.1

bpy.context.view_layer.objects.active = arm_a
baseline_a = pose_snapshot(arm_a)
baseline_b = pose_snapshot(arm_b)


def meshes_for(arm):
    return sorted(
        o.name for o in bpy.data.objects
        if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)
    )


def diff_keys(base, snap):
    return [k for k in base if snap.get(k) != base[k]]


def active_name():
    ob = getattr(bpy.context.view_layer.objects, "active", None)
    return ob.name if ob is not None else None


def audit_call(label, want_arm):
    out = work / ("audit_%s.json" % label)
    buf = io.StringIO()
    raised, rc, doc = "", None, None
    active_before = active_name()
    scene_before = bpy.context.scene.name
    try:
        with contextlib.redirect_stdout(buf):
            rc = int(ba.main(["--", "--arm", want_arm, "--out", str(out)]))
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ + ":" + str(e)
    if out.is_file():
        doc = json.loads(out.read_text(encoding="utf-8"))
    snap_a, snap_b = pose_snapshot(arm_a), pose_snapshot(arm_b)
    return {
        "label": label,
        "want_arm": want_arm,
        "rc": rc,
        "raised": raised,
        "report_file": out.name,
        "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "other_armatures": sorted(((doc or {}).get("other_armatures") or {}).keys()),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "xtalk_rows": len((doc or {}).get("xtalk") or []),
        "active_before": active_before,
        "active_after": active_name(),
        "scene_before": scene_before,
        "scene_after": bpy.context.scene.name,
        "A_equal": snap_a == baseline_a,
        "B_equal": snap_b == baseline_b,
        "A_diff": diff_keys(baseline_a, snap_a),
        "B_diff": diff_keys(baseline_b, snap_b),
        "A_snapshot": None if snap_a == baseline_a else snap_a,
        "B_snapshot": None if snap_b == baseline_b else snap_b,
        "stdout_tail": buf.getvalue()[-1200:],
    }


checks = []
for rnd in range(1, 4):
    for phase, want in enumerate(("ArmA", "ArmB", "ArmA"), 1):
        checks.append(audit_call("r%d_p%d_%s" % (rnd, phase, want), want))

# B 中途异常：审计已被允许修改 B 的姿态后抛错；事务必须同时还原 B 且不碰 A。
orig_hair = ba.audit_hair


def boom_hair(arm, meshes, modes=None):
    pb = arm.pose.bones["DEF-upper_arm.L"]
    pb.rotation_mode = "XYZ"
    pb.location = (0.5, -0.4, 0.3)
    raise RuntimeError("injected multi-arm B audit failure")


ba.audit_hair = boom_hair
try:
    exc_check = audit_call("exception_B", "ArmB")
finally:
    ba.audit_hair = orig_hair
checks.append(exc_check)

# 异常后继续审计 A 与 B，确认没有跨骨架/跨轮次残留。
checks.append(audit_call("after_exception_A", "ArmA"))
checks.append(audit_call("after_exception_B", "ArmB"))

# 依赖图交叉验证：只改 B 的姿态并强制刷新求值，A 的逐骨世界矩阵必须保持基线。
snap_b_hold = pose_state.capture_pose_transform(arm_b)
b_ua.rotation_euler = (0.8, 0.6, -0.5)
b_ua.location = (0.12, -0.09, 0.07)
b_th.location = (0.06, -0.04, 0.05)
flush()
world_a_while_b_posed = pose_snapshot(arm_a)["world"]
pose_state.restore_pose_transform(arm_b, snap_b_hold, flush=flush)
depsgraph_isolated = world_a_while_b_posed == baseline_a["world"]
depsgraph_restored_b = pose_snapshot(arm_b) == baseline_b

snap_arm_bound = pose_state.capture_pose_transform(arm_a).get("arm") is arm_a
result = {
    "armatures": sorted(ARMS),
    "meshes_a": meshes_for(arm_a),
    "meshes_b": meshes_for(arm_b),
    "baseline_modes_a": baseline_a["modes"],
    "baseline_modes_b": baseline_b["modes"],
    "baseline_constraints_a": baseline_a["constraints"]["DEF-upper_arm.L"],
    "baseline_constraints_b": baseline_b["constraints"]["DEF-upper_arm.L"],
    "baseline_ik_fk_a": baseline_a["ik_fk"],
    "baseline_ik_fk_b": baseline_b["ik_fk"],
    "baseline_non_identity_a": sorted(
        n for n, b in baseline_a["basis"].items()
        if any(abs(b[i * 4 + j] - (1.0 if i == j else 0.0)) > 1e-5
               for i in range(4) for j in range(4))),
    "baseline_non_identity_b": sorted(
        n for n, b in baseline_b["basis"].items()
        if any(abs(b[i * 4 + j] - (1.0 if i == j else 0.0)) > 1e-5
               for i in range(4) for j in range(4))),
    "baseline_world_differs": baseline_a["world"] != baseline_b["world"],
    "snapshot_arm_bound": snap_arm_bound,
    "depsgraph_a_world_stable_while_b_posed": depsgraph_isolated,
    "depsgraph_b_restored": depsgraph_restored_b,
    "checks": checks,
    "final_equal_a": pose_snapshot(arm_a) == baseline_a,
    "final_equal_b": pose_snapshot(arm_b) == baseline_b,
}
(work / "multi_arm_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("MULTI_ARM_PROBE OK", work / "multi_arm_result.json")