# -*- coding: utf-8 -*-
"""真实 Blender 非 Rigify 欧拉 Action / NLA 混合审计隔离探针。

EulerArm：全部 XYZ 骨，当前 active action=euler_direct 且未静音 NLA track(euler_nla)；
MixedArm：混合 QUATERNION/XYZ 非默认姿态（无 Action）。
覆盖：纯欧拉 Action+NLA 连续两次审计、Action 切换（direct→alt→NLA-only→direct）、
混合旋转模式骨架交替审计、审计中途异常退出后再次审计；每步比较完整姿态（mode/basis/
约束/IK_FK/逐骨世界矩阵）、Action/slot/use_nla/NLA track+strip 状态、场景帧、活动对象，
并比较正常审计与异常后审计的判词/读数摘要（不依赖上一次残留状态）。
"""
import contextlib
import hashlib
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


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def eval_at(frame):
    """跨帧强制重算：Blender 对同一帧 frame_set 可能早退，NLA mute 等改动的求值会滞后。"""
    sc = bpy.context.scene
    sc.frame_set(int(frame) - 1)
    flush()
    sc.frame_set(int(frame))
    flush()


euler = bpy.data.objects["EulerArm"]
mixed = bpy.data.objects["MixedArm"]


def rig_snapshot(arm):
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
        "anim": anim_snapshot(arm),
    }


def anim_snapshot(arm):
    ad = getattr(arm, "animation_data", None)
    if ad is None:
        return None
    tracks = []
    for t in getattr(ad, "nla_tracks", []) or []:
        strips = []
        for s in getattr(t, "strips", []) or []:
            strips.append({
                "name": s.name,
                "action": s.action.name if s.action is not None else None,
                "action_slot": getattr(getattr(s, "action_slot", None), "identifier", None),
                "mute": bool(s.mute),
                "frame_start": round(float(s.frame_start), 5),
                "frame_end": round(float(s.frame_end), 5),
                "action_frame_start": round(float(s.action_frame_start), 5),
                "action_frame_end": round(float(s.action_frame_end), 5),
                "scale": round(float(s.scale), 5),
                "repeat": round(float(s.repeat), 5),
                "blend_type": s.blend_type,
                "extrapolation": s.extrapolation,
                "use_reverse": bool(s.use_reverse),
                "influence": round(float(s.influence), 5),
            })
        tracks.append({"name": t.name, "mute": bool(t.mute), "strips": strips})
    return {
        "action": ad.action.name if ad.action is not None else None,
        "action_slot": getattr(getattr(ad, "action_slot", None), "identifier", None),
        "use_nla": bool(ad.use_nla),
        "tracks": tracks,
    }


def active_name():
    ob = getattr(bpy.context.view_layer.objects, "active", None)
    return ob.name if ob is not None else None


def snapshot_all():
    flush()
    sc = bpy.context.scene
    return {
        "euler": rig_snapshot(euler),
        "mixed": rig_snapshot(mixed),
        "frame": [int(sc.frame_current), round(float(sc.frame_subframe), 5)],
        "active": active_name(),
        "scene": sc.name,
    }


def _num_diff(a, b, path, out, tol=1e-4):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(path + "." + k)
            else:
                _num_diff(a[k], b[k], path + "." + k, out, tol)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(path)
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _num_diff(x, y, "%s[%d]" % (path, i), out, tol)
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None \
            or isinstance(a, str) or isinstance(b, str):
        if a != b:
            out.append(path)
    else:
        if abs(float(a) - float(b)) > tol:
            out.append(path)


def tolerant_equal(a, b, tol=1e-4):
    out = []
    _num_diff(a, b, "$", out, tol)
    return not out, out[:20]


def slot_for(arm, act):
    if act is None:
        return None
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + arm.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


def set_state(action_name, track_mute=False):
    """切换 EulerArm 的 active action 与 NLA track mute，并停在帧 9 重新求值。"""
    ad = euler.animation_data or euler.animation_data_create()
    act = bpy.data.actions.get(action_name) if action_name else None
    ad.action = act
    if act is not None:
        ad.action_slot = slot_for(euler, act)
    ad.use_nla = True
    track = ad.nla_tracks["euler_nla_track"]
    track.mute = bool(track_mute)
    for st in track.strips:
        st.mute = False
    eval_at(9)


