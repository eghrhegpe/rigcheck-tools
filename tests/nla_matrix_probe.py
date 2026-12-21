# -*- coding: utf-8 -*-
"""真实 Blender 多 Track NLA + Strip 参数组合的审计隔离探针。

独立测试矩阵：
1. 语义矩阵：在默认帧 9 同时求值直接 Action(nla_active) + 3 条 NLA Track，
   分别与独立直接 Action 参考比较（base REPLACE、add ADD、time repeat=2/scale=2）；
   ADD 重叠骨逐通道验证 base+add 加法；切到 REPLACE 后验证覆盖语义。
2. 时间矩阵：验证 repeat=2、scale=2 的场景帧→Action 帧映射（周期重启），
   以及临时 scale=1 / repeat=1 时映射按 Blender 真实求值改变。
3. 审计矩阵：在默认组合、周期边界帧17、REPLACE 混合、仅 NLA、scale 中帧5
   五种状态分别运行 bind_audit --arm NlaArm，比较进入/退出完整快照（姿态、
   Action/NLA/Strip 全部参数、帧与活动对象），并在审计后跨帧回刷再比对基线；
   另注入 audit_hair 异常与异常后重跑，验证读数摘要与状态恢复。
"""
import contextlib
import hashlib
import io
import json
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_audit as ba  # noqa: E402

ARM_NAME = "NlaArm"
ACTIVE_BONES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004", "DEF-spine.005")
BASE_BONES = ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
ADD_BONES = ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-spine.006")
OVERLAP_BONES = ("DEF-upper_arm.L", "DEF-forearm.L")
BASE_ONLY_BONES = ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
TIME_BONES = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R", "DEF-f_pinky.03.R",
              "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R")

arm = bpy.data.objects[ARM_NAME]
bpy.context.view_layer.objects.active = arm


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def eval_at(frame):
    """跨帧强制重算，避免同一帧早退或参数变更后求值滞后。"""
    sc = bpy.context.scene
    sc.frame_set(int(frame) - 1)
    flush()
    sc.frame_set(int(frame))
    flush()


def slot_for(act):
    if act is None:
        return None
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + arm.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def anim_snapshot():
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
                "blend_in": round(float(getattr(s, "blend_in", 0.0)), 5),
                "blend_out": round(float(getattr(s, "blend_out", 0.0)), 5),
                "use_auto_blend": bool(getattr(s, "use_auto_blend", False)),
                "extrapolation": s.extrapolation,
                "use_reverse": bool(s.use_reverse),
                "use_sync_length": bool(getattr(s, "use_sync_length", False)),
                "influence": round(float(s.influence), 5),
                "use_animated_influence": bool(getattr(s, "use_animated_influence", False)),
                "use_animated_time": bool(getattr(s, "use_animated_time", False)),
                "strip_time": round(float(getattr(s, "strip_time", 0.0)), 5),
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
        "arm": arm.name,
        "modes": {pb.name: pb.rotation_mode for pb in arm.pose.bones},
        "euler": {pb.name: [round(float(v), 5) for v in pb.rotation_euler]
                  for pb in arm.pose.bones},
        "location": {pb.name: [round(float(v), 5) for v in pb.location]
                     for pb in arm.pose.bones},
        "scale": {pb.name: [round(float(v), 5) for v in pb.scale]
                  for pb in arm.pose.bones},
        "basis": {pb.name: [round(float(v), 5) for row in pb.matrix_basis for v in row]
                  for pb in arm.pose.bones},
        "world": {pb.name: [round(float(v), 5)
                            for row in (arm.matrix_world @ pb.matrix) for v in row]
                  for pb in arm.pose.bones},
        "anim": anim_snapshot(),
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
    return not out, out[:24]


def local_pose(snap, bones=None):
    names = list(bones) if bones is not None else sorted(snap["euler"])
    return {b: {"euler": snap["euler"][b], "location": snap["location"][b]}
            for b in names}


