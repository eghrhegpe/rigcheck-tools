# -*- coding: utf-8 -*-
"""真实 Blender NLA 复杂组合求值 + 对照实验 + 审计隔离探针。

实验对象 ComboArm（18 骨、7 网格、5 条 NLA Track、6 个 Action）：
1. 相邻重叠 Strip + Auto Blend（跨轨 1..13 / 8..18）：RNA blend_in/out 与
   5 帧对称交叉淡入权重；只有一个 Strip 开 auto 时退化为直接叠加。
2. 多轨时间栈（101..149）：
   - base：静态 Animated Strip Time（REPLACE）；
   - mid：Animated Strip Time + Cyclic + Animated Influence（REPLACE）；
   - top：Animated Strip Time + Animated Influence（ADD）。
   以真实 Blender 最终姿态为参考，对照：
   - 单轨隔离原始求值 vs 直接 Action 在映射后的 Action 帧；
   - ActionEvaluationContext 采样 vs 单轨原始求值/直接 Action；
   - 全栈原始求值 vs 按 REPLACE/ADD + influence 公式合成的姿态。
   对全部 18 骨计算 4x4 世界矩阵元素误差与位移误差，统计 mean/P95/P99/max，
   并分别统计 boundary / cyclic_wrap / anomaly_out_of_range / regular 帧组。
3. 6 个状态（默认帧 113、边界 149、循环回卷 125、单轨 137、Auto Blend 11、
   异常注入后恢复）运行 bind_audit --arm ComboArm，比较进入/退出完整快照、
   跨帧回刷、报告摘要一致与异常注入恢复。
"""
import contextlib
import hashlib
import io
import json
import math
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_audit as ba  # noqa: E402
from core import anim_action_eval as aae  # noqa: E402
from core.scene_state_hash import compare_states, full_digest  # noqa: E402

ARM_NAME = "ComboArm"
OVERLAP = ("DEF-upper_arm.L", "DEF-forearm.L")
BASE_ONLY = ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
MID_ONLY = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R")
TOP_BONES = OVERLAP + ("DEF-spine.003", "DEF-spine.004",
                       "DEF-spine.005", "DEF-spine.006")
BASE_BONES = OVERLAP + BASE_ONLY
MID_BONES = OVERLAP + MID_ONLY
ACTION_BONES = {"base": BASE_BONES, "mid": MID_BONES, "top": TOP_BONES}
AUTO_BONES = {"low": BASE_BONES, "high": MID_BONES}
LOC_KEYED = ("DEF-thigh.L", "DEF-upper_arm.L", "DEF-hand.R")
CHECK_BONES = tuple(dict.fromkeys(BASE_BONES + MID_BONES))
ACTION_NAMES = {"base": "combo_layer_base", "mid": "combo_layer_mid",
                "top": "combo_layer_top"}
TIME_TRACKS = {"base": "layer_base_track", "mid": "layer_mid_track",
               "top": "layer_top_track"}
STRIP_NAMES = {"base": "layer_base_strip", "mid": "layer_mid_strip",
               "top": "layer_top_strip"}
DRIVER_KEYS = {
    "base": ((101.0, 1.0), (113.0, 7.0), (125.0, 13.0), (137.0, 19.0), (149.0, 25.0)),
    "mid": ((101.0, 3.0), (113.0, 11.0), (125.0, 25.0), (137.0, 37.0), (149.0, 49.0)),
    "top": ((101.0, 1.0), (113.0, 5.5), (125.0, 17.5), (137.0, 21.0), (149.0, 25.0)),
}
INFL_KEYS = {
    "mid": ((101.0, 0.75), (113.0, 0.25), (125.0, 0.90),
            (137.0, 0.50), (149.0, 0.15)),
    "top": ((101.0, 0.20), (113.0, 0.80), (125.0, 0.35),
            (137.0, 0.90), (149.0, 0.60)),
}
SCENE_FRAMES = list(range(101, 150))
AUTO_FRAMES = (1, 4, 7, 8, 9, 10, 11, 12, 13, 14, 17, 18)

arm = bpy.data.objects[ARM_NAME]
bpy.context.view_layer.objects.active = arm
ad = arm.animation_data
DRIVER = bpy.data.actions["combo_driver"]
DRIVER_SLOT = None
AUTO_LOW = ad.nla_tracks["auto_low_track"].strips[0]
AUTO_HIGH = ad.nla_tracks["auto_high_track"].strips[0]


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def eval_at(frame):
    sc = bpy.context.scene
    sc.frame_set(int(frame) - 1)
    flush()
    sc.frame_set(int(frame))
    flush()


def eval_fraction(frame):
    f = float(frame)
    whole = int(math.floor(f + 1e-9))
    sub = f - whole
    sc = bpy.context.scene
    sc.frame_set(whole - 1)
    flush()
    sc.frame_set(whole, subframe=sub)
    flush()


def steady(frame):
    """Animated Strip Time：同帧二次 set_frame 强制依赖图重算，消除一帧滞后。"""
    sc = bpy.context.scene
    sc.frame_set(int(frame))
    flush()
    sc.frame_set(int(frame))
    flush()


def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def slot_for(act):
    if act is None:
        return None
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + arm.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


DRIVER_SLOT = slot_for(DRIVER)


def curve_value(keys, frame):
    x = float(frame)
    if x <= keys[0][0]:
        return float(keys[0][1])
    if x >= keys[-1][0]:
        return float(keys[-1][1])
    for (f0, v0), (f1, v1) in zip(keys[:-1], keys[1:]):
        if f0 <= x <= f1:
            t = (x - f0) / (f1 - f0)
            return float(v0) + t * (float(v1) - float(v0))
    return float(keys[-1][1])


