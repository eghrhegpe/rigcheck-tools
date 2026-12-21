# -*- coding: utf-8 -*-
"""真实 Blender 检测链完整姿态事务探针：bind_audit + pose_sweep。

基线故意设置非默认姿态（混合 QUATERNION/XYZ 骨、平移、旋转、约束一启用一静音、
IK_FK 非 0 属性），调用 bind_audit / pose_sweep.sweep / sweep_union / tear_marks /
pose_sweep.main(--tpose) 及中途异常注入；每次退出都必须恢复进入前的完整姿态：
mode、matrix_basis、约束 mute、IK_FK 与求值后的逐骨世界矩阵。
"""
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
from core import pose_state, pose_sweep as ps  # noqa: E402

arm = bpy.data.objects["PassRig"]
meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.parent == arm]


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def pose_snapshot():
    flush()
    return {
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


# 基线：非默认手动姿态（不绑定 Action，避免动画覆盖手动矩阵）
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

ua = arm.pose.bones["DEF-upper_arm.L"]
ua.rotation_mode = "QUATERNION"
ua.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(25.0))
sp = arm.pose.bones["DEF-spine.003"]
sp.rotation_mode = "XYZ"
sp.rotation_euler = (0.2, -0.1, 0.15)
th = arm.pose.bones["DEF-thigh.L"]
th.rotation_mode = "QUATERNION"
th.rotation_quaternion = Quaternion((0.0, 1.0, 0.0), math.radians(-18.0))
th.location = (0.01, -0.02, 0.03)

c_active = ua.constraints.new("LIMIT_LOCATION")
c_active.name = "TX_ACTIVE"
c_active.mute = False
c_muted = ua.constraints.new("LIMIT_ROTATION")
c_muted.name = "TX_MUTED"
c_muted.mute = True

ua["IK_FK"] = 0.25
th["IK_FK"] = 0.75
flush()
baseline = pose_snapshot()


def record(name, fn):
    try:
        rc = fn()
        raised = ""
        result = rc
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ + ":" + str(e)
        result = None
    snap = pose_snapshot()
    return {
        "name": name,
        "raised": raised,
        "result": result,
        "pose_equal": snap == baseline,
        "diff_keys": [k for k in baseline if snap.get(k) != baseline[k]],
        "diff_basis": {n: [baseline["basis"][n], snap["basis"].get(n)]
                       for n in baseline["basis"] if snap["basis"].get(n) != baseline["basis"][n]},
        "snapshot": snap if snap != baseline else None,
    }


checks = []
checks.append(record("bind_audit_1", lambda: int(ba.main(["--"]))))
checks.append(record("bind_audit_2", lambda: int(ba.main(["--"]))))
checks.append(record("sweep", lambda: len(ps.sweep(
    arm, meshes, ["DEF-upper_arm.L"], [20.0], [0.0]))))
checks.append(record("sweep_union", lambda: len(ps.sweep_union(
    arm, meshes, ["DEF-upper_arm.L"], [20.0], [0.0]))))
checks.append(record("tear_marks", lambda: int(len(ps.tear_marks(
    arm, meshes, "DEF-upper_arm.L", 20.0, 0.0, limit=1.01)))))
checks.append(record("main_tpose", lambda: int(ps.main([
    "--", "--bone", "DEF-upper_arm.L", "--x", "-20,20,20", "--z", "0,20,20",
    "--tpose", "1", "--out", str(work / "sweep_main.json")]))))

# 中途异常：摆姿态并改矩阵/模式后抛错，完整姿态事务仍应恢复非默认基线矩阵
orig_pose2 = ps._pose2
def boom_pose2(a, bone, ax, az):
    pb = a.pose.bones.get(bone)
    if pb is not None:
        pb.rotation_mode = "XYZ"
        pb.matrix_basis = pb.matrix_basis.copy()
        pb.location = (0.4, 0.1, -0.2)
    raise RuntimeError("injected pose_sweep failure")
ps._pose2 = boom_pose2
try:
    checks.append(record("sweep_exception", lambda: len(ps.sweep(
        arm, meshes, ["DEF-upper_arm.L"], [20.0], [0.0]))))
finally:
    ps._pose2 = orig_pose2

# 中途异常后再次执行，确认没有累计污染
checks.append(record("sweep_after_exception", lambda: len(ps.sweep(
    arm, meshes, ["DEF-upper_arm.L"], [20.0], [0.0]))))

result = {
    "baseline_modes": baseline["modes"],
    "baseline_constraints": baseline["constraints"]["DEF-upper_arm.L"],
    "baseline_ik_fk": baseline["ik_fk"],
    "baseline_non_identity_bones": sorted(
        n for n, b in baseline["basis"].items()
        if any(abs(b[i * 4 + j] - (1.0 if i == j else 0.0)) > 1e-5
               for i in range(4) for j in range(4))),
    "checks": checks,
    "final_equal": pose_snapshot() == baseline,
    "sweep_json_exists": (work / "sweep_main.json").is_file(),
}
(work / "pose_transaction_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("POSE_TRANSACTION_PROBE OK", work / "pose_transaction_result.json")