def _round_tuple(vals, digits=5):
    return [round(float(v), digits) for v in vals]


def add_local_pose(base_snap, add_snap, bones):
    return {
        "euler": {b: _round_tuple(a + c for a, c in zip(base_snap["euler"][b],
                                                        add_snap["euler"][b]))
                  for b in bones},
        "location": {b: _round_tuple(a + c for a, c in zip(base_snap["location"][b],
                                                           add_snap["location"][b]))
                     for b in bones},
    }


def strip_of(track_name):
    return arm.animation_data.nla_tracks[track_name].strips[0]


def configure_time_strip(repeat, scale):
    s = strip_of("time_track")
    s.repeat = 1.0
    s.scale = 1.0
    s.repeat = float(repeat)
    s.scale = float(scale)
    expected_end = 1.0 + 8.0 * float(repeat) * float(scale)
    assert abs(float(s.frame_end) - expected_end) < 1e-3, (s.frame_end, expected_end)


def apply_config(active="nla_active", current_frame=9, add_blend="ADD",
                 add_muted=False, time_muted=False, base_muted=False,
                 time_repeat=2.0, time_scale=2.0):
    ad = arm.animation_data or arm.animation_data_create()
    act = bpy.data.actions.get(active) if active else None
    ad.action = act
    if act is not None:
        ad.action_slot = slot_for(act)
    ad.use_nla = True
    arm.animation_data.nla_tracks["base_track"].mute = bool(base_muted)
    arm.animation_data.nla_tracks["add_track"].mute = bool(add_muted)
    arm.animation_data.nla_tracks["time_track"].mute = bool(time_muted)
    strip_of("add_track").blend_type = add_blend
    configure_time_strip(time_repeat, time_scale)
    eval_at(current_frame)
    reset_pose()
    eval_at(current_frame)
    return snapshot_all()


def direct_pose(action_name, action_frame):
    ad = arm.animation_data
    act = bpy.data.actions[action_name]
    ad.action = act
    ad.action_slot = slot_for(act)
    ad.use_nla = False
    eval_at(action_frame)
    reset_pose()
    eval_at(action_frame)
    return snapshot_all()


def ck_eq(a_snap, b_snap, bones, fields=("euler", "location")):
    a = {b: {f: a_snap[f][b] for f in fields} for b in bones}
    b = {b: {f: b_snap[f][b] for f in fields} for b in bones}
    return tolerant_equal(a, b)


def nonzero(snap, bones):
    for b in bones:
        if any(abs(v) > 1e-4 for v in snap["euler"][b]) or \
                any(abs(v) > 1e-4 for v in snap["location"][b]):
            return True
    return False