def wrap_cyclic(action_frame, afs, afe):
    """Blender 5.2 实测 Cyclic 包裹：((t - afs) % (afe - afs))，不含 +afs。"""
    length = float(afe) - float(afs)
    return (float(action_frame) - float(afs)) % length


def direct_frame_for(plan_key, strip_time):
    mapped = wrap_cyclic(strip_time, 1.0, 25.0) if plan_key == "mid" else float(strip_time)
    clamped = max(1.0, min(25.0, mapped))
    return mapped, clamped


def capture():
    flush()
    local, world = {}, {}
    for pb in arm.pose.bones:
        local[pb.name] = (tuple(float(v) for v in pb.rotation_euler),
                          tuple(float(v) for v in pb.location))
        world[pb.name] = tuple(float(v) for row in (arm.matrix_world @ pb.matrix)
                               for v in row)
    return {"local": local, "world": world}


def pose_now(bones):
    flush()
    return {b: {"euler": [float(v) for v in arm.pose.bones[b].rotation_euler],
                "location": [float(v) for v in arm.pose.bones[b].location]}
            for b in bones}


def _fcurve_sig(fcurves):
    out = []
    for c in fcurves or []:
        keys = [[round(float(k.co[0]), 5), round(float(k.co[1]), 5), str(k.interpolation)]
                for k in c.keyframe_points]
        out.append({"data_path": c.data_path, "array_index": int(c.array_index),
                    "keys": keys})
    return sorted(out, key=lambda x: (x["data_path"], x["array_index"]))


def action_fcurves_sig(act):
    out = []
    if act is None:
        return out
    for layer in getattr(act, "layers", []) or []:
        for lst in getattr(layer, "strips", []) or []:
            for cb in getattr(lst, "channelbags", []) or []:
                out.extend(_fcurve_sig(cb.fcurves))
    return sorted(out, key=lambda x: (x["data_path"], x["array_index"]))


