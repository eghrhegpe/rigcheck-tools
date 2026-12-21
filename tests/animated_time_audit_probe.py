# -*- coding: utf-8 -*-
"""真实 Blender Animated Strip Time 非线性映射 + 审计隔离探针。

独立验证：
1. 非线性时间映射：active Action `ast_driver` 通过 F-Curve 驱动 NLA Strip 的
   `strip_time`，场景 101/107/113/119/125/131/137/143/149 分别映射 Action 帧
   1/2/3/6/9/15/21/23/25；逐帧校验 strip_time 属性与完整骨架姿态（局部通道 +
   世界矩阵）等于该 Action 帧的直接 Action 求值；并验证与线性映射/关闭
   Animated Strip Time 不同。
2. 审计矩阵：场景帧 101/119/131/149 分别运行 bind_audit --arm AstArm，比较进入/
   退出的完整快照（姿态、世界矩阵、active Action/Slot、Strip 全部参数、驱动
   F-Curve 路径/键值/插值、场景帧与活动对象），审计后跨帧回刷再比基线；注入
   audit_hair 异常并验证异常后重跑读数摘要一致。
3. 现有 anim_action_eval 链路：build_action_plan 识别 animated time 采样域，
   iter_plan_frames 保留 action_frame=None，action_evaluation_context 保留
   strip_time 驱动 Action 并逐帧采到与独立直接 Action 参考一致的姿态。
"""
import contextlib
import hashlib
import io
import json
import sys
import traceback
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_audit as ba  # noqa: E402
from core import anim_action_eval as aae  # noqa: E402

ARM_NAME = "AstArm"
STRIP_PATH = ('animation_data.nla_tracks["ast_time_track"]'
              '.strips["ast_time_strip"].strip_time')
MAPPING = ((101, 1), (107, 2), (113, 3), (119, 6), (125, 9),
           (131, 15), (137, 21), (143, 23), (149, 25))
MAPPING_DICT = dict(MAPPING)

arm = bpy.data.objects[ARM_NAME]
bpy.context.view_layer.objects.active = arm
ad = arm.animation_data
walk = bpy.data.actions["ast_walk"]
driver = bpy.data.actions["ast_driver"]
strip = ad.nla_tracks["ast_time_track"].strips[0]


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def eval_at(frame):
    """跨帧强制重算；Animated Strip Time 的 strip_time 驱动曲线先于 NLA 求值更新，
    同一帧再刷一次，避免 NLA 使用上一帧缓存的 strip_time。"""
    sc = bpy.context.scene
    val = float(frame)
    whole = int(val)
    sub = val - whole
    sc.frame_set(whole - 1, subframe=0.0)
    flush()
    sc.frame_set(whole, subframe=sub)
    flush()
    sc.frame_set(whole, subframe=sub)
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


def fcurve_signature(act):
    if act is None:
        return []
    out = []
    for layer in getattr(act, "layers", []) or []:
        for lst in getattr(layer, "strips", []) or []:
            for cb in getattr(lst, "channelbags", []) or []:
                slot_id = getattr(getattr(cb, "slot", None), "identifier", None)
                for fc in getattr(cb, "fcurves", []) or []:
                    out.append({
                        "slot": slot_id,
                        "data_path": fc.data_path,
                        "array_index": int(fc.array_index),
                        "extrapolation": fc.extrapolation,
                        "keys": [[round(float(k.co[0]), 5), round(float(k.co[1]), 6),
                                  k.interpolation] for k in fc.keyframe_points],
                    })
    return sorted(out, key=lambda r: (r["data_path"], r["array_index"]))


def anim_snapshot():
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
                "use_animated_time": bool(getattr(s, "use_animated_time", False)),
                "use_animated_time_cyclic": bool(getattr(s, "use_animated_time_cyclic", False)),
                "strip_time": round(float(getattr(s, "strip_time", 0.0)), 5),
            })
        tracks.append({"name": t.name, "mute": bool(t.mute), "strips": strips})
    act = ad.action
    return {
        "action": act.name if act is not None else None,
        "action_slot": getattr(getattr(ad, "action_slot", None), "identifier", None),
        "use_nla": bool(ad.use_nla),
        "active_fcurves": fcurve_signature(act),
        "tracks": tracks,
    }