def pose_digest(snap):
    core = {"euler": snap["euler"], "location": snap["location"],
            "scale": snap["scale"], "world": snap["world"]}
    raw = json.dumps(core, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def digest_report(doc):
    strip = {k: doc.get(k) for k in ("verdict", "warnings", "xtalk", "stretch_worst",
                                     "stretch", "weights", "leaks", "xtalk_hits")}
    raw = json.dumps(strip, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# ---------- 1) 语义矩阵：多 Track 同时求值与 blend 覆盖/叠加 ----------
combined9 = apply_config(current_frame=9)
ref_active9 = direct_pose("nla_active", 9)
ref_base9 = direct_pose("nla_base", 9)
ref_add9 = direct_pose("nla_add", 9)
ref_time = {f: direct_pose("nla_time", f) for f in (1, 3, 5, 9)}
time9 = apply_config(current_frame=9)  # 恢复默认组合，供后面的矩阵使用

layer_checks = {
    "active_spine": ck_eq(combined9, ref_active9, ACTIVE_BONES, ("euler",)),
    "base_only_bones": ck_eq(combined9, ref_base9, BASE_ONLY_BONES),
    "add_only_spine006": ck_eq(combined9, ref_add9, ("DEF-spine.006",), ("euler",)),
    "add_overlap_equals_base_plus_add": ck_eq(
        combined9, add_local_pose(ref_base9, ref_add9, OVERLAP_BONES), OVERLAP_BONES),
    "time_right_bones": ck_eq(combined9, ref_time[5], TIME_BONES),
}
semantic = {
    "layers": {k: {"match": v[0], "diff": v[1]} for k, v in layer_checks.items()},
    "sources_nonzero": {
        "active": nonzero(combined9, ACTIVE_BONES),
        "base": nonzero(combined9, BASE_ONLY_BONES),
        "add_overlap": nonzero(combined9, OVERLAP_BONES),
        "time": nonzero(combined9, TIME_BONES),
    },
}

# 默认 ADD：重叠骨上既不等 base 也不等 add，而是两者逐通道之和（已由上面校验）。
replace9 = apply_config(current_frame=9, add_blend="REPLACE")
replace_checks = {
    "overlap_equals_add_only": ck_eq(replace9, ref_add9, OVERLAP_BONES),
    "base_only_kept": ck_eq(replace9, ref_base9, BASE_ONLY_BONES),
    "time_kept": ck_eq(replace9, ref_time[5], TIME_BONES),
    "active_kept": ck_eq(replace9, ref_active9, ACTIVE_BONES, ("euler",)),
    "replace_differs_from_add": not ck_eq(replace9, combined9, OVERLAP_BONES)[0],
}
semantic["replace_blend"] = {
    k: ({"match": v[0], "diff": v[1]} if isinstance(v, tuple)
        else {"match": bool(v), "diff": []})
    for k, v in replace_checks.items()
}
restored_add9 = apply_config(current_frame=9, add_blend="ADD")
rt_same, rt_diff = tolerant_equal(restored_add9, time9)
semantic["add_replace_roundtrip"] = {"equal": rt_same, "diff": rt_diff}

# ---------- 2) 时间矩阵：repeat=2, scale=2 的真实帧映射 ----------
time_rows = []
for scene_frame, action_frame in ((1, 1), (5, 3), (9, 5), (17, 1),
                                  (21, 3), (25, 5), (33, 9)):
    snap = apply_config(active=None, current_frame=scene_frame,
                        base_muted=True, add_muted=True, time_muted=False,
                        time_repeat=2.0, time_scale=2.0)
    same, diff = ck_eq(snap, ref_time[action_frame], TIME_BONES)
    time_rows.append({"scene_frame": scene_frame, "action_frame": action_frame,
                      "match": same, "diff": diff, "world": snap["world"]})

time_cycle = {
    "repeat_cycle_mid_equal": tolerant_equal(time_rows[1]["world"], time_rows[4]["world"])[0],
    "repeat_cycle_end_equal": tolerant_equal(time_rows[2]["world"], time_rows[5]["world"])[0],
    "not_constant_across_time": not tolerant_equal(time_rows[1]["world"],
                                                    time_rows[2]["world"])[0],
}
for r in time_rows:
    r.pop("world", None)

scale1 = apply_config(active=None, current_frame=5, base_muted=True, add_muted=True,
                      time_muted=False, time_repeat=2.0, time_scale=1.0)
scale1_direct5 = direct_pose("nla_time", 5)
scale1_same, scale1_diff = ck_eq(scale1, scale1_direct5, TIME_BONES)
scale1_vs_default_same, scale1_vs_default_diff = ck_eq(scale1, ref_time[3], TIME_BONES)

repeat1 = apply_config(active=None, current_frame=17, base_muted=True, add_muted=True,
                       time_muted=False, time_repeat=1.0, time_scale=2.0)
repeat1_direct9 = direct_pose("nla_time", 9)
repeat1_same, repeat1_diff = ck_eq(repeat1, repeat1_direct9, TIME_BONES)
default17 = apply_config(active=None, current_frame=17, base_muted=True, add_muted=True,
                         time_muted=False, time_repeat=2.0, time_scale=2.0)
repeat_effect_same, repeat_effect_diff = ck_eq(repeat1, default17, TIME_BONES)

time_matrix = {
    "rows": time_rows,
    "cycle": time_cycle,
    "scale_one_at_f5": {"matches_direct_action_f5": scale1_same,
                        "diff": scale1_diff,
                        "differs_from_default_scale2_f5": not scale1_vs_default_same,
                        "effect_diff": scale1_vs_default_diff},
    "repeat_one_at_f17": {"matches_direct_action_f9": repeat1_same,
                          "diff": repeat1_diff,
                          "differs_from_default_repeat2_f17": not repeat_effect_same,
                          "effect_diff": repeat_effect_diff},
}

# ---------- 3) 审计隔离矩阵 ----------
SCENARIOS = (
    ("default_add_f9", dict(current_frame=9), False),
    ("repeat_boundary_f17", dict(current_frame=17), False),
    ("blend_replace_f9", dict(current_frame=9, add_blend="REPLACE"), False),
    ("nla_only_f9", dict(current_frame=9, active=None), False),
    ("time_scaled_f5", dict(current_frame=5), False),
    ("exception_add_f9", dict(current_frame=9), True),
    ("after_exception_f9", dict(current_frame=9), False),
)


def audit_call(label, cfg, inject):
    snap_base = apply_config(**cfg)
    current_frame = int(cfg.get("current_frame", 9))
    out = work / ("audit_%s.json" % label)
    orig_hair = ba.audit_hair

    def boom_hair(a, meshes, modes=None):
        pb = a.pose.bones["DEF-upper_arm.L"]
        pb.rotation_euler = (0.9, -0.8, 0.7)
        pb.location = (0.4, -0.3, 0.2)
        raise RuntimeError("injected nla matrix audit failure")

    buf = io.StringIO()
    raised, rc, doc = "", None, None
    if inject:
        ba.audit_hair = boom_hair
    try:
        try:
            with contextlib.redirect_stdout(buf):
                rc = int(ba.main(["--", "--arm", ARM_NAME, "--out", str(out)]))
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__ + ":" + str(e)
    finally:
        ba.audit_hair = orig_hair
    if out.is_file():
        doc = json.loads(out.read_text(encoding="utf-8"))
    after = snapshot_all()
    same, diff = tolerant_equal(snap_base, after)

    other = 17 if current_frame != 17 else 5
    eval_at(other)
    eval_at(current_frame)
    scrubbed = snapshot_all()
    scrub_same, scrub_diff = tolerant_equal(snap_base, scrubbed)

    return {
        "label": label,
        "config": cfg,
        "inject": inject,
        "frame": current_frame,
        "rc": rc,
        "raised": raised,
        "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "digest": digest_report(doc) if doc is not None else None,
        "xtalk_rows": len((doc or {}).get("xtalk") or []),
        "pose_digest": pose_digest(snap_base),
        "unchanged": same,
        "diff": diff,
        "scrub_equal": scrub_same,
        "scrub_diff": scrub_diff,
        "before": snap_base if not same else None,
        "after": after if not same else None,
        "stdout_tail": buf.getvalue()[-1000:],
    }


audit_rows = [audit_call(label, cfg, inject) for label, cfg, inject in SCENARIOS]

# 收尾恢复默认配置，比较恢复后的语义矩阵与最初一致。
final_default = apply_config(current_frame=9)
final_same, final_diff = tolerant_equal(final_default, time9)

result = {
    "semantic": semantic,
    "time_matrix": time_matrix,
    "audit_rows": audit_rows,
    "default_anim": time9["anim"],
    "final_matches_default": final_same,
    "final_diff": final_diff,
}
(work / "nla_matrix_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("NLA_MATRIX_PROBE OK", work / "nla_matrix_result.json")