def anim_snapshot():
    adx = getattr(arm, "animation_data", None)
    if adx is None:
        return None
    tracks = []
    for t in getattr(adx, "nla_tracks", []) or []:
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
                "use_animated_time_cyclic": bool(
                    getattr(s, "use_animated_time_cyclic", False)),
                "strip_time": round(float(getattr(s, "strip_time", 0.0)), 5),
                "fcurves": _fcurve_sig(getattr(s, "fcurves", []) or []),
            })
        tracks.append({"name": t.name, "mute": bool(t.mute), "strips": strips})
    return {
        "action": adx.action.name if adx.action is not None else None,
        "action_slot": getattr(getattr(adx, "action_slot", None), "identifier", None),
        "use_nla": bool(adx.use_nla),
        "tracks": tracks,
        "action_fcurves": action_fcurves_sig(adx.action),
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


def local_subset(cap, bones=CHECK_BONES):
    return {b: {"euler": list(cap["local"][b][0]),
                "location": list(cap["local"][b][1])} for b in bones}


def max_local_delta(a, b, bones):
    worst = 0.0
    for bone in bones:
        for va, vb in zip(a["local"][bone][0] + a["local"][bone][1],
                          b["local"][bone][0] + b["local"][bone][1]):
            worst = max(worst, abs(va - vb))
    return worst


def configure_time(tracks=TIME_TRACKS.values(), frame=113, action=DRIVER):
    if action is not None:
        ad.action = action
        ad.action_slot = slot_for(action)
    else:
        ad.action = None
    ad.use_nla = True
    enabled = set(tracks)
    for t in ad.nla_tracks:
        t.mute = t.name not in enabled
        for s in t.strips:
            s.mute = False
    reset_pose()
    eval_at(frame)


def configure_auto(frame, auto_low=True, auto_high=True, unmute_tracks=True):
    ad.action = None
    ad.use_nla = True
    ad.nla_tracks["auto_low_track"].mute = not bool(unmute_tracks)
    ad.nla_tracks["auto_high_track"].mute = not bool(unmute_tracks)
    for t in ad.nla_tracks:
        if t.name not in ("auto_low_track", "auto_high_track"):
            t.mute = True
    for s in (AUTO_LOW, AUTO_HIGH):
        s.mute = False
        s.use_auto_blend = False
        s.blend_in = 0.0
        s.blend_out = 0.0
    eval_at(5)
    AUTO_LOW.use_auto_blend = bool(auto_low)
    AUTO_HIGH.use_auto_blend = bool(auto_high)
    reset_pose()
    eval_at(frame)
    return {
        "frame": frame,
        "auto_low": bool(auto_low), "auto_high": bool(auto_high),
        "low_blend_in": round(float(AUTO_LOW.blend_in), 4),
        "low_blend_out": round(float(AUTO_LOW.blend_out), 4),
        "high_blend_in": round(float(AUTO_HIGH.blend_in), 4),
        "high_blend_out": round(float(AUTO_HIGH.blend_out), 4),
    }


# ---------- 0) 夹具与默认状态 ----------
configure_time(tracks=TIME_TRACKS.values(), frame=113)
for s in (AUTO_LOW, AUTO_HIGH):
    s.use_auto_blend = True
    s.blend_in = 0.0
    s.blend_out = 0.0
reset_pose()
steady(113)
default_anim = anim_snapshot()
default_snap = snapshot_all()
fixture_info = {
    "armatures": sorted(o.name for o in bpy.data.objects if o.type == "ARMATURE"),
    "meshes": len([o for o in bpy.context.scene.objects if o.type == "MESH"]),
    "bones": len(arm.data.bones),
    "modes": sorted(set(pb.rotation_mode for pb in arm.pose.bones)),
    "actions": sorted(a.name for a in bpy.data.actions),
    "tracks": [t.name for t in ad.nla_tracks],
    "driver_fcurves": [fc["data_path"] for fc in default_anim["action_fcurves"]],
    "driver_fcurve_count": len(default_anim["action_fcurves"]),
    "default_frame": default_snap["frame"],
}

# ---------- 1) 相邻重叠 Strip + Auto Blend ----------
direct_auto = {}
for name, frames in (("combo_auto_low", range(1, 14)),
                     ("combo_auto_high", range(1, 12))):
    act = bpy.data.actions[name]
    ad.action = act
    ad.action_slot = slot_for(act)
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    for f in frames:
        reset_pose()
        eval_at(f)
        direct_auto[(name, f)] = capture()

AUTO_LOC = {"low": LOC_KEYED, "high": LOC_KEYED}


def auto_touched(side, field, bone):
    bones = AUTO_BONES[side]
    if field == "euler":
        return bone in bones
    return bone in bones and bone in AUTO_LOC[side]


def expected_auto_pose(f, low_cap, high_cap, w_low, w_high):
    out = {}
    for bone in CHECK_BONES:
        out[bone] = {}
        for field_idx, field in enumerate(("euler", "location")):
            lo = low_cap["local"][bone][field_idx] if low_cap is not None else (0.0, 0.0, 0.0)
            hi = high_cap["local"][bone][field_idx] if high_cap is not None else (0.0, 0.0, 0.0)
            row = []
            for i in range(3):
                val = 0.0
                if auto_touched("low", field, bone):
                    val += w_low * lo[i]
                if auto_touched("high", field, bone):
                    val += w_high * hi[i]
                row.append(val)
            out[bone][field] = row
    return out


auto_rows = []
for f in AUTO_FRAMES:
    low_cap = direct_auto[("combo_auto_low", f)] if f <= 13 else None
    high_cap = direct_auto[("combo_auto_high", f - 7)] if 8 <= f <= 18 else None
    w_low = 1.0 if f <= 8 else (max(0.0, (13.0 - f) / 5.0) if f < 13 else 0.0)
    w_high = 0.0 if f <= 8 else (min(1.0, (f - 8.0) / 5.0) if f < 13 else
                                 (1.0 if f <= 18 else 0.0))
    cfg = configure_auto(f, auto_low=True, auto_high=True)
    snap = snapshot_all()
    expect = expected_auto_pose(f, low_cap, high_cap, w_low, w_high)
    same, diff = tolerant_equal(local_subset({"local": {b: (snap["euler"][b], snap["location"][b])
                                                         for b in CHECK_BONES}}),
                                expect)
    obs_low = snap["euler"]["DEF-thigh.L"][0]
    obs_high = snap["euler"]["DEF-upper_arm.R"][0]
    exp_low = (low_cap["local"]["DEF-thigh.L"][0][0] if low_cap is not None else 0.0) * w_low
    exp_high = (high_cap["local"]["DEF-upper_arm.R"][0][0] if high_cap is not None else 0.0) * w_high
    auto_rows.append({
        "frame": f, "cfg": cfg, "match": same, "diff": diff,
        "w_low": round(w_low, 4), "w_high": round(w_high, 4),
        "obs_low": round(obs_low, 5), "exp_low": round(exp_low, 5),
        "obs_high": round(obs_high, 5), "exp_high": round(exp_high, 5),
        "pose_digest": pose_digest(snap),
    })

auto_flag_rows = {}
for tag, flag_low, flag_high in (("both_on", True, True),
                                 ("only_low_flag", True, False),
                                 ("only_high_flag", False, True),
                                 ("both_off", False, False)):
    cfg = configure_auto(10, auto_low=flag_low, auto_high=flag_high)
    snap = snapshot_all()
    auto_flag_rows[tag] = {
        "cfg": cfg, "pose_digest": pose_digest(snap),
        "low_thigh_x": round(snap["euler"]["DEF-thigh.L"][0], 5),
        "high_arm_x": round(snap["euler"]["DEF-upper_arm.R"][0], 5),
    }
auto_flag_rows["both_on_differs_no_ramp"] = (
    auto_flag_rows["both_on"]["pose_digest"] != auto_flag_rows["both_off"]["pose_digest"])
auto_flag_rows["no_ramp_same_digest"] = len({
    auto_flag_rows[k]["pose_digest"] for k in
    ("only_low_flag", "only_high_flag", "both_off")}) == 1

# ---------- 2) 时间栈原始求值 / 直接 Action 对照 ----------
raw_iso = {}
raw_props = {}
for key, track in TIME_TRACKS.items():
    configure_time(tracks=(track,), frame=101)
    raw_iso[key] = {}
    raw_props[key] = {}
    for f in SCENE_FRAMES:
        reset_pose()
        steady(f)
        raw_iso[key][f] = capture()
        strip = ad.nla_tracks[track].strips[STRIP_NAMES[key]]
        raw_props[key][f] = {"strip_time": float(strip.strip_time),
                             "influence": float(strip.influence)}

configure_time(tracks=TIME_TRACKS.values(), frame=101)
raw_full = {}
for f in SCENE_FRAMES:
    reset_pose()
    steady(f)
    raw_full[f] = capture()

# ---------- 3) ActionEvaluationContext 采样 ----------
plans = {}
ctx_samples = {}
ctx_bounds = {}
ctx_restored = []
for key in ("base", "mid", "top"):
    act = bpy.data.actions[ACTION_NAMES[key]]
    plan = aae.build_action_plan(arm, [act])[0]
    timing = plan.get("timing") or {}
    plans[key] = {
        "in_nla": bool(plan.get("in_nla")),
        "track": plan.get("track"), "strip": plan.get("strip"),
        "ambiguous": bool(plan.get("ambiguous")),
        "timing_differs": bool(plan.get("timing_differs")),
        "domain": aae.plan_sampling_domain(plan),
        "timing": {k: timing.get(k) for k in (
            "use_animated_time", "use_animated_time_cyclic", "use_animated_influence",
            "blend_type", "influence", "frame_start", "frame_end",
            "action_frame_start", "action_frame_end")},
        "window": list(aae.plan_sampling_window(plan, step=1)[0])[:3]
                  + list(aae.plan_sampling_window(plan, step=1)[0])[-2:],
    }
    configure_time(tracks=TIME_TRACKS.values(), frame=113)
    before = snapshot_all()
    ctx_samples[key] = {}
    with aae.action_evaluation_context(arm, plan) as ctx:
        ctx_bounds[key] = dict(ctx.bound or {})
        for fr in ctx.samples(step=1):
            f = fr["scene_frame"]
            flush()
            cap = capture()
            strip = ad.nla_tracks[TIME_TRACKS[key]].strips[STRIP_NAMES[key]]
            ctx_samples[key][f] = {
                "capture": cap,
                "strip_time": float(strip.strip_time),
                "influence": float(strip.influence),
                "action_frame": fr["action_frame"],
                "domain": fr["domain"],
            }
    after = snapshot_all()
    ok, diff = tolerant_equal(before, after)
    state_cmp = compare_states(before, after, pose_tol=1e-4)
    ctx_restored.append({
        "plan": key, "equal": ok, "diff": diff,
        "state_digest_before": full_digest(before, short=16),
        "state_digest_after": full_digest(after, short=16),
        "state": state_cmp,
    })

# ---------- 4) 直接 Action 参考 ----------
direct_cache = {}


def direct_ref(action_name, frame):
    clamped = max(1.0, min(25.0, float(frame)))
    ck = (action_name, round(clamped, 5))
    if ck in direct_cache:
        return direct_cache[ck]
    act = bpy.data.actions[action_name]
    ad.action = act
    ad.action_slot = slot_for(act)
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    reset_pose()
    if abs(clamped - round(clamped)) < 1e-8:
        eval_at(int(round(clamped)))
    else:
        eval_fraction(clamped)
    cap = capture()
    direct_cache[ck] = cap
    return cap


weighted_cache = {}


def apply_local_pose(local):
    ad.action = None
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    reset_pose()
    for pb in arm.pose.bones:
        e, l = local[pb.name]
        pb.rotation_euler = e
        pb.location = l
    flush()
    return capture()


def weighted_direct_ref(key, action_frame, weight):
    """直接 Action 参考按 Strip influence 加权后的独立单轨姿态/世界矩阵。"""
    ck = (key, round(float(action_frame), 5), round(float(weight), 5))
    if ck in weighted_cache:
        return weighted_cache[ck]
    raw = direct_ref(ACTION_NAMES[key], action_frame)
    w = float(weight)
    local = {}
    for bone in arm.pose.bones.keys():
        e = list(raw["local"][bone][0]) if touched_for(key, "euler", bone) else [0.0, 0.0, 0.0]
        l = list(raw["local"][bone][1]) if touched_for(key, "location", bone) else [0.0, 0.0, 0.0]
        local[bone] = (tuple(w * v for v in e), tuple(w * v for v in l))
    cap = apply_local_pose(local)
    cap["local"] = local
    weighted_cache[ck] = cap
    return cap


def touched_for(key, field, bone):
    if field == "euler":
        return bone in ACTION_BONES[key]
    return bone in ACTION_BONES[key] and bone in LOC_KEYED


def matrix_stats(pairs):
    abs_e, trans = [], []
    for wa, wb in pairs:
        for bone in wa:
            va, vb = wa[bone], wb[bone]
            for x, y in zip(va, vb):
                abs_e.append(abs(x - y))
            dx, dy, dz = va[3] - vb[3], va[7] - vb[7], va[11] - vb[11]
            trans.append(math.sqrt(dx * dx + dy * dy + dz * dz) * 1000.0)

    def pct(vals, q):
        s = sorted(vals)
        return s[max(0, min(len(s) - 1, int(math.ceil(q * len(s))) - 1))]

    def summary(vals):
        return {"mean": round(sum(vals) / len(vals), 8),
                "p95": round(pct(vals, 0.95), 8),
                "p99": round(pct(vals, 0.99), 8),
                "max": round(max(vals), 8)}
    return {"matrix_abs": summary(abs_e), "translation_mm": summary(trans),
            "n_numeric": len(abs_e)}


out_of_range = sorted(
    f for f in SCENE_FRAMES
    if not (1.0 <= direct_frame_for("mid", curve_value(DRIVER_KEYS["mid"], f))[0] <= 25.0))
FRAME_GROUPS = {
    "boundary": {101, 149},
    "cyclic_wrap": {124, 125, 126, 148, 149},
    "anomaly_out_of_range": set(out_of_range),
    "regular": set(SCENE_FRAMES) - ({101, 149} | {124, 125, 126, 148, 149}),
}

raw_dir_pairs, ctx_raw_pairs, ctx_dir_pairs = [], [], []
raw_dir_by_group = {g: [] for g in FRAME_GROUPS}
sampling_rows = []
mapping_rows = []
for key in ("base", "mid", "top"):
    for f in SCENE_FRAMES:
        st = raw_props[key][f]["strip_time"]
        expected_st = curve_value(DRIVER_KEYS[key], f)
        mapped, clamped = direct_frame_for(key, st)
        infl_expected = (curve_value(INFL_KEYS[key], f) if key in INFL_KEYS else 1.0)
        dref = weighted_direct_ref(key, clamped, infl_expected)
        rcap = raw_iso[key][f]
        ccap = ctx_samples[key][f]["capture"]
        raw_dir_pairs.append((rcap["world"], dref["world"]))
        ctx_raw_pairs.append((ccap["world"], rcap["world"]))
        ctx_dir_pairs.append((ccap["world"], dref["world"]))
        for g, frames in FRAME_GROUPS.items():
            if f in frames:
                raw_dir_by_group[g].append((rcap["world"], dref["world"]))
        row = {
            "plan": key, "scene_frame": f,
            "strip_time": round(st, 4),
            "strip_time_matches_driver": abs(st - expected_st) < 1e-4,
            "influence": round(raw_props[key][f]["influence"], 4),
            "influence_expected": round(infl_expected, 4),
            "mapped_action_frame": round(mapped, 4),
            "direct_action_frame": round(clamped, 4),
            "raw_vs_direct_local_max": round(max_local_delta(rcap, dref, CHECK_BONES), 6),
            "raw_vs_direct_world": round(max(
                abs(a - b) for bone in rcap["world"]
                for a, b in zip(rcap["world"][bone], dref["world"][bone])), 8),
            "ctx_vs_raw_local_max": round(max_local_delta(ccap, rcap, CHECK_BONES), 6),
            "ctx_strip_time": round(ctx_samples[key][f]["strip_time"], 4),
            "ctx_influence": round(ctx_samples[key][f]["influence"], 4),
            "ctx_action_frame_is_none": ctx_samples[key][f]["action_frame"] is None,
            "ctx_domain": ctx_samples[key][f]["domain"],
        }
        sampling_rows.append(row)
        mapping_rows.append({
            "plan": key, "frame": f,
            "strip_time": row["strip_time"],
            "mapped": row["mapped_action_frame"],
            "clamped": row["direct_action_frame"],
            "matches": row["raw_vs_direct_local_max"] < 1e-4,
            "ctx_matches": row["ctx_vs_raw_local_max"] < 1e-4,
        })

# 忽略 Cyclic 的对照：直接 Action 取 strip_time 钳制值 vs Cyclic 包裹值。
mid_naive_pairs = []
mid_naive_cyc_pairs = []
mid_naive_rows = []
for f in SCENE_FRAMES:
    st = raw_props["mid"][f]["strip_time"]
    mapped, clamped = direct_frame_for("mid", st)
    naive = max(1.0, min(25.0, st))
    w_mid = curve_value(INFL_KEYS["mid"], f)
    ref = weighted_direct_ref("mid", clamped, w_mid)
    naive_ref = weighted_direct_ref("mid", naive, w_mid)
    mid_naive_pairs.append((raw_iso["mid"][f]["world"], naive_ref["world"]))
    if f in FRAME_GROUPS["cyclic_wrap"] | FRAME_GROUPS["anomaly_out_of_range"]:
        mid_naive_cyc_pairs.append((raw_iso["mid"][f]["world"], naive_ref["world"]))
    mid_naive_rows.append({
        "frame": f, "strip_time": round(st, 3), "mapped": round(mapped, 3),
        "naive_clamped": round(naive, 3),
        "matrix_max": round(max(
            abs(a - b) for bone in raw_iso["mid"][f]["world"]
            for a, b in zip(raw_iso["mid"][f]["world"][bone], naive_ref["world"][bone])), 8),
    })

# ---------- 5) 全栈公式合成 vs 原始全栈 ----------
def touched(key, field, bone):
    if field == "euler":
        return bone in ACTION_BONES[key]
    return bone in ACTION_BONES[key] and bone in LOC_KEYED


def composite_expected(f):
    """单轨隔离姿态已含 Strip 自身 influence；全栈按 REPLACE/ADD 顺序合成。

    mid REPLACE：prev = (1-w_mid)*prev + mid_isolated（mid_isolated 已含 w_mid）；
    top ADD：prev += top_isolated（已含 w_top）。
    """
    out = {}
    w_mid = curve_value(INFL_KEYS["mid"], f)
    for bone in arm.pose.bones.keys():
        out[bone] = {}
        for field_idx, field in enumerate(("euler", "location")):
            vec = [0.0, 0.0, 0.0]
            if touched("base", field, bone):
                vec = list(raw_iso["base"][f]["local"][bone][field_idx])
            if touched("mid", field, bone):
                midv = raw_iso["mid"][f]["local"][bone][field_idx]
                vec = [(1.0 - w_mid) * p + m for p, m in zip(vec, midv)]
            if touched("top", field, bone):
                topv = raw_iso["top"][f]["local"][bone][field_idx]
                vec = [p + t for p, t in zip(vec, topv)]
            out[bone][field] = vec
    return out


comp_rows = []
full_comp_pairs = []
for f in SCENE_FRAMES:
    ad.action = None
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    reset_pose()
    exp = composite_expected(f)
    for pb in arm.pose.bones:
        pb.rotation_euler = exp[pb.name]["euler"]
        pb.location = exp[pb.name]["location"]
    flush()
    cap = capture()
    raw_local = {"local": {b: (raw_full[f]["local"][b][0], raw_full[f]["local"][b][1])
                           for b in CHECK_BONES}}
    expect_local = {"local": {b: (exp[b]["euler"], exp[b]["location"]) for b in CHECK_BONES}}
    raw_ok, raw_diff = tolerant_equal(raw_local, expect_local)
    apply_local = {"local": {b: (cap["local"][b][0], cap["local"][b][1]) for b in CHECK_BONES}}
    apply_ok, apply_diff = tolerant_equal(apply_local, expect_local)
    full_comp_pairs.append((raw_full[f]["world"], cap["world"]))
    comp_rows.append({
        "frame": f, "raw_local_equal": raw_ok, "raw_local_diff": raw_diff,
        "apply_local_equal": apply_ok, "apply_local_diff": apply_diff,
        "world_max": round(max(
            abs(a - b) for bone in raw_full[f]["world"]
            for a, b in zip(raw_full[f]["world"][bone], cap["world"][bone])), 8),
    })

# ---------- 6) 审计隔离 ----------
def audit_config(label):
    if label.startswith("auto_blend"):
        configure_auto(11, auto_low=True, auto_high=True)
        return 11
    # 默认：auto 轨道静音且 blend 参数归零，时间栈按场景切换。
    for t in ad.nla_tracks:
        if t.name in ("auto_low_track", "auto_high_track"):
            t.mute = True
    for s in (AUTO_LOW, AUTO_HIGH):
        s.blend_in = 0.0
        s.blend_out = 0.0
        s.use_auto_blend = True
    if label.startswith("base_only"):
        configure_time(tracks=("layer_base_track",), frame=137)
        return 137
    frame = {"default_time_f113": 113, "boundary_f149": 149,
             "cyclic_wrap_f125": 125, "exception_f113": 113,
             "after_exception_f113": 113}[label]
    configure_time(tracks=TIME_TRACKS.values(), frame=frame)
    return frame


SCENARIOS = (
    ("default_time_f113", False),
    ("boundary_f149", False),
    ("cyclic_wrap_f125", False),
    ("base_only_f137", False),
    ("auto_blend_f11", False),
    ("exception_f113", True),
    ("after_exception_f113", False),
)


def audit_call(label, inject):
    frame = audit_config(label)
    snap_base = snapshot_all()
    out = work / ("audit_%s.json" % label)
    orig_hair = ba.audit_hair

    def boom_hair(a, meshes, modes=None):
        pb = a.pose.bones["DEF-upper_arm.L"]
        pb.rotation_euler = (0.9, -0.8, 0.7)
        pb.location = (0.4, -0.3, 0.2)
        raise RuntimeError("injected nla combo audit failure")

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
    state_after = compare_states(snap_base, after, pose_tol=1e-4)
    other = 137 if frame != 137 else 113
    eval_at(other)
    eval_at(frame)
    scrubbed = snapshot_all()
    scrub_same, scrub_diff = tolerant_equal(snap_base, scrubbed)
    state_scrub = compare_states(snap_base, scrubbed, pose_tol=1e-4)
    return {
        "label": label, "frame": frame, "inject": inject,
        "rc": rc, "raised": raised, "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "digest": digest_report(doc) if doc is not None else None,
        "xtalk_rows": len((doc or {}).get("xtalk") or []),
        "pose_digest": pose_digest(snap_base),
        "state_digest_before": full_digest(snap_base, short=16),
        "state_digest_after": full_digest(after, short=16),
        "state_digest_scrubbed": full_digest(scrubbed, short=16),
        "state_after": state_after,
        "state_scrubbed": state_scrub,
        "unchanged": same, "diff": diff,
        "scrub_equal": scrub_same, "scrub_diff": scrub_diff,
        "stdout_tail": buf.getvalue()[-1000:],
    }


audit_rows = [audit_call(label, inject) for label, inject in SCENARIOS]

# ---------- 7) 恢复默认并核对最终状态 ----------
ad.action = DRIVER
ad.action_slot = DRIVER_SLOT
ad.use_nla = True
for t in ad.nla_tracks:
    t.mute = t.name in ("auto_low_track", "auto_high_track")
    for s in t.strips:
        s.mute = False
for s in (AUTO_LOW, AUTO_HIGH):
    s.use_auto_blend = True
    s.blend_in = 0.0
    s.blend_out = 0.0
reset_pose()
steady(113)
final_snap = snapshot_all()
final_same, final_diff = tolerant_equal(default_snap, final_snap)
final_state = compare_states(default_snap, final_snap, pose_tol=1e-4)

# ---------- 7) Auto Blend + Animated Influence + Animated Strip Time 组合 ----------
# Blender 5.2 实测：use_animated_influence=True 时该 Strip 的有效权重取 influence 曲线，
# 覆盖 Auto Blend 自动斜坡；同轨另一条 Strip 仍按自己的开关使用 Auto Blend 斜坡。
AUTO_ANIM_FRAMES = list(range(8, 14))
AUTO_ANIM_INFL_LOW = ((1.0, 0.2), (8.0, 0.2), (13.0, 0.8), (20.0, 0.8))
AUTO_ANIM_INFL_HIGH = ((1.0, 0.9), (8.0, 0.9), (13.0, 0.1), (20.0, 0.1))
AUTO_ANIM_LOW_CONST = ((1.0, 0.8), (20.0, 0.8))
AUTO_ANIM_TIME_LOW = ((8.0, 11.0), (13.0, 16.0))
AUTO_ANIM_TIME_HIGH = ((8.0, 2.0), (13.0, 7.0))


def auto_ramp_weights(f):
    w_low = 1.0 if f <= 8 else (max(0.0, (13.0 - f) / 5.0) if f < 13 else 0.0)
    w_high = 0.0 if f <= 8 else (min(1.0, (f - 8.0) / 5.0) if f < 13 else
                                 (1.0 if f <= 18 else 0.0))
    return w_low, w_high


def write_auto_influence(strip, keys):
    strip.use_animated_influence = True
    fc = strip.fcurves.find("influence")
    if fc is None:
        raise RuntimeError("strip.fcurves['influence'] missing after enabling animated influence")
    fc.keyframe_points.clear()
    for frame, value in keys:
        kp = fc.keyframe_points.insert(float(frame), float(value))
        kp.interpolation = "LINEAR"
    fc.update()


def configure_auto_anim(frame, low_time=False, high_time=False):
    ad.action = DRIVER
    ad.action_slot = DRIVER_SLOT
    ad.use_nla = True
    for t in ad.nla_tracks:
        t.mute = t.name not in ("auto_low_track", "auto_high_track")
        for st in t.strips:
            st.mute = False
    # use_auto_blend False→True 需重新触发，否则 blend_in/out 被清零后不再计算斜坡。
    for st in (AUTO_LOW, AUTO_HIGH):
        st.use_auto_blend = False
        st.blend_in = 0.0
        st.blend_out = 0.0
        st.use_animated_time = bool(low_time if st is AUTO_LOW else high_time)
    reset_pose()
    eval_at(5)
    AUTO_LOW.use_auto_blend = True
    AUTO_HIGH.use_auto_blend = True
    reset_pose()
    steady(frame)


_auto_direct_cache = {}


def auto_direct_capture(action_name, action_frame):
    key = (action_name, round(float(action_frame), 5))
    if key in _auto_direct_cache:
        return _auto_direct_cache[key]
    act = bpy.data.actions[action_name]
    ad.action = act
    ad.action_slot = slot_for(act)
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    reset_pose()
    f = float(action_frame)
    if abs(f - round(f)) < 1e-8 and f >= 1.0:
        eval_at(int(round(f)))
    else:
        eval_fraction(f)
    cap = capture()
    _auto_direct_cache[key] = cap
    return cap


def _auto_exp_row(f, low_act_frame, high_act_frame, w_low, w_high,
                  low_time=False, high_time=False):
    configure_auto_anim(f, low_time=low_time, high_time=high_time)
    snap = snapshot_all()
    raw_cap = capture()
    low_cap = auto_direct_capture("combo_auto_low", low_act_frame)
    high_cap = auto_direct_capture("combo_auto_high", high_act_frame)
    expected = expected_auto_pose(f, low_cap, high_cap, w_low, w_high)
    observed = local_subset({"local": {b: (tuple(snap["euler"][b]), tuple(snap["location"][b]))
                                       for b in CHECK_BONES}})
    same, diff = tolerant_equal(observed, expected)
    low_raw = low_cap["local"]["DEF-thigh.L"][0][0]
    high_raw = high_cap["local"]["DEF-upper_arm.R"][0][0]
    low_obs = raw_cap["local"]["DEF-thigh.L"][0][0]
    high_obs = raw_cap["local"]["DEF-upper_arm.R"][0][0]
    eff_low = (low_obs / low_raw) if abs(low_raw) > 1e-9 else None
    eff_high = (high_obs / high_raw) if abs(high_raw) > 1e-9 else None
    return {
        "frame": f, "low_action_frame": low_act_frame, "high_action_frame": high_act_frame,
        "w_low": round(float(w_low), 5), "w_high": round(float(w_high), 5),
        "eff_low": None if eff_low is None else round(float(eff_low), 5),
        "eff_high": None if eff_high is None else round(float(eff_high), 5),
        "strip_infl_low": round(float(AUTO_LOW.influence), 5),
        "strip_infl_high": round(float(AUTO_HIGH.influence), 5),
        "match": same, "diff": diff,
        "pose_digest": pose_digest(snap),
    }


# 7a) 两侧 Animated Influence：曲线覆盖 Auto Blend 斜坡
write_auto_influence(AUTO_LOW, AUTO_ANIM_INFL_LOW)
write_auto_influence(AUTO_HIGH, AUTO_ANIM_INFL_HIGH)
AUTO_LOW.use_animated_time_cyclic = False
AUTO_HIGH.use_animated_time_cyclic = False
rows_auto_anim_infl = []
for f in AUTO_ANIM_FRAMES:
    w_low = curve_value(AUTO_ANIM_INFL_LOW, f)
    w_high = curve_value(AUTO_ANIM_INFL_HIGH, f)
    ramp_low, ramp_high = auto_ramp_weights(f)
    row = _auto_exp_row(f, f, f - 7, w_low, w_high)
    row.update({
        "curve_low": round(w_low, 5), "curve_high": round(w_high, 5),
        "auto_ramp_low": round(ramp_low, 5), "auto_ramp_high": round(ramp_high, 5),
        "curve_overrides_auto": bool(
            row["match"]
            and not ((row["eff_low"] is None or abs(row["eff_low"] - ramp_low) <= 1e-4)
                     and (row["eff_high"] is None
                          or abs(row["eff_high"] - ramp_high) <= 1e-4))),
    })
    rows_auto_anim_infl.append(row)

# 7b) 单侧 Animated Influence：低轨曲线覆盖，高轨关闭开关仍走 Auto Blend 斜坡
write_auto_influence(AUTO_LOW, AUTO_ANIM_LOW_CONST)
AUTO_HIGH.use_animated_influence = False
AUTO_LOW.use_animated_time = False
AUTO_HIGH.use_animated_time = False
rows_auto_anim_one_side = []
for f in AUTO_ANIM_FRAMES:
    ramp_low, ramp_high = auto_ramp_weights(f)
    row = _auto_exp_row(f, f, f - 7, curve_value(AUTO_ANIM_LOW_CONST, f), ramp_high)
    row.update({
        "curve_low": round(curve_value(AUTO_ANIM_LOW_CONST, f), 5),
        "auto_ramp_high": round(ramp_high, 5),
        "high_curve_readback": round(curve_value(AUTO_ANIM_INFL_HIGH, f), 5),
    })
    rows_auto_anim_one_side.append(row)

# 7c) 两侧 Animated Influence + 低轨 Cyclic / 高轨非 Cyclic Animated Strip Time
write_auto_influence(AUTO_LOW, AUTO_ANIM_INFL_LOW)
write_auto_influence(AUTO_HIGH, AUTO_ANIM_INFL_HIGH)
AUTO_LOW.use_animated_time = True
AUTO_LOW.use_animated_time_cyclic = True
AUTO_HIGH.use_animated_time = True
AUTO_HIGH.use_animated_time_cyclic = False
for strip, trk, stp, keys in (
        (AUTO_LOW, "auto_low_track", "auto_low_strip", AUTO_ANIM_TIME_LOW),
        (AUTO_HIGH, "auto_high_track", "auto_high_strip", AUTO_ANIM_TIME_HIGH)):
    path = 'animation_data.nla_tracks["%s"].strips["%s"].strip_time' % (trk, stp)
    ad.action = DRIVER
    ad.action_slot = DRIVER_SLOT
    ad.use_nla = True
    for frame, value in keys:
        strip.strip_time = float(value)
        if not arm.keyframe_insert(data_path=path, frame=float(frame)):
            raise RuntimeError("strip_time keyframe insert failed: %s" % path)
for layer in DRIVER.layers:
    for st in layer.strips:
        for cb in st.channelbags:
            for fc in cb.fcurves:
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
rows_auto_anim_time = []
for f in AUTO_ANIM_FRAMES:
    t_low = curve_value(AUTO_ANIM_TIME_LOW, f)
    t_high = curve_value(AUTO_ANIM_TIME_HIGH, f)
    mapped_low = wrap_cyclic(t_low, 1.0, 13.0)
    mapped_high = float(t_high)
    w_low = curve_value(AUTO_ANIM_INFL_LOW, f)
    w_high = curve_value(AUTO_ANIM_INFL_HIGH, f)
    row = _auto_exp_row(f, mapped_low, mapped_high, w_low, w_high,
                        low_time=True, high_time=True)
    row.update({
        "strip_time_low": round(t_low, 5), "strip_time_high": round(t_high, 5),
        "mapped_low": round(mapped_low, 5), "mapped_high": round(mapped_high, 5),
        "curve_low": round(w_low, 5), "curve_high": round(w_high, 5),
        "time_cycles": t_low >= 13.0,
    })
    rows_auto_anim_time.append(row)

result = {
    "fixture": fixture_info,
    "default_anim": default_anim,
    "default_state_digest": full_digest(default_snap, short=16),
    "auto": {
        "rows": auto_rows,
        "flag_rows": auto_flag_rows,
    },
    "plans": plans,
    "ctx_bounds": {k: {kk: vv for kk, vv in (b or {}).items() if kk in (
        "in_nla", "track", "strip", "slot", "slot_matches_arm", "skip",
        "ambiguous", "timing_differs", "animated_time_driver_kept")}
        for k, b in ctx_bounds.items()},
    "ctx_restored": ctx_restored,
    "sampling_rows": sampling_rows,
    "frame_groups": {k: sorted(v) for k, v in FRAME_GROUPS.items()},
    "stats": {
        "raw_vs_direct": matrix_stats(raw_dir_pairs),
        "raw_vs_direct_by_group": {g: matrix_stats(p) for g, p in raw_dir_by_group.items()},
        "context_vs_raw": matrix_stats(ctx_raw_pairs),
        "context_vs_direct": matrix_stats(ctx_dir_pairs),
        "mid_naive_ignore_cyclic": matrix_stats(mid_naive_pairs),
        "mid_naive_ignore_cyclic_focus": matrix_stats(mid_naive_cyc_pairs),
        "fullstack_vs_composite": matrix_stats(full_comp_pairs),
    },
    "mapping_rows": mapping_rows,
    "mid_naive_rows": mid_naive_rows,
    "composite_rows": comp_rows,
    "audit_rows": audit_rows,
    "auto_anim": {
        "curves": {
            "influence_low": [list(k) for k in AUTO_ANIM_INFL_LOW],
            "influence_high": [list(k) for k in AUTO_ANIM_INFL_HIGH],
            "low_const": [list(k) for k in AUTO_ANIM_LOW_CONST],
            "time_low": [list(k) for k in AUTO_ANIM_TIME_LOW],
            "time_high": [list(k) for k in AUTO_ANIM_TIME_HIGH],
        },
        "rows_influence": rows_auto_anim_infl,
        "rows_one_side": rows_auto_anim_one_side,
        "rows_time": rows_auto_anim_time,
    },
    "final": {"equal": final_same, "diff": final_diff,
              "state_digest": full_digest(final_snap, short=16),
              "state": final_state},
}
(work / "nla_combo_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("NLA_COMBO_PROBE OK", work / "nla_combo_result.json")