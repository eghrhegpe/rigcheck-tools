# -*- coding: utf-8 -*-
"""真实 Blender NLA 混合模式 / 影响(influence) 语义 + 审计隔离探针。

Blender 5.2 实测约束：NlaStrip 的静态 influence 属性写回不会进入求值（恒按 1.0），
影响必须由 Strip 本地 F-Curve `strip.fcurves["influence"]` 提供（开启
`use_animated_influence` 会自动创建该曲线）。且两个开关互斥：
  - use_animated_influence=True：取影响曲线值，blend_in/out 斜坡被忽略；
  - use_animated_influence=False：影响曲线被忽略、按 1.0 求值，但 blend_in/out 斜坡生效。
因此本探针用：
  - use_animated_influence=True + 单键 CONSTANT 曲线表达“静态影响值”；
  - use_animated_influence=True + 多键 LINEAR 曲线表达 Animated Influence；
  - use_animated_influence=False + blend_in / blend_out 表达起止斜坡。

独立测试矩阵：
1. 混合模式矩阵（帧 9、影响=1.0）：REPLACE / ADD / SUBTRACT / MULTIPLY / COMBINE
   分别与 base/mod 直接 Action 参考逐通道核对（overlap、base-only、mod-only 三类骨）。
2. 影响矩阵：
   - 静态影响 0 / 0.25 / 0.5 / 1.0：REPLACE 下等于 base + w*(mod - base)；
   - blend_in=6 / blend_out=6 斜坡：帧 1/4/7/13/19/22/25 有效影响 0/0.5/1/1/1/0.5/0；
   - Animated Influence（1→0.15、9→0.85、17→0.30、25→0.70，LINEAR）：
     帧 1/5/9/13/17/21/25 的 strip.influence 与有效权重 0.15/0.5/0.85/0.575/0.3/0.5/0.7，
     ADD 与 REPLACE 两种混合的逐通道姿态均与公式一致。
3. 求值链矩阵：anim_action_eval 对 blend_mod 计划解析出混合/影响元数据；
   ActionEvaluationContext 在 Animated Influence 下逐帧采样，采样姿态等于 w*A(f)，
   退出后完整恢复 Action/slot/NLA/曲线/帧/姿态。
4. 审计矩阵：默认 Animated ADD、REPLACE 帧13、静态 0.5、MULTIPLY、blend 斜坡帧4
   五种状态分别运行 bind_audit --arm BlendArm，比较进入/退出完整快照并跨帧回刷；
   另注入 audit_hair 异常并验证恢复与异常后重跑，6 次正常审计读数摘要一致。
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
from core import anim_action_eval as aae  # noqa: E402

ARM_NAME = "BlendArm"
OVERLAP_BONES = ("DEF-upper_arm.L", "DEF-forearm.L")
BASE_ONLY_BONES = ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
MOD_ONLY_BONES = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R")
BASE_BONES = OVERLAP_BONES + BASE_ONLY_BONES
MOD_BONES = OVERLAP_BONES + MOD_ONLY_BONES
CHECK_BONES = ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-thigh.L",
               "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R")

BASE_LOC_BONES = ("DEF-upper_arm.L", "DEF-thigh.L")
MOD_LOC_BONES = ("DEF-upper_arm.L", "DEF-hand.R")

ANIM_KEYS = ((1.0, 0.15), (9.0, 0.85), (17.0, 0.30), (25.0, 0.70))
STATIC_KEYS = lambda v: ((1.0, float(v)),)  # noqa: E731
ANIM_FRAMES = (1, 5, 9, 13, 17, 21, 25)
RAMP_FRAMES = (1, 4, 7, 13, 19, 22, 25)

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


def strip_of(track_name):
    return arm.animation_data.nla_tracks[track_name].strips[0]


def _fcurve_sig(strip):
    out = []
    for c in getattr(strip, "fcurves", []) or []:
        keys = [[round(float(k.co[0]), 5), round(float(k.co[1]), 5), str(k.interpolation)]
                for k in c.keyframe_points]
        out.append({"data_path": c.data_path, "keys": keys})
    return sorted(out, key=lambda x: x["data_path"])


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
                "use_animated_time_cyclic": bool(getattr(s, "use_animated_time_cyclic", False)),
                "strip_time": round(float(getattr(s, "strip_time", 0.0)), 5),
                "fcurves": _fcurve_sig(s),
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


def local_pose(snap, bones):
    return {b: {"euler": snap["euler"][b], "location": snap["location"][b]}
            for b in bones}


def pose_now(bones):
    flush()
    return {b: {"euler": [round(float(v), 5) for v in arm.pose.bones[b].rotation_euler],
                "location": [round(float(v), 5) for v in arm.pose.bones[b].location]}
            for b in bones}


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


def set_influence_curve(strip, keys, animated=True):
    """把影响曲线写成 keys；单键用 CONSTANT 表达静态影响，多键用 LINEAR。

    Blender 5.2 实测：只有 use_animated_influence=True 时该曲线才进入求值，
    且此时 blend_in/blend_out 斜坡被忽略；use_animated_influence=False 时
    曲线被忽略、影响恒为 1.0，但 blend_in/blend_out 斜坡生效。
    """
    strip.use_animated_influence = False
    fc = strip.fcurves.find("influence")
    if fc is None:
        strip.use_animated_influence = True
        fc = strip.fcurves.find("influence")
    assert fc is not None, "strip.fcurves['influence'] 不存在"
    fc.keyframe_points.clear()
    interp = "LINEAR" if len(keys) > 1 else "CONSTANT"
    for frame, value in keys:
        kp = fc.keyframe_points.insert(float(frame), float(value))
        kp.interpolation = interp
    strip.use_animated_influence = bool(animated)
    fc.update()
    return fc


def apply_config(current_frame=9, blend="ADD", blend_in=0.0, blend_out=0.0,
                 infl_keys=ANIM_KEYS, base_muted=False, mod_muted=False,
                 animated_flag=None):
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = None
    ad.use_nla = True
    ad.nla_tracks["base_track"].mute = bool(base_muted)
    ad.nla_tracks["mod_track"].mute = bool(mod_muted)
    s = strip_of("mod_track")
    s.blend_type = blend
    s.use_auto_blend = False
    s.blend_in = float(blend_in)
    s.blend_out = float(blend_out)
    flag = True if animated_flag is None else bool(animated_flag)
    set_influence_curve(s, infl_keys, animated=flag)
    eval_at(current_frame)
    reset_pose()
    eval_at(current_frame)
    return snapshot_all()


def direct_pose(action_name, frame):
    ad = arm.animation_data
    act = bpy.data.actions[action_name]
    ad.action = act
    ad.action_slot = slot_for(act)
    ad.use_nla = False
    eval_at(frame)
    reset_pose()
    eval_at(frame)
    return snapshot_all()


def curve_influence(keys, frame):
    """按 LINEAR 键控曲线求值（单键恒值）。"""
    if len(keys) == 1:
        return float(keys[0][1])
    f = float(frame)
    if f <= keys[0][0]:
        return float(keys[0][1])
    if f >= keys[-1][0]:
        return float(keys[-1][1])
    for (f0, v0), (f1, v1) in zip(keys[:-1], keys[1:]):
        if f0 <= f <= f1:
            t = (f - f0) / (f1 - f0)
            return float(v0) + t * (float(v1) - float(v0))
    return float(keys[-1][1])


def _touched(bone, field, action):
    if field == "euler":
        return bone in (BASE_BONES if action == "base" else MOD_BONES)
    return bone in (BASE_LOC_BONES if action == "base" else MOD_LOC_BONES)


def expected_blend(mode, base, mod):
    """按 Blender 实测通道语义计算期望局部姿态（euler/location）。"""
    out = {}
    for b in CHECK_BONES:
        out[b] = {}
        for field in ("euler", "location"):
            row = []
            for i in range(3):
                bt = _touched(b, field, "base")
                mt = _touched(b, field, "mod")
                bv = base[field][b][i] if bt else 0.0
                mv = mod[field][b][i] if mt else 0.0
                if not mt:
                    val = bv
                elif mode == "REPLACE":
                    val = mv
                elif mode in ("ADD", "COMBINE"):
                    val = bv + mv
                elif mode == "SUBTRACT":
                    val = bv - mv
                elif mode == "MULTIPLY":
                    val = bv * mv
                else:
                    raise ValueError(mode)
                row.append(val)
            out[b][field] = row
    return out


def expected_influence(mode, base, mod, weight):
    """REPLACE: base + w*(mod-base)；ADD: base + w*mod（仅 mod 触达的通道）。"""
    out = {}
    for b in CHECK_BONES:
        out[b] = {}
        for field in ("euler", "location"):
            row = []
            for i in range(3):
                bt = _touched(b, field, "base")
                mt = _touched(b, field, "mod")
                bv = base[field][b][i] if bt else 0.0
                mv = mod[field][b][i] if mt else 0.0
                if not mt:
                    val = bv
                elif mode == "REPLACE":
                    val = bv + weight * (mv - bv)
                elif mode == "ADD":
                    val = bv + weight * mv
                else:
                    raise ValueError(mode)
                row.append(val)
            out[b][field] = row
    return out


def cmp_pose(snap, expected, bones=CHECK_BONES):
    return tolerant_equal(local_pose(snap, bones), expected)


def eff_from_pose(snap, base, mod, bone="DEF-forearm.L"):
    """从 overlap 骨的 euler.x 反解有效影响权重（base/mod 通道差明显）。"""
    b = base["euler"][bone][0]
    m = mod["euler"][bone][0]
    x = snap["euler"][bone][0]
    if abs(m - b) < 1e-9:
        return None
    return (x - b) / (m - b)


# ---------- 1) 混合模式矩阵（帧 9，静态影响=1.0） ----------
REF_FRAMES = (1, 4, 5, 7, 9, 13, 17, 19, 21, 22, 25)
refs = {}
for f in REF_FRAMES:
    for act in ("blend_base", "blend_mod"):
        refs[(act, f)] = direct_pose(act, f)
base9, mod9 = refs[("blend_base", 9)], refs[("blend_mod", 9)]

blend_rows = []
for mode in ("REPLACE", "ADD", "SUBTRACT", "MULTIPLY", "COMBINE"):
    snap = apply_config(current_frame=9, blend=mode, infl_keys=STATIC_KEYS(1.0))
    same, diff = cmp_pose(snap, expected_blend(mode, base9, mod9))
    blend_rows.append({"mode": mode, "match": same, "diff": diff,
                       "pose_digest": pose_digest(snap)})
blend_digests = {r["pose_digest"] for r in blend_rows}
# REPLACE/ADD/SUBTRACT/MULTIPLY 两两不同；COMBINE 在 euler/location 上与 ADD 同式（Blender 文档 default 分支）。
mode_pairwise = {}
s_rows = {r["mode"]: r for r in blend_rows}
for a, b in (("REPLACE", "ADD"), ("ADD", "SUBTRACT"), ("ADD", "MULTIPLY"),
             ("SUBTRACT", "MULTIPLY"), ("REPLACE", "SUBTRACT")):
    mode_pairwise["%s_vs_%s" % (a, b)] = s_rows[a]["pose_digest"] != s_rows[b]["pose_digest"]

# ---------- 2) 影响矩阵 ----------
static_rows = []
for w in (0.0, 0.25, 0.5, 1.0):
    snap = apply_config(current_frame=9, blend="REPLACE", infl_keys=STATIC_KEYS(w))
    same, diff = cmp_pose(snap, expected_influence("REPLACE", base9, mod9, w))
    eff = eff_from_pose(snap, base9, mod9)
    static_rows.append({"weight": w, "match": same, "diff": diff,
                        "effective": None if eff is None else round(eff, 4),
                        "strip_influence": round(float(strip_of("mod_track").influence), 4)})

ramp_rows = []
for f in RAMP_FRAMES:
    snap = apply_config(current_frame=f, blend="REPLACE", blend_in=6.0, blend_out=6.0,
                        infl_keys=STATIC_KEYS(1.0), animated_flag=False)
    eff_expected = max(0.0, min(1.0, min((f - 1.0) / 6.0, (25.0 - f) / 6.0)))
    b_snap, m_snap = refs[("blend_base", f)], refs[("blend_mod", f)]
    same, diff = cmp_pose(snap, expected_influence("REPLACE", b_snap, m_snap, eff_expected))
    ramp_rows.append({"frame": f, "expected_eff": round(eff_expected, 4),
                      "match": same, "diff": diff})

anim_rows = []
anim_props = []
for mode in ("REPLACE", "ADD"):
    for f in ANIM_FRAMES:
        snap = apply_config(current_frame=f, blend=mode, infl_keys=ANIM_KEYS)
        w = curve_influence(ANIM_KEYS, f)
        same, diff = cmp_pose(snap, expected_influence(mode, refs[("blend_base", f)],
                                                       refs[("blend_mod", f)], w))
        anim_rows.append({"mode": mode, "frame": f, "weight": round(w, 4),
                          "match": same, "diff": diff})
        if mode == "ADD":
            anim_props.append({"frame": f, "expected": round(w, 4),
                               "strip_influence": round(float(strip_of("mod_track").influence), 4)})
anim9_add = apply_config(current_frame=9, blend="ADD", infl_keys=ANIM_KEYS)
anim9_add_digest = pose_digest(anim9_add)
static05_add = apply_config(current_frame=9, blend="ADD", infl_keys=STATIC_KEYS(0.5))
static10_add = apply_config(current_frame=9, blend="ADD", infl_keys=STATIC_KEYS(1.0))
anim_effect = {
    "f9_anim_differs_static_0.5": anim9_add_digest != pose_digest(static05_add),
    "f9_anim_differs_static_1.0": anim9_add_digest != pose_digest(static10_add),
    "static_0.5_differs_1.0": pose_digest(static05_add) != pose_digest(static10_add),
}
# 非均匀步长：09→13 与 13→17 不等；13 帧不是线性中点 0.5
anim_curve = {
    "slopes_nonuniform": abs(curve_influence(ANIM_KEYS, 13) - 0.5) > 1e-6,
}
# 标志位语义锁定：
# (a) use_animated_influence=False 时影响曲线被忽略、按 1.0 求值（斜坡仍可用）；
# (b) use_animated_influence=True 时 blend_in/out 斜坡被忽略，权重只取曲线值。
snap_off = apply_config(current_frame=9, blend="REPLACE",
                        infl_keys=STATIC_KEYS(0.25), animated_flag=False)
off_same, off_diff = cmp_pose(snap_off, expected_influence("REPLACE", base9, mod9, 1.0))
snap_both = apply_config(current_frame=4, blend="REPLACE", blend_in=6.0, blend_out=6.0,
                         infl_keys=ANIM_KEYS, animated_flag=True)
w4 = curve_influence(ANIM_KEYS, 4)
both_same, both_diff = cmp_pose(snap_both, expected_influence(
    "REPLACE", refs[("blend_base", 4)], refs[("blend_mod", 4)], w4))
both_ramp_same, _ = cmp_pose(snap_both, expected_influence(
    "REPLACE", refs[("blend_base", 4)], refs[("blend_mod", 4)], 0.5))
flag_semantics = {
    "flag_off_ignores_curve": off_same, "flag_off_diff": off_diff,
    "flag_off_effective": round(eff_from_pose(snap_off, base9, mod9), 4),
    "flag_on_ignores_ramp": both_same, "flag_on_diff": both_diff,
    "flag_on_weight_f4": round(w4, 4),
    "flag_on_differs_ramp_half": not both_ramp_same,
}

# ---------- 3) 求值链矩阵：anim_action_eval 采样 Animated Influence ----------
apply_config(current_frame=9, blend="REPLACE", infl_keys=ANIM_KEYS)
plan = aae.build_action_plan(arm, [bpy.data.actions["blend_mod"]])[0]
timing = plan.get("timing") or {}
plan_info = {
    "in_nla": bool(plan.get("in_nla")),
    "track": plan.get("track"),
    "strip": plan.get("strip"),
    "domain": aae.plan_sampling_domain(plan),
    "timing_blend_type": timing.get("blend_type"),
    "timing_blend_in": timing.get("blend_in"),
    "timing_blend_out": timing.get("blend_out"),
    "timing_use_auto_blend": timing.get("use_auto_blend"),
    "timing_influence": timing.get("influence"),
    "timing_use_animated_influence": timing.get("use_animated_influence"),
}
base_ctx = apply_config(current_frame=9, blend="REPLACE", infl_keys=ANIM_KEYS)
sample_rows = []
with aae.action_evaluation_context(arm, plan) as ctx:
    bound = dict(ctx.bound or {})
    for fr in ctx.samples(step=4):
        sf, af = fr["scene_frame"], fr["action_frame"]
        now = pose_now(CHECK_BONES)
        w = curve_influence(ANIM_KEYS, sf)
        zeros = {"euler": {b: [0.0, 0.0, 0.0] for b in CHECK_BONES},
                 "location": {b: [0.0, 0.0, 0.0] for b in CHECK_BONES}}
        m_snap = refs[("blend_mod", af)]
        expect = expected_influence("REPLACE", zeros,
                                    {"euler": m_snap["euler"], "location": m_snap["location"]}, w)
        same, diff = tolerant_equal(now, expect)
        sample_rows.append({"scene_frame": sf, "action_frame": af,
                            "weight": round(w, 4), "match": same, "diff": diff})
ctx_same, ctx_diff = tolerant_equal(base_ctx, snapshot_all())

# ---------- 4) 审计隔离矩阵 ----------
SCENARIOS = (
    ("default_anim_add_f9", dict(current_frame=9, blend="ADD", infl_keys=ANIM_KEYS), False),
    ("anim_replace_f13", dict(current_frame=13, blend="REPLACE", infl_keys=ANIM_KEYS), False),
    ("static_half_f9", dict(current_frame=9, blend="REPLACE", infl_keys=STATIC_KEYS(0.5)), False),
    ("multiply_f9", dict(current_frame=9, blend="MULTIPLY", infl_keys=STATIC_KEYS(1.0)), False),
    ("ramp_f4", dict(current_frame=4, blend="REPLACE", blend_in=6.0, blend_out=6.0,
                     infl_keys=STATIC_KEYS(1.0), animated_flag=False), False),
    ("exception_multiply_f9", dict(current_frame=9, blend="MULTIPLY",
                                   infl_keys=STATIC_KEYS(1.0)), True),
    ("after_exception_f9", dict(current_frame=9, blend="ADD", infl_keys=ANIM_KEYS), False),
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
        raise RuntimeError("injected nla blend audit failure")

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
        "config": {"frame": current_frame, "blend": cfg.get("blend"),
                   "blend_in": cfg.get("blend_in", 0.0), "blend_out": cfg.get("blend_out", 0.0),
                   "infl_keys": cfg.get("infl_keys")},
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

final_default = apply_config(current_frame=9, blend="ADD", infl_keys=ANIM_KEYS)
final_same, final_diff = tolerant_equal(final_default, anim9_add)

result = {
    "blend_matrix": blend_rows,
    "mode_pairwise_distinct": mode_pairwise,
    "static_influence": static_rows,
    "ramp": ramp_rows,
    "animated_influence": anim_rows,
    "animated_props": anim_props,
    "animated_effect": anim_effect,
    "animated_curve": anim_curve,
    "flag_semantics": flag_semantics,
    "plan_info": plan_info,
    "bound": bound,
    "sampling_rows": sample_rows,
    "context_restored": {"equal": ctx_same, "diff": ctx_diff},
    "audit_rows": audit_rows,
    "default_anim": anim9_add["anim"],
    "final_matches_default": final_same,
    "final_diff": final_diff,
}
(work / "nla_blend_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("NLA_BLEND_PROBE OK", work / "nla_blend_result.json")