def clear_pose(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def reset_pose(arm):
    """只清姿态通道，不改 rotation_mode / 约束 / IK_FK，再让动画从干净基线重算。"""
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


# MixedArm 基线：混合旋转模式 + 非默认矩阵/约束/IK_FK（与 EulerArm 的纯欧拉 Action 交替）
clear_pose(mixed)
for pb in mixed.pose.bones:
    pb.matrix_basis.identity()
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (0.0, 0.0, 0.0)

m_ua = mixed.pose.bones["DEF-upper_arm.L"]
m_ua.rotation_mode = "QUATERNION"
m_ua.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(22.0))
m_ua.location = (0.015, -0.012, 0.02)
c1 = m_ua.constraints.new("LIMIT_LOCATION")
c1.name = "M_ACTIVE"
c1.mute = False
c2 = m_ua.constraints.new("LIMIT_ROTATION")
c2.name = "M_MUTED"
c2.mute = True
m_ua["IK_FK"] = 0.35

m_sp = mixed.pose.bones["DEF-spine.003"]
m_sp.rotation_mode = "XYZ"
m_sp.rotation_euler = (0.18, -0.12, 0.09)

m_th = mixed.pose.bones["DEF-thigh.L"]
m_th.rotation_mode = "QUATERNION"
m_th.rotation_quaternion = Quaternion((0.0, 1.0, 0.0), math.radians(-15.0))
m_th.location = (0.01, -0.02, 0.025)
m_th["IK_FK"] = 0.8

bpy.context.view_layer.objects.active = euler
set_state("euler_direct", track_mute=False)
baseline_direct = snapshot_all()


