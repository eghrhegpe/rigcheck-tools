# -*- coding: utf-8 -*-
"""真实 Rigify RIG + Metarig 混合资产上的 NLA 组合验收探针。

同一 .blend 中保留真实 Rigify 706 骨 RIG 与 159 骨 Metarig，RIG 上挂：
  - `rig_wave_track`（原 rigify_wave 动作，底层 REPLACE）；
  - `rig_nla_swing_track`（REPLACE + Cyclic Animated Strip Time + Animated Influence）；
  - `rig_nla_add_track`（ADD + Animated Strip Time + Animated Influence）；
  - `rig_auto_low_track` / `rig_auto_high_track`（默认静音，帧 108..113 重叠窗）：
    低轨 REPLACE + cyclic Animated Strip Time，高轨 ADD + 非 cyclic Animated Strip Time，
    用于在真实 Rigify 上验收 Auto Blend × Animated Influence × Animated Strip Time；
  - active Action `rig_nla_driver` 驱动上述四条 Strip 的 strip_time。
验收内容：
1. 关闭 influence 做时间映射对照：隔离 NLA 求值 vs 直接 Action 在映射帧
   （swing 用实测 cyclic 包裹公式，add 用 strip_time 钳制），对全部 706 骨世界矩阵
   统计 mean/P95/P99/max；
2. 默认开启 influence：ActionEvaluationContext 逐帧采样 vs 隔离 NLA 求值，
   全 706 骨矩阵误差统计 + 上下文退出恢复快照；
3. 全栈姿态指纹在不同帧（边界/循环回卷/常规）相异；
4. `--arm RIG-Metarig` / `--arm Metarig` 交替审计、循环回卷帧 125 审计、异常注入
   与恢复：比较进入/退出/跨帧回刷完整状态（含 NLA/驱动曲线/约束/IK_FK/资产清单）；
5. 真实 Rigify 上的 Auto Blend 组合：Auto 轨道时间映射、计划/上下文隔离采样、
   Animated Influence 覆盖斜坡、单侧开关回读陷阱、Cyclic/非 Cyclic 时间叠加，
   全部以全 706 骨世界矩阵对照并验证恢复初始 Auto 状态。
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

RIG_NAME = "RIG-Metarig"
META_NAME = "Metarig"
rig = bpy.data.objects[RIG_NAME]
meta = bpy.data.objects[META_NAME]
ARMS = {RIG_NAME: rig, META_NAME: meta}
ALL_TRACKS = ("rig_wave_track", "rig_nla_swing_track", "rig_nla_add_track")
PLAN_TRACKS = {
    "swing": ("rig_nla_swing_track", "rig_nla_swing_strip", "rig_nla_swing"),
    "add": ("rig_nla_add_track", "rig_nla_add_strip", "rig_nla_add"),
}
SWING_TIME = ((101.0, 3.0), (113.0, 11.0), (125.0, 25.0),
              (137.0, 37.0), (149.0, 49.0))
ADD_TIME = ((101.0, 1.0), (113.0, 5.5), (125.0, 17.5),
            (137.0, 21.0), (149.0, 25.0))
SWING_INFL = ((101.0, 0.80), (113.0, 0.30), (125.0, 0.90),
              (137.0, 0.40), (149.0, 0.15))
ADD_INFL = ((101.0, 0.25), (113.0, 0.85), (125.0, 0.40),
            (137.0, 0.75), (149.0, 0.55))
TIME_KEYS = {"swing": SWING_TIME, "add": ADD_TIME}
INFL_KEYS = {"swing": SWING_INFL, "add": ADD_INFL}
AUTO_TRACKS = ("rig_auto_low_track", "rig_auto_high_track")
AUTO_PLAN_TRACKS = {
    "low": ("rig_auto_low_track", "rig_auto_low_strip", "rig_auto_low"),
    "high": ("rig_auto_high_track", "rig_auto_high_strip", "rig_auto_high"),
}
AUTO_ANIM_FRAMES = (108, 109, 110, 111, 112, 113)
AUTO_TIME_LOW = ((101.0, 18.0), (108.0, 25.0), (113.0, 30.0), (120.0, 30.0))
AUTO_TIME_HIGH = ((108.0, 4.0), (113.0, 9.0), (120.0, 9.0))
AUTO_INFL_LOW = ((101.0, 0.2), (108.0, 0.2), (113.0, 0.8), (120.0, 0.8))
AUTO_INFL_HIGH = ((101.0, 0.9), (108.0, 0.9), (113.0, 0.1), (120.0, 0.1))
AUTO_INFL_LOW_CONST = ((101.0, 0.8), (120.0, 0.8))
SAMPLE_FRAMES = (101, 105, 110, 113, 117, 124, 125, 126, 137, 148, 149)
GROUPS = {
    "boundary": {101, 149},
    "cyclic_wrap": {124, 125, 126, 148, 149},
    "anomaly_out_of_range": {125, 149},
    "regular": set(SAMPLE_FRAMES) - {101, 124, 125, 126, 148, 149},
}

ad = rig.animation_data
swing_strip = ad.nla_tracks["rig_nla_swing_track"].strips["rig_nla_swing_strip"]
add_strip = ad.nla_tracks["rig_nla_add_track"].strips["rig_nla_add_strip"]


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def steady(frame):
    sc = bpy.context.scene
    sc.frame_set(int(frame))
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


def reset_pose(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()


def slot_for(arm, act):
    if act is None:
        return None
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + arm.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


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
    return (float(action_frame) - float(afs)) % (float(afe) - float(afs))


def write_influence_curve(strip, keys):
    strip.use_animated_influence = True
    fc = strip.fcurves.find("influence")
    if fc is None:
        raise RuntimeError("strip.fcurves['influence'] missing")
    fc.keyframe_points.clear()
    for frame, value in keys:
        kp = fc.keyframe_points.insert(float(frame), float(value))
        kp.interpolation = "LINEAR"
    fc.update()


def auto_ramp_weights(frame):
    w_low = 1.0 if frame <= 108 else (max(0.0, (113.0 - frame) / 5.0)
                                       if frame < 113 else 0.0)
    w_high = 0.0 if frame <= 108 else (min(1.0, (frame - 108.0) / 5.0)
                                        if frame < 113 else 1.0)
    return w_low, w_high


def max_world_diff(a, b):
    return max(abs(x - y) for bone in a
               for x, y in zip(a[bone], b[bone]))


def mapped_frame(key, strip_time):
    if key == "swing":
        mapped = wrap_cyclic(strip_time, 1.0, 25.0)
    else:
        mapped = float(strip_time)
    return mapped, max(1.0, min(25.0, mapped))


def world_of(arm):
    flush()
    return {pb.name: tuple(float(v) for row in (arm.matrix_world @ pb.matrix) for v in row)
            for pb in arm.pose.bones}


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


def _fcurve_sig(fcurves):
    out = []
    for c in fcurves or []:
        out.append({
            "data_path": c.data_path, "array_index": int(c.array_index),
            "keys": [[round(float(k.co[0]), 4), round(float(k.co[1]), 4),
                      str(k.interpolation)] for k in c.keyframe_points],
        })
    return sorted(out, key=lambda x: (x["data_path"], x["array_index"]))


def action_fcurves_sig(act):
    out = []
    if act is None:
        return out
    for layer in getattr(act, "layers", []) or []:
        for st in getattr(layer, "strips", []) or []:
            for cb in getattr(st, "channelbags", []) or []:
                out.extend(_fcurve_sig(cb.fcurves))
    return sorted(out, key=lambda x: (x["data_path"], x["array_index"]))


def anim_snapshot(arm):
    adx = getattr(arm, "animation_data", None)
    if adx is None:
        return {"action": None, "action_slot": None, "use_nla": None,
                "tracks": [], "action_fcurves": []}
    tracks = []
    for t in getattr(adx, "nla_tracks", []) or []:
        strips = []
        for s in getattr(t, "strips", []) or []:
            strips.append({
                "name": s.name,
                "action": s.action.name if s.action is not None else None,
                "slot": getattr(getattr(s, "action_slot", None), "identifier", None),
                "mute": bool(s.mute),
                "frame_start": round(float(s.frame_start), 4),
                "frame_end": round(float(s.frame_end), 4),
                "action_frame_start": round(float(s.action_frame_start), 4),
                "action_frame_end": round(float(s.action_frame_end), 4),
                "scale": round(float(s.scale), 4), "repeat": round(float(s.repeat), 4),
                "blend_type": s.blend_type,
                "blend_in": round(float(getattr(s, "blend_in", 0.0)), 4),
                "blend_out": round(float(getattr(s, "blend_out", 0.0)), 4),
                "use_auto_blend": bool(getattr(s, "use_auto_blend", False)),
                "extrapolation": s.extrapolation,
                "influence": round(float(s.influence), 4),
                "use_animated_influence": bool(getattr(s, "use_animated_influence", False)),
                "use_animated_time": bool(getattr(s, "use_animated_time", False)),
                "use_animated_time_cyclic": bool(
                    getattr(s, "use_animated_time_cyclic", False)),
                "strip_time": round(float(getattr(s, "strip_time", 0.0)), 4),
                "fcurves": _fcurve_sig(getattr(s, "fcurves", []) or []),
            })
        tracks.append({"name": t.name, "mute": bool(t.mute), "strips": strips})
    return {
        "action": adx.action.name if adx.action is not None else None,
        "action_slot": getattr(getattr(adx, "action_slot", None), "identifier", None),
        "use_nla": bool(adx.use_nla), "tracks": tracks,
        "action_fcurves": action_fcurves_sig(adx.action),
    }


def inventory():
    return {
        "objects": sorted([o.name, o.type] for o in bpy.data.objects),
        "texts": sorted(t.name for t in bpy.data.texts),
        "collections": sorted(c.name for c in bpy.data.collections),
        "actions": sorted(a.name for a in bpy.data.actions),
    }


def pose_snapshot(arm):
    flush()
    return {
        "arm": arm.name,
        "modes": {pb.name: pb.rotation_mode for pb in arm.pose.bones},
        "basis": {pb.name: [round(float(v), 4) for row in pb.matrix_basis for v in row]
                  for pb in arm.pose.bones},
        "world": {pb.name: [round(float(v), 4)
                            for row in (arm.matrix_world @ pb.matrix) for v in row]
                  for pb in arm.pose.bones},
        "constraints": {pb.name: [[c.name, bool(c.mute)] for c in pb.constraints]
                        for pb in arm.pose.bones if len(pb.constraints)},
        "ik_fk": {pb.name: round(float(pb["IK_FK"]), 4)
                  for pb in arm.pose.bones if "IK_FK" in pb.keys()},
    }


def full_snapshot():
    flush()
    sc = bpy.context.scene
    active = getattr(bpy.context.view_layer.objects, "active", None)
    return {
        "rig": {"pose": pose_snapshot(rig), "anim": anim_snapshot(rig)},
        "meta": {"pose": pose_snapshot(meta), "anim": anim_snapshot(meta)},
        "frame": [int(sc.frame_current), round(float(sc.frame_subframe), 4)],
        "active": active.name if active is not None else None,
        "inventory": inventory(),
    }


def _num_diff(a, b, path, out):
    # 状态语义（NLA/曲线/约束/帧/清单）必须逐项严格一致；姿态矩阵允许
    # Blender 约束求值的 float32 舍入噪声（实测 basis <= 6e-8，world <= 1e-4）。
    tol = 5e-4 if (".pose.world" in path or ".pose.basis" in path) else 0.0
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(path + "." + k)
            else:
                _num_diff(a[k], b[k], path + "." + k, out)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(path)
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _num_diff(x, y, "%s[%d]" % (path, i), out)
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None \
            or isinstance(a, str) or isinstance(b, str):
        if a != b:
            out.append(path)
    else:
        if abs(float(a) - float(b)) > tol:
            out.append(path)


def snapshot_diff(a, b):
    out = []
    _num_diff(a, b, "$", out)
    return out


def snapshot_digest(snap):
    return full_digest(snap, short=16)


def pose_digest(world):
    raw = json.dumps({k: [round(v, 5) for v in vals] for k, vals in world.items()},
                     sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def non_identity_count(arm):
    return sum(1 for pb in arm.pose.bones
               if max(abs(float(pb.matrix_basis[r][c]) - (1.0 if r == c else 0.0))
                      for r in range(4) for c in range(4)) > 1e-4)


def configure_rig(tracks=ALL_TRACKS, frame=113):
    drv = bpy.data.actions["rig_nla_driver"]
    ad.action = drv
    ad.action_slot = slot_for(rig, drv)
    ad.use_nla = True
    enabled = set(tracks)
    for t in ad.nla_tracks:
        t.mute = t.name not in enabled
        for s in t.strips:
            s.mute = False
    reset_pose(rig)
    steady(frame)


def direct_rig_world(action_name, frame):
    act = bpy.data.actions[action_name]
    ad.action = act
    ad.action_slot = slot_for(rig, act)
    ad.use_nla = False
    for t in ad.nla_tracks:
        t.mute = True
    reset_pose(rig)
    clamped = max(1.0, min(25.0, float(frame)))
    if abs(clamped - round(clamped)) < 1e-8:
        steady(int(round(clamped)))
    else:
        eval_fraction(clamped)
    return world_of(rig)


def configure_auto_anim(frame, low_time=False, high_time=False,
                        low_anim=False, high_anim=False, auto_blend=True):
    drv = bpy.data.actions["rig_nla_driver"]
    ad.action = drv
    ad.action_slot = slot_for(rig, drv)
    ad.use_nla = True
    for t in ad.nla_tracks:
        t.mute = t.name not in AUTO_TRACKS
        for s in t.strips:
            s.mute = False
    lo = ad.nla_tracks["rig_auto_low_track"].strips["rig_auto_low_strip"]
    hi = ad.nla_tracks["rig_auto_high_track"].strips["rig_auto_high_strip"]
    lo.use_animated_time_cyclic = True
    hi.use_animated_time_cyclic = False
    for st, use_time, use_anim in ((lo, low_time, low_anim), (hi, high_time, high_anim)):
        st.use_auto_blend = False
        st.blend_in = 0.0
        st.blend_out = 0.0
        st.use_animated_time = bool(use_time)
        st.use_animated_influence = bool(use_anim)
    reset_pose(rig)
    steady(105)
    if auto_blend:
        lo.use_auto_blend = True
        hi.use_auto_blend = True
    reset_pose(rig)
    steady(frame)


def auto_ref_world(frame, w_low, w_high, low_time=False, high_time=False):
    lo = ad.nla_tracks["rig_auto_low_track"].strips["rig_auto_low_strip"]
    hi = ad.nla_tracks["rig_auto_high_track"].strips["rig_auto_high_strip"]
    write_influence_curve(lo, ((101.0, w_low), (120.0, w_low)))
    write_influence_curve(hi, ((101.0, w_high), (120.0, w_high)))
    configure_auto_anim(frame, low_time=low_time, high_time=high_time,
                        low_anim=True, high_anim=True, auto_blend=False)
    return world_of(rig)


# ---------- 0) 夹具信息与基线 ----------
configure_rig(tracks=ALL_TRACKS, frame=113)
baseline = full_snapshot()
fixture_info = {
    "armatures": sorted(o.name for o in bpy.data.objects if o.type == "ARMATURE"),
    "bones": {name: len(arm.data.bones) for name, arm in ARMS.items()},
    "meshes": {
        name: sorted(o.name for o in bpy.data.objects
                     if o.type == "MESH" and not o.name.startswith("WGT-")
                     and any(m.type == "ARMATURE" and m.object is arm
                             for m in o.modifiers))
        for name, arm in ARMS.items()
    },
    "actions": sorted(a.name for a in bpy.data.actions),
    "rig_action": baseline["rig"]["anim"]["action"],
    "rig_action_slot": baseline["rig"]["anim"]["action_slot"],
    "meta_action": baseline["meta"]["anim"]["action"],
    "rig_tracks": [t["name"] for t in baseline["rig"]["anim"]["tracks"]],
    "rig_strips": {t["name"]: t["strips"][0] for t in baseline["rig"]["anim"]["tracks"]},
    "driver_fcurves": [fc["data_path"] for fc in baseline["rig"]["anim"]["action_fcurves"]],
    "driver_fcurve_count": len(baseline["rig"]["anim"]["action_fcurves"]),
    "rig_constraint_bones": sum(1 for pb in rig.pose.bones if len(pb.constraints)),
    "rig_ik_fk": baseline["rig"]["pose"]["ik_fk"],
    "widget_collections": sorted(c.name for c in bpy.data.collections
                                 if c.name.startswith("WGTS")),
    "ui_texts": sorted(t.name for t in bpy.data.texts if t.name.endswith("_ui.py")),
    "scene_frame": baseline["frame"],
    "range": [int(bpy.context.scene.frame_start), int(bpy.context.scene.frame_end)],
    "rig_non_identity": non_identity_count(rig),
    "meta_non_identity": non_identity_count(meta),
}

# ---------- 1) 关闭 influence 的时间映射对照（Rigify 真实约束图） ----------
raw_timeonly = {}
timeonly_rows = []
timeonly_pairs = []
timeonly_by_group = {g: [] for g in GROUPS}
for key, (track, strip_name, action_name) in PLAN_TRACKS.items():
    strip = ad.nla_tracks[track].strips[strip_name]
    orig_blend = strip.blend_type
    # ADD 对控制骨四元数是叠加合成，与直接 Action 的覆盖写入本就不等价；
    # 这里只验证时间映射，临时切 REPLACE 让隔离求值 = 直接 Action。
    strip.blend_type = "REPLACE"
    strip.use_animated_influence = False
    configure_rig(tracks=(track,), frame=101)
    raw_timeonly[key] = {}
    for f in SAMPLE_FRAMES:
        reset_pose(rig)
        steady(f)
        st = float(strip.strip_time)
        mapped, clamped = mapped_frame(key, st)
        raw_world = world_of(rig)
        raw_timeonly[key][f] = {"world": raw_world, "strip_time": st,
                                "mapped": mapped, "clamped": clamped}
    strip.use_animated_influence = True
    strip.blend_type = orig_blend
    for f in SAMPLE_FRAMES:
        rec = raw_timeonly[key][f]
        direct_world = direct_rig_world(action_name, rec["clamped"])
        pairs = [(rec["world"], direct_world)]
        timeonly_pairs.extend(pairs)
        for g, frames in GROUPS.items():
            if f in frames:
                timeonly_by_group[g].extend(pairs)
        wmax = max(abs(a - b) for bone in rec["world"]
                   for a, b in zip(rec["world"][bone], direct_world[bone]))
        timeonly_rows.append({
            "plan": key, "frame": f, "strip_time": round(rec["strip_time"], 4),
            "mapped": round(rec["mapped"], 4), "clamped": round(rec["clamped"], 4),
            "world_max": round(wmax, 8),
        })

# ---------- 2) 默认 influence 下隔离求值 + Context 采样 ----------
raw_default = {}
default_props = {}
for key, (track, strip_name, action_name) in PLAN_TRACKS.items():
    configure_rig(tracks=(track,), frame=101)
    strip = ad.nla_tracks[track].strips[strip_name]
    raw_default[key] = {}
    default_props[key] = {}
    for f in SAMPLE_FRAMES:
        reset_pose(rig)
        steady(f)
        raw_default[key][f] = world_of(rig)
        default_props[key][f] = {
            "strip_time": round(float(strip.strip_time), 4),
            "influence": round(float(strip.influence), 4),
        }

plans = {}
ctx_bounds = {}
ctx_world = {}
ctx_restored = []
for key, (track, strip_name, action_name) in PLAN_TRACKS.items():
    act = bpy.data.actions[action_name]
    plan = aae.build_action_plan(rig, [act])[0]
    timing = plan.get("timing") or {}
    plans[key] = {
        "in_nla": bool(plan.get("in_nla")),
        "track": plan.get("track"), "strip": plan.get("strip"),
        "domain": aae.plan_sampling_domain(plan),
        "ambiguous": bool(plan.get("ambiguous")),
        "timing_differs": bool(plan.get("timing_differs")),
        "timing": {k: timing.get(k) for k in (
            "use_animated_time", "use_animated_time_cyclic", "use_animated_influence",
            "blend_type", "frame_start", "frame_end",
            "action_frame_start", "action_frame_end")},
        "window": list(aae.plan_sampling_window(plan, step=1)[0])[:2]
                  + list(aae.plan_sampling_window(plan, step=1)[0])[-2:],
    }
    configure_rig(tracks=ALL_TRACKS, frame=113)
    before = full_snapshot()
    ctx_world[key] = {}
    with aae.action_evaluation_context(rig, plan) as ctx:
        ctx_bounds[key] = dict(ctx.bound or {})
        for fr in ctx.samples(step=1):
            f = fr["scene_frame"]
            if f in SAMPLE_FRAMES:
                flush()
                ctx_world[key][f] = world_of(rig)
    after = full_snapshot()
    diff = snapshot_diff(before, after)
    state_cmp = compare_states(before, after, pose_tol=5e-4)
    ctx_restored.append({
        "plan": key, "equal": not diff, "diff": diff[:20],
        "state_digest_before": snapshot_digest(before),
        "state_digest_after": snapshot_digest(after),
        "state": state_cmp,
    })

ctx_raw_pairs = []
ctx_raw_by_group = {g: [] for g in GROUPS}
sampling_rows = []
for key in ("swing", "add"):
    for f in SAMPLE_FRAMES:
        pairs = [(ctx_world[key][f], raw_default[key][f])]
        ctx_raw_pairs.extend(pairs)
        for g, frames in GROUPS.items():
            if f in frames:
                ctx_raw_by_group[g].extend(pairs)
        wmax = max(abs(a - b) for bone in ctx_world[key][f]
                   for a, b in zip(ctx_world[key][f][bone], raw_default[key][f][bone]))
        st = default_props[key][f]["strip_time"]
        infl = default_props[key][f]["influence"]
        sampling_rows.append({
            "plan": key, "frame": f,
            "strip_time": st, "influence": infl,
            "influence_expected": round(curve_value(INFL_KEYS[key], f), 4),
            "world_max": round(wmax, 8),
        })

# ---------- 3) 全栈姿态指纹 ----------
configure_rig(tracks=ALL_TRACKS, frame=101)
full_rows = []
for f in SAMPLE_FRAMES:
    reset_pose(rig)
    steady(f)
    world = world_of(rig)
    full_rows.append({
        "frame": f, "pose_digest": pose_digest(world),
        "non_identity": non_identity_count(rig),
    })

# ---------- 4) 审计隔离（RIG / Metarig / 循环回卷帧 / 异常注入） ----------
SCENARIOS = (
    ("rig_default_113", RIG_NAME, 113, False),
    ("meta_default_113", META_NAME, 113, False),
    ("rig_cyclic_125", RIG_NAME, 125, False),
    ("rig_exception_113", RIG_NAME, 113, True),
    ("rig_after_113", RIG_NAME, 113, False),
)


def audit_call(label, want_arm, frame, inject):
    configure_rig(tracks=ALL_TRACKS, frame=frame)
    pre = full_snapshot()
    out = work / ("audit_%s.json" % label)
    orig_hair = ba.audit_hair

    def boom_hair(a, meshes, modes=None):
        pb = a.pose.bones.get("DEF-hand.R") or a.pose.bones.get("hand.R")
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.6, -0.4, 0.3)
        raise RuntimeError("injected rigify nla audit failure: " + a.name)

    buf = io.StringIO()
    raised, rc, doc = "", None, None
    if inject:
        ba.audit_hair = boom_hair
    try:
        try:
            with contextlib.redirect_stdout(buf):
                rc = int(ba.main(["--", "--arm", want_arm, "--out", str(out)]))
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__ + ":" + str(e)
    finally:
        ba.audit_hair = orig_hair
    if out.is_file():
        doc = json.loads(out.read_text(encoding="utf-8"))
    after = full_snapshot()
    state_after = compare_states(pre, after, pose_tol=5e-4)
    other = 125 if frame != 125 else 149
    steady(other)
    steady(frame)
    scrubbed = full_snapshot()
    diff_after = snapshot_diff(pre, after)
    diff_scrub = snapshot_diff(pre, scrubbed)
    state_scrub = compare_states(pre, scrubbed, pose_tol=5e-4)
    xtalk = (doc or {}).get("xtalk") or []
    stretch = (doc or {}).get("stretch") or []
    return {
        "label": label, "want_arm": want_arm, "frame": frame, "inject": inject,
        "rc": rc, "raised": raised, "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "other_armatures": sorted(((doc or {}).get("other_armatures") or {}).keys()),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "pose_noop": (doc or {}).get("pose_noop"),
        "xtalk_rows": len(xtalk), "xtalk_bones": [r.get("bone") for r in xtalk],
        "stretch_rows": len(stretch),
        "skipped_stdout": "AUDIT skipped" in buf.getvalue(),
        "unchanged": not diff_after, "diff": diff_after[:24],
        "scrub_equal": not diff_scrub, "scrub_diff": diff_scrub[:24],
        "state_digest_before": snapshot_digest(pre),
        "state_digest_after": snapshot_digest(after),
        "state_digest_scrubbed": snapshot_digest(scrubbed),
        "state_after": state_after,
        "state_scrubbed": state_scrub,
        "pose_digest": pose_digest(world_of(rig)),
        "stdout_tail": buf.getvalue()[-1000:],
    }


audit_rows = [audit_call(*sc) for sc in SCENARIOS]

# ---------- 5) 真实 Rigify Auto Blend × Animated Influence/Time 组合 ----------
auto_lo = ad.nla_tracks["rig_auto_low_track"].strips["rig_auto_low_strip"]
auto_hi = ad.nla_tracks["rig_auto_high_track"].strips["rig_auto_high_strip"]
auto_initial = {}
for key, strip in (("low", auto_lo), ("high", auto_hi)):
    auto_initial[key] = {
        "blend_type": strip.blend_type,
        "blend_in": float(strip.blend_in), "blend_out": float(strip.blend_out),
        "use_auto_blend": bool(strip.use_auto_blend),
        "influence": float(strip.influence),
        "use_animated_influence": bool(strip.use_animated_influence),
        "use_animated_time": bool(strip.use_animated_time),
        "use_animated_time_cyclic": bool(strip.use_animated_time_cyclic),
        "mute": bool(strip.mute),
        "fcurves": {
            (fc.data_path, int(fc.array_index)): [
                (float(k.co[0]), float(k.co[1]), str(k.interpolation))
                for k in fc.keyframe_points]
            for fc in strip.fcurves
        },
    }


def restore_auto_initial():
    for key, strip in (("low", auto_lo), ("high", auto_hi)):
        init = auto_initial[key]
        strip.use_animated_influence = False
        strip.use_auto_blend = False
        strip.blend_in = init["blend_in"]
        strip.blend_out = init["blend_out"]
        strip.use_animated_time = init["use_animated_time"]
        strip.use_animated_time_cyclic = init["use_animated_time_cyclic"]
        for fc in strip.fcurves:
            keys = init["fcurves"].get((fc.data_path, int(fc.array_index)))
            if keys is None:
                continue
            fc.keyframe_points.clear()
            for x, y, interp in keys:
                kp = fc.keyframe_points.insert(x, y)
                kp.interpolation = interp
            fc.update()
        strip.influence = init["influence"]
        strip.use_animated_influence = init["use_animated_influence"]
        strip.mute = init["mute"]


# 5a) 两个 Auto Strip 的时间映射（关 influence，临时 REPLACE，对全部 706 骨直接 Action 对照）
auto_time_raw = {}
for key, (track, strip_name, action_name) in AUTO_PLAN_TRACKS.items():
    strip = ad.nla_tracks[track].strips[strip_name]
    orig_blend = strip.blend_type
    orig_anim = strip.use_animated_influence
    strip.blend_type = "REPLACE"
    strip.use_animated_influence = False
    strip.use_auto_blend = False
    configure_rig(tracks=(track,), frame=101)
    auto_time_raw[key] = {}
    for f in AUTO_ANIM_FRAMES:
        reset_pose(rig)
        steady(f)
        st = float(strip.strip_time)
        mapped = wrap_cyclic(st, 1.0, 25.0) if key == "low" else float(st)
        auto_time_raw[key][f] = {
            "world": world_of(rig), "strip_time": st, "mapped": mapped,
            "clamped": max(1.0, min(25.0, mapped)),
        }
    strip.blend_type = orig_blend
    strip.use_animated_influence = orig_anim

auto_time_rows = []
auto_time_pairs = []
for key, (_, _, action_name) in AUTO_PLAN_TRACKS.items():
    for f in AUTO_ANIM_FRAMES:
        rec = auto_time_raw[key][f]
        direct = direct_rig_world(action_name, rec["clamped"])
        pairs = [(rec["world"], direct)]
        auto_time_pairs.extend(pairs)
        auto_time_rows.append({
            "key": key, "frame": f,
            "strip_time": round(rec["strip_time"], 4),
            "mapped": round(rec["mapped"], 4),
            "clamped": round(rec["clamped"], 4),
            "world_max": round(max_world_diff(rec["world"], direct), 8),
        })

# 5a2) Auto 轨道计划/上下文采样：默认开关下隔离 NLA vs ActionEvaluationContext 全 706 骨对照
auto_plans = {}
auto_iso_raw = {}
auto_ctx_rows = []
auto_ctx_restored = []
for key, (track, strip_name, action_name) in AUTO_PLAN_TRACKS.items():
    act = bpy.data.actions[action_name]
    plan = aae.build_action_plan(rig, [act])[0]
    timing = plan.get("timing") or {}
    auto_plans[key] = {
        "in_nla": bool(plan.get("in_nla")),
        "track": plan.get("track"), "strip": plan.get("strip"),
        "domain": aae.plan_sampling_domain(plan),
        "ambiguous": bool(plan.get("ambiguous")),
        "timing_differs": bool(plan.get("timing_differs")),
        "window": list(aae.plan_sampling_window(plan, step=1)[0]),
        "timing": {k: timing.get(k) for k in (
            "use_animated_time", "use_animated_time_cyclic", "use_animated_influence",
            "use_auto_blend", "blend_type", "frame_start", "frame_end",
            "action_frame_start", "action_frame_end")},
    }
    configure_rig(tracks=(track,), frame=101)
    raw = {}
    for f in AUTO_ANIM_FRAMES:
        reset_pose(rig)
        steady(f)
        raw[f] = world_of(rig)
    auto_iso_raw[key] = raw
    configure_rig(tracks=ALL_TRACKS, frame=113)
    before = full_snapshot()
    ctx_w = {}
    with aae.action_evaluation_context(rig, plan) as ctx:
        for fr in ctx.samples(step=1):
            f = fr["scene_frame"]
            if f in AUTO_ANIM_FRAMES:
                flush()
                ctx_w[f] = world_of(rig)
    after = full_snapshot()
    diff = snapshot_diff(before, after)
    state_cmp = compare_states(before, after, pose_tol=5e-4)
    auto_ctx_restored.append({
        "key": key, "equal": not diff, "diff": diff[:20],
        "state": state_cmp,
    })
    for f in AUTO_ANIM_FRAMES:
        auto_ctx_rows.append({
            "key": key, "frame": f,
            "world_max": round(max_world_diff(ctx_w[f], raw[f]), 8),
        })

# 5b) 两侧 Animated Influence 覆盖 Auto Blend 斜坡（706 骨世界矩阵对照常量曲线的无 Auto Blend 参考）
auto_infl_rows = []
for f in AUTO_ANIM_FRAMES:
    w_l = curve_value(AUTO_INFL_LOW, f)
    w_h = curve_value(AUTO_INFL_HIGH, f)
    ramp_l, ramp_h = auto_ramp_weights(f)
    write_influence_curve(auto_lo, AUTO_INFL_LOW)
    write_influence_curve(auto_hi, AUTO_INFL_HIGH)
    configure_auto_anim(f, low_time=False, high_time=False,
                        low_anim=True, high_anim=True, auto_blend=True)
    obs = world_of(rig)
    props = {
        "blend_in_low": round(float(auto_lo.blend_in), 4),
        "blend_out_low": round(float(auto_lo.blend_out), 4),
        "blend_in_high": round(float(auto_hi.blend_in), 4),
        "blend_out_high": round(float(auto_hi.blend_out), 4),
        "strip_infl_low": round(float(auto_lo.influence), 4),
        "strip_infl_high": round(float(auto_hi.influence), 4),
    }
    ref_curve = auto_ref_world(f, w_l, w_h, low_time=False, high_time=False)
    ref_ramp = auto_ref_world(f, ramp_l, ramp_h, low_time=False, high_time=False)
    auto_infl_rows.append({
        "frame": f,
        "curve_low": round(w_l, 5), "curve_high": round(w_h, 5),
        "auto_ramp_low": round(ramp_l, 5), "auto_ramp_high": round(ramp_h, 5),
        "world_vs_curve_max": round(max_world_diff(obs, ref_curve), 8),
        "world_vs_ramp_max": round(max_world_diff(obs, ref_ramp), 8),
        "pose_digest": pose_digest(obs), **props,
    })

# 5c) 单侧 Animated Influence：低轨曲线覆盖，高轨关闭开关仍走 Auto Blend 斜坡
auto_one_side_rows = []
for f in AUTO_ANIM_FRAMES:
    w_l = curve_value(AUTO_INFL_LOW_CONST, f)
    ramp_l, ramp_h = auto_ramp_weights(f)
    curve_h = curve_value(AUTO_INFL_HIGH, f)
    write_influence_curve(auto_lo, AUTO_INFL_LOW_CONST)
    write_influence_curve(auto_hi, AUTO_INFL_HIGH)
    configure_auto_anim(f, low_time=False, high_time=False,
                        low_anim=True, high_anim=False, auto_blend=True)
    obs = world_of(rig)
    high_readback = float(auto_hi.influence)
    ref_expected = auto_ref_world(f, w_l, ramp_h, low_time=False, high_time=False)
    ref_stale = auto_ref_world(f, w_l, high_readback, low_time=False, high_time=False)
    auto_one_side_rows.append({
        "frame": f,
        "curve_low": round(w_l, 5), "auto_ramp_high": round(ramp_h, 5),
        "curve_high_expected": round(curve_h, 5),
        "high_curve_readback": round(high_readback, 5),
        "world_vs_expected_max": round(max_world_diff(obs, ref_expected), 8),
        "world_vs_stale_readback_max": round(max_world_diff(obs, ref_stale), 8),
        "strip_infl_low": round(float(auto_lo.influence), 5),
        "pose_digest": pose_digest(obs),
    })

# 5d) Animated Influence + Cyclic/非 Cyclic Animated Strip Time 同时存在
auto_time_infl_rows = []
for f in AUTO_ANIM_FRAMES:
    w_l = curve_value(AUTO_INFL_LOW, f)
    w_h = curve_value(AUTO_INFL_HIGH, f)
    st_l = curve_value(AUTO_TIME_LOW, f)
    st_h = curve_value(AUTO_TIME_HIGH, f)
    mapped_l = wrap_cyclic(st_l, 1.0, 25.0)
    mapped_h = float(st_h)
    write_influence_curve(auto_lo, AUTO_INFL_LOW)
    write_influence_curve(auto_hi, AUTO_INFL_HIGH)
    configure_auto_anim(f, low_time=True, high_time=True,
                        low_anim=True, high_anim=True, auto_blend=True)
    obs = world_of(rig)
    obs_st_l = float(auto_lo.strip_time)
    obs_st_h = float(auto_hi.strip_time)
    ref = auto_ref_world(f, w_l, w_h, low_time=True, high_time=True)
    auto_time_infl_rows.append({
        "frame": f,
        "curve_low": round(w_l, 5), "curve_high": round(w_h, 5),
        "strip_time_low": round(obs_st_l, 4), "strip_time_high": round(obs_st_h, 4),
        "expected_strip_time_low": round(st_l, 4),
        "expected_strip_time_high": round(st_h, 4),
        "mapped_low": round(mapped_l, 4), "mapped_high": round(mapped_h, 4),
        "world_vs_ref_max": round(max_world_diff(obs, ref), 8),
        "pose_digest": pose_digest(obs),
    })

restore_auto_initial()
configure_rig(tracks=ALL_TRACKS, frame=113)
auto_final_state = compare_states(baseline, full_snapshot(), pose_tol=5e-4)

final_snap = full_snapshot()
final_diff = snapshot_diff(baseline, final_snap)
final_state = compare_states(baseline, final_snap, pose_tol=5e-4)
baseline_digest = snapshot_digest(baseline)

digests = {r["frame"]: r["pose_digest"] for r in full_rows}
result = {
    "fixture": fixture_info,
    "timeonly_rows": timeonly_rows,
    "stats": {
        "timeonly_raw_vs_direct": matrix_stats(timeonly_pairs),
        "timeonly_by_group": {g: matrix_stats(p) for g, p in timeonly_by_group.items()},
        "context_vs_raw": matrix_stats(ctx_raw_pairs),
        "context_vs_raw_by_group": {g: matrix_stats(p) for g, p in ctx_raw_by_group.items()},
    },
    "plans": plans,
    "ctx_bounds": {k: {kk: vv for kk, vv in (b or {}).items() if kk in (
        "in_nla", "track", "strip", "slot", "slot_matches_arm", "skip",
        "ambiguous", "timing_differs", "animated_time_driver_kept")}
        for k, b in ctx_bounds.items()},
    "ctx_restored": ctx_restored,
    "sampling_rows": sampling_rows,
    "fullstack_rows": full_rows,
    "fullstack_distinct_digests": len(set(digests.values())),
    "auto_anim": {
        "frames": list(AUTO_ANIM_FRAMES),
        "time_rows": auto_time_rows,
        "stats": {"time_raw_vs_direct": matrix_stats(auto_time_pairs)},
        "plans": auto_plans,
        "ctx_rows": auto_ctx_rows,
        "ctx_restored": auto_ctx_restored,
        "rows_influence": auto_infl_rows,
        "rows_one_side": auto_one_side_rows,
        "rows_time": auto_time_infl_rows,
        "restored_state": auto_final_state,
    },
    "audit_rows": audit_rows,
    "baseline_state_digest": baseline_digest,
    "final": {"equal": not final_diff, "diff": final_diff[:24],
              "state_digest": snapshot_digest(final_snap),
              "state": final_state},
}
(work / "rigify_nla_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("RIGIFY_NLA_PROBE OK", work / "rigify_nla_result.json")