def active_name():
    ob = getattr(bpy.context.view_layer.objects, "active", None)
    return ob.name if ob is not None else None


def pose_snapshot():
    flush()
    return {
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
    }


def snapshot_all():
    sc = bpy.context.scene
    out = pose_snapshot()
    out.update({
        "anim": anim_snapshot(),
        "frame": [int(sc.frame_current), round(float(sc.frame_subframe), 5)],
        "active": active_name(),
        "scene": sc.name,
    })
    return out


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


def pose_equal(a_pose, b_pose, fields=("euler", "location", "basis", "world")):
    a = {f: a_pose[f] for f in fields}
    b = {f: b_pose[f] for f in fields}
    return tolerant_equal(a, b)


def pose_digest(snap):
    core = {k: snap[k] for k in ("modes", "euler", "location", "scale", "basis", "world")}
    raw = json.dumps(core, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def digest_report(doc):
    keep = {k: doc.get(k) for k in ("verdict", "warnings", "xtalk", "stretch_worst",
                                    "stretch", "weights", "leaks", "xtalk_hits")}
    raw = json.dumps(keep, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def apply_animated(frame=119, animated=True):
    ad.action = driver
    ad.action_slot = slot_for(driver)
    ad.use_nla = True
    ad.nla_tracks["ast_time_track"].mute = False
    strip.mute = False
    strip.use_animated_time = bool(animated)
    if hasattr(strip, "use_animated_time_cyclic"):
        strip.use_animated_time_cyclic = False
    eval_at(frame)
    reset_pose()
    eval_at(frame)
    return snapshot_all()


def direct_pose(action_frame):
    ad.action = walk
    ad.action_slot = slot_for(walk)
    ad.use_nla = False
    eval_at(action_frame)
    reset_pose()
    eval_at(action_frame)
    return pose_snapshot()


# ---------- 1) 非线性时间映射矩阵 ----------
direct_refs = {af: direct_pose(af) for af in sorted(set(MAPPING_DICT.values()) | {4})}
mapping_rows = []
for scene_frame, action_frame in MAPPING:
    snap = apply_animated(scene_frame, animated=True)
    same, diff = pose_equal(snap, direct_refs[action_frame])
    mapping_rows.append({
        "scene_frame": scene_frame,
        "action_frame": action_frame,
        "observed_strip_time": round(float(strip.strip_time), 5),
        "strip_time_match": abs(float(strip.strip_time) - float(action_frame)) < 1e-3,
        "pose_match": same,
        "diff": diff,
        "pose_digest": pose_digest(snap),
    })

steps = [MAPPING[i + 1][1] - MAPPING[i][1] for i in range(len(MAPPING) - 1)]
linear_expected_107 = 1.0 + (107 - 101) * (25.0 - 1.0) / (149.0 - 101.0)
anim107 = apply_animated(107, animated=True)
anim107_vs_linear, anim107_linear_diff = pose_equal(anim107, direct_refs[4])
anim107_vs_action2, _ = pose_equal(anim107, direct_refs[2])
noanim107 = apply_animated(107, animated=False)
noanim_vs_anim, noanim_diff = pose_equal(noanim107, anim107)
noanim_vs_linear4, noanim_linear4_diff = pose_equal(noanim107, direct_refs[4])
anim_snap = apply_animated(119, animated=True)
fcurve_sig = anim_snap["anim"]["active_fcurves"]
curve_ok = (
    len(fcurve_sig) == 1
    and fcurve_sig[0]["data_path"] == STRIP_PATH
    and fcurve_sig[0]["array_index"] == 0
    and fcurve_sig[0]["slot"] == "OBAstArm"
    and len(fcurve_sig[0]["keys"]) == 5
    and all(abs(k[0] - kf[0]) < 1e-4 and abs(k[1] - kf[1]) < 1e-4
            and k[2] == "LINEAR"
            for k, kf in zip(fcurve_sig[0]["keys"], ((101, 1), (113, 3), (125, 9),
                                                      (137, 21), (149, 25))))
)
nonlinear = {
    "strip_time_deltas_per_6_scene_frames": steps,
    "deltas_non_uniform": len(set(steps)) > 1,
    "linear_expected_action_at_107": round(linear_expected_107, 5),
    "matches_direct_action2": anim107_vs_action2,
    "differs_from_linear_action4": not anim107_vs_linear,
    "differs_from_linear_fields": anim107_linear_diff,
    "no_animated_time_differs": not noanim_vs_anim,
    "no_animated_time_diff_fields": noanim_diff,
    "no_animated_time_matches_linear4": noanim_vs_linear4,
    "no_animated_time_linear4_diff": noanim_linear4_diff,
    "driver_fcurve_ok": curve_ok,
    "driver_fcurve_signature": fcurve_sig,
}

# ---------- 2) 现有 anim_action_eval 链路（真实求值）----------
aae_probe = {"ok": False, "error": "", "trace": ""}
aae_before = apply_animated(119, animated=True)
try:
    plan = aae.build_action_plan(arm, [walk])[0]
    timing = dict(plan.get("timing") or {})
    domain = aae.plan_sampling_domain(plan)
    window_sf, window_af, window_dom = aae.plan_sampling_window(plan, step=12)
    plan_frames = list(aae.iter_plan_frames(plan, step=12))
    iter_action_frames = [f["action_frame"] for f in plan_frames]
    ctx_rows = []
    bound = {}
    active_during = None
    with aae.action_evaluation_context(arm, plan) as ctx:
        bound = dict(ctx.bound or {})
        active_during = ad.action.name if ad.action is not None else None
        for fr in ctx.samples(step=12):
            frame = int(fr["scene_frame"])
            expected_af = MAPPING_DICT[frame]
            same, diff = pose_equal(pose_snapshot(), direct_refs[expected_af])
            ctx_rows.append({
                "scene_frame": frame,
                "action_frame": fr.get("action_frame"),
                "observed_strip_time": round(float(strip.strip_time), 5),
                "expected_action_frame": expected_af,
                "pose_match": same,
                "diff": diff,
            })
    aae_after = snapshot_all()
    aae_restore_same, aae_restore_diff = tolerant_equal(aae_before, aae_after)
    aae_probe = {
        "ok": True,
        "timing": timing,
        "domain": domain,
        "window": {"scene_frames": window_sf, "action_frames": window_af,
                   "domain": window_dom},
        "plan_frames_action_frame": iter_action_frames,
        "bound": bound,
        "active_during": active_during,
        "samples": ctx_rows,
        "restore_equal": aae_restore_same,
        "restore_diff": aae_restore_diff,
    }
except Exception as e:  # noqa: BLE001
    aae_probe = {"ok": False, "error": type(e).__name__ + ": " + str(e),
                 "trace": traceback.format_exc()[-1800:]}

# ---------- 3) 审计隔离矩阵 ----------
apply_animated(119, animated=True)

SCENARIOS = (
    ("animated_f101", 101, False),
    ("animated_f119", 119, False),
    ("animated_f131", 131, False),
    ("animated_f149", 149, False),
    ("exception_f131", 131, True),
    ("after_exception_f131", 131, False),
)


def audit_call(label, frame, inject):
    snap_base = apply_animated(frame, animated=True)
    out = work / ("audit_%s.json" % label)
    orig_hair = ba.audit_hair

    def boom_hair(a, meshes, modes=None):
        pb = a.pose.bones["DEF-foot.R"]
        pb.rotation_euler = (0.8, -0.7, 0.6)
        pb.location = (0.3, -0.2, 0.15)
        raise RuntimeError("injected animated strip time audit failure")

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

    other = 119 if frame != 119 else 131
    eval_at(other)
    eval_at(frame)
    scrubbed = snapshot_all()
    scrub_same, scrub_diff = tolerant_equal(snap_base, scrubbed)

    return {
        "label": label,
        "frame": frame,
        "inject": inject,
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


audit_rows = [audit_call(label, frame, inject) for label, frame, inject in SCENARIOS]
apply_animated(119, animated=True)
final_same, final_diff = tolerant_equal(snapshot_all(), anim_snap)

result = {
    "mapping_rows": mapping_rows,
    "nonlinear": nonlinear,
    "aae_probe": aae_probe,
    "audit_rows": audit_rows,
    "default_anim": anim_snap["anim"],
    "final_matches_default": final_same,
    "final_diff": final_diff,
}
(work / "animated_time_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("ANIMATED_TIME_PROBE OK", work / "animated_time_result.json")