def digest_report(doc):
    strip = {k: doc.get(k) for k in ("verdict", "warnings", "xtalk", "stretch_worst",
                                     "stretch", "weights", "leaks", "xtalk_hits")}
    raw = json.dumps(strip, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def audit_call(label, want_arm):
    out = work / ("audit_%s.json" % label)
    buf = io.StringIO()
    raised, rc, doc = "", None, None
    before = snapshot_all()
    try:
        with contextlib.redirect_stdout(buf):
            rc = int(ba.main(["--", "--arm", want_arm, "--out", str(out)]))
    except Exception as e:  # noqa: BLE001
        raised = type(e).__name__ + ":" + str(e)
    if out.is_file():
        doc = json.loads(out.read_text(encoding="utf-8"))
    after = snapshot_all()
    same, diff = tolerant_equal(before, after)
    return {
        "label": label,
        "want_arm": want_arm,
        "rc": rc,
        "raised": raised,
        "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "digest": digest_report(doc) if doc is not None else None,
        "xtalk_rows": len((doc or {}).get("xtalk") or []),
        "unchanged": same,
        "diff": diff,
        "before": before if not same else None,
        "after": after if not same else None,
        "stdout_tail": buf.getvalue()[-1000:],
    }


checks = []
# 1) 纯欧拉直接 Action + 未静音 NLA 混合：连续两次审计
checks.append(audit_call("mixed_action_nla_1", "EulerArm"))
checks.append(audit_call("mixed_action_nla_2", "EulerArm"))
# 2) 混合旋转模式骨架交替审计，再回到 EulerArm
checks.append(audit_call("mixed_mode_arm", "MixedArm"))
checks.append(audit_call("euler_after_mixed_mode", "EulerArm"))

# 3) 切换 active Action：euler_alt（仍与 NLA 混合）
set_state("euler_alt", track_mute=False)
baseline_alt = snapshot_all()
checks.append(audit_call("action_alt_1", "EulerArm"))
checks.append(audit_call("action_alt_2", "EulerArm"))

# 4) 切到仅 NLA（active action=None，未静音 NLA track）
set_state(None, track_mute=False)
baseline_nla_only = snapshot_all()
checks.append(audit_call("nla_only", "EulerArm"))

# 5) 切回 euler_direct + NLA；应恢复与最初完全一致的 Action/NLA 与姿态语义
set_state("euler_direct", track_mute=False)
baseline_direct_back = snapshot_all()
checks.append(audit_call("action_back_direct", "EulerArm"))

# 6) 审计中途异常：B 模式类似地改姿态后抛错，必须恢复 Action/NLA 与 Euler/Mixed 姿态
orig_hair = ba.audit_hair


def boom_hair(arm, meshes, modes=None):
    pb = arm.pose.bones["DEF-upper_arm.L"]
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (0.9, -0.8, 0.7)
    pb.location = (0.4, -0.3, 0.2)
    raise RuntimeError("injected euler action audit failure")


ba.audit_hair = boom_hair
try:
    exc_check = audit_call("exception_euler", "EulerArm")
finally:
    ba.audit_hair = orig_hair
checks.append(exc_check)

# 7) 异常后再审计（直接 Action + NLA），读数摘要应与正常审计一致
checks.append(audit_call("after_exception", "EulerArm"))

# 8) 证明 NLA 确实参与当前混合姿态：
# 从干净姿态基线分别求值“直接 Action + NLA”与“仅直接 Action”，NLA 驱动的骨骼应明显变化；
# 切到仅 NLA 时，NLA 骨骼也应非静止（不能靠上一种状态残留的姿态冒充 NLA 求值）。
def eval_from_rest(action_name, track_mute):
    set_state(action_name, track_mute=track_mute)
    reset_pose(euler)
    eval_at(9)
    return rig_snapshot(euler)


mixed_unmuted = eval_from_rest("euler_direct", False)
mixed_muted = eval_from_rest("euler_direct", True)
nla_only_pose = eval_from_rest(None, False)
nla_effect = {
    "muted_world_differs": any(mixed_muted["world"][n] != mixed_unmuted["world"][n]
                               for n in mixed_muted["world"]),
    "nla_only_non_rest": any(
        any(abs(basis[i * 4 + j] - (1.0 if i == j else 0.0)) > 1e-4
            for i in range(4) for j in range(4))
        for basis in nla_only_pose["basis"].values()),
    "strip_influence": float(euler.animation_data.nla_tracks["euler_nla_track"].strips[0].influence or 0.0),
}
# 回到直接 Action + NLA 基线，供 final 对比
set_state("euler_direct", track_mute=False)
final_same, final_diff = tolerant_equal(snapshot_all(), baseline_direct_back)

result = {
    "nla_effect": nla_effect,
    "euler_all_xyz_baseline": all(m == "XYZ" for m in baseline_direct["euler"]["modes"].values()),
    "euler_modes_baseline": baseline_direct["euler"]["modes"],
    "mixed_anim_baseline": baseline_direct["mixed"]["anim"],
    "mixed_modes_baseline": {
        "DEF-upper_arm.L": baseline_direct["mixed"]["modes"]["DEF-upper_arm.L"],
        "DEF-spine.003": baseline_direct["mixed"]["modes"]["DEF-spine.003"],
        "DEF-thigh.L": baseline_direct["mixed"]["modes"]["DEF-thigh.L"],
    },
    "mixed_constraints": baseline_direct["mixed"]["constraints"]["DEF-upper_arm.L"],
    "mixed_ik_fk": baseline_direct["mixed"]["ik_fk"],
    "euler_direct_anim": baseline_direct["euler"]["anim"],
    "action_switch_back_equal": tolerant_equal(baseline_direct_back, baseline_direct)[0],
    "action_switch_back_diff": tolerant_equal(baseline_direct_back, baseline_direct)[1],
    "baseline_alt_anim": baseline_alt["euler"]["anim"],
    "baseline_nla_only_anim": baseline_nla_only["euler"]["anim"],
    "mixed_no_animation_data": baseline_direct["mixed"]["anim"] is None,
    "checks": checks,
    "final_matches_direct_back": final_same,
    "final_diff": final_diff,
}
(work / "euler_action_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("EULER_ACTION_PROBE OK", work / "euler_action_result.json")