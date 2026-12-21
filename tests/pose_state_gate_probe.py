# -*- coding: utf-8 -*-
"""真实 Blender 姿态状态探针：G6 失败取证/切面 + G8 四元数动作 + 异常退出恢复。"""
import json, os, sys
from pathlib import Path
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_gate as bg
from core import pose_state, pose_sweep as ps, pose_prims as pp

arm = bpy.data.objects["PassRig"]
meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.parent == arm]
act = bpy.data.actions["walk_fixture"]
bg.reports_root = lambda: work

def bind_action():
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    slots = list(getattr(act, "slots", []) or [])
    ad.action_slot = next((s for s in slots
                           if getattr(s, "identifier", "") == "OBPassRig"), None)
    return ad

def action_snapshot():
    ad0 = arm.animation_data
    prev_action = ad0.action if ad0 else None
    prev_slot = ad0.action_slot if ad0 else None
    ad = bind_action()
    out = {}
    for f in (1, 9, 17, 25, 33):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()
        rows = {}
        for pb in arm.pose.bones:
            rows[pb.name] = {
                "q": [round(float(v), 6) for v in pb.rotation_quaternion],
                "m": [round(float(v), 6) for row in (arm.matrix_world @ pb.matrix) for v in row],
            }
        out[str(f)] = rows
    ad.action = prev_action
    if prev_action is not None:
        ad.action_slot = prev_slot
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    return out

def peak_quat(snap):
    return max(abs(v) for fr in snap.values() for row in fr.values() for v in row["q"])


def quat_axis_peak(snap):
    return max((v[1] * v[1] + v[2] * v[2] + v[3] * v[3]) ** 0.5
               for fr in snap.values() for row in fr.values() for v in [row["q"]])

def pose_cleared():
    return all(all(abs(float(pb.matrix_basis[i][j]) - (1.0 if i == j else 0.0)) < 1e-6
                   for i in range(4) for j in range(4)) for pb in arm.pose.bones)

modes_before = pose_state.capture_rotation_modes(arm)
snap_before = action_snapshot()

common = [
    "--limit-skin", "0.1", "--g6-abs-mm", "0",
    "--torso-classes", "skin", "--torso-skin", "fail", "--torso-abs-floor", "0",
    "--torso-bones", "DEF-spine.002,DEF-spine.003,DEF-spine.004", "--torso-deg", "30",
    "--section-matrix", "0", "--finger-mode", "off", "--clip-pick", "walk_fixture",
]
outs = []
runs = []
for tag, extra in (("r1", []), ("r2", []), ("r3", ["--no-section"])):
    out = work / ("gate_%s.json" % tag)
    rc = int(bg.main(["--", "--json", str(out)] + common + extra))
    modes = pose_state.capture_rotation_modes(arm)
    snap = action_snapshot()
    doc = json.loads(out.read_text(encoding="utf-8"))
    runs.append({
        "tag": tag, "rc": rc,
        "modes_equal": modes == modes_before,
        "snap_equal": snap == snap_before,
        "pose_cleared": pose_cleared(),
        "shot_exists": bool(doc["g6"].get("auto_shot")) and Path(doc["g6"]["auto_shot"]).is_file(),
        "section": doc["g6t"].get("auto_section") or "",
        "section_exists": bool(doc["g6t"].get("auto_section")) and Path(doc["g6t"]["auto_section"]).is_file(),
        "verdicts": {
            "gate": doc["verdict"],
            "g6": doc["g6"]["verdict"], "g6_raw": doc["g6"]["verdict_raw"],
            "g6t": doc["g6t"]["verdict"], "g8": doc["g8"]["verdict"],
            "clips": doc["g8"].get("clips"),
        },
        "g8": doc["g8"],
        "g6_shot": doc["g6"].get("auto_shot") or "",
        "g6t_section": doc["g6t"].get("auto_section") or "",
    })

# 异常退出恢复：sweep 途中抛错 / 清姿态回调本身抛错，都必须恢复 rotation_mode
orig_pose2 = ps._pose2
def boom_pose2(a, bone, ax, az):
    a.pose.bones[bone].rotation_mode = "XYZ"
    raise RuntimeError("injected sweep failure")
ps._pose2 = boom_pose2
exc_raised = False
try:
    ps.sweep(arm, meshes, ["DEF-upper_arm.L"], [30.0], [0.0])
except RuntimeError:
    exc_raised = True
finally:
    ps._pose2 = orig_pose2
modes_after_body_exc = pose_state.capture_rotation_modes(arm)
pose_cleared_after_body_exc = pose_cleared()

pp._clear(arm)
pose_state.restore_rotation_modes(arm, modes_before)
orig_clear = ps._clear
def boom_clear(a):
    a.pose.bones["DEF-upper_arm.L"].rotation_mode = "XYZ"
    raise RuntimeError("injected clear failure")
ps._clear = boom_clear
clear_exc_raised = False
try:
    ps.sweep(arm, meshes, ["DEF-upper_arm.L"], [30.0], [0.0])
except RuntimeError:
    clear_exc_raised = True
finally:
    ps._clear = orig_clear
modes_after_clear_exc = pose_state.capture_rotation_modes(arm)
# 用真实清理恢复现场，避免影响下次快照
ps._clear(arm)
pose_state.restore_rotation_modes(arm, modes_before)

# G6t 自动切面异常：hottest_z 已把骨改成 XYZ 后 render_slice 抛错，仍须清姿态+恢复模式
from core import section_compare as sc_mod
orig_render_slice = sc_mod.render_slice
def boom_render_slice(*a, **k):
    raise RuntimeError("injected section failure")
sc_mod.render_slice = boom_render_slice
section_exc_raised = False
try:
    bg.auto_section({}, "arm_L", "DEF-spine.002", -30.0, str(work / "boom_section.png"), arm=arm)
except RuntimeError:
    section_exc_raised = True
finally:
    sc_mod.render_slice = orig_render_slice
modes_after_section_exc = pose_state.capture_rotation_modes(arm)
pose_cleared_after_section_exc = pose_cleared()

# G6 特写异常：摆好姿势后写图阶段抛错，仍须清姿态+恢复模式
blocker = work / "blocker_file"
blocker.write_text("x", encoding="utf-8")
closeup_row = {"part": "arm_L", "bone": "DEF-upper_arm.L", "x": -60.0, "z": -60.0,
               "at": [0.5, 0.0, 1.38]}
closeup_exc_raised = False
try:
    bg._g6_closeup(arm, closeup_row, str(blocker / "boom.png"))
except OSError:
    closeup_exc_raised = True
modes_after_closeup_exc = pose_state.capture_rotation_modes(arm)
pose_cleared_after_closeup_exc = pose_cleared()

# bind_audit 中途抛异常：已临时把骨改成 XYZ，入口包装仍须恢复模式
from bind import bind_audit as ba
orig_audit_weights = ba.audit_weights
def boom_audit_weights(a, ms):
    a.pose.bones["DEF-upper_arm.L"].rotation_mode = "XYZ"
    raise RuntimeError("injected audit failure")
ba.audit_weights = boom_audit_weights
audit_exc_raised = False
try:
    ba.main(["--"])
except RuntimeError:
    audit_exc_raised = True
finally:
    ba.audit_weights = orig_audit_weights
modes_after_audit_exc = pose_state.capture_rotation_modes(arm)
ps._clear(arm)
pose_state.restore_rotation_modes(arm, modes_before)
snap_final = action_snapshot()

result = {
    "modes_before": modes_before,
    "snap_peak_quat": peak_quat(snap_before),
    "snap_quat_axis_peak": round(quat_axis_peak(snap_before), 6),
    "runs": runs,
    "exc": {
        "body_raised": exc_raised,
        "body_modes_equal": modes_after_body_exc == modes_before,
        "body_pose_cleared": pose_cleared_after_body_exc,
        "clear_raised": clear_exc_raised,
        "clear_modes_equal": modes_after_clear_exc == modes_before,
        "section_raised": section_exc_raised,
        "section_modes_equal": modes_after_section_exc == modes_before,
        "section_pose_cleared": pose_cleared_after_section_exc,
        "closeup_raised": closeup_exc_raised,
        "closeup_modes_equal": modes_after_closeup_exc == modes_before,
        "closeup_pose_cleared": pose_cleared_after_closeup_exc,
        "audit_raised": audit_exc_raised,
        "audit_modes_equal": modes_after_audit_exc == modes_before,
    },
    "final_snap_equal": snap_final == snap_before,
    "final_modes_equal": pose_state.capture_rotation_modes(arm) == modes_before,
}
(work / "probe_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("POSE_STATE_PROBE OK", work / "probe_result.json")
