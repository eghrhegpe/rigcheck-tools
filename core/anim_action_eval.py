# -*- coding: utf-8 -*-
"""core/anim_action_eval.py — 动作探针共享的动作执行与逐帧形变测量底座。

统一的不只是代码，而是实验条件：
  - build_action_plan(arm, actions)：解析 Action / NLA Track / Strip / Slot，
    保留同一 Action 的全部 NLA 引用并显式标记歧义；不静默覆盖重复引用。
  - prepare_action(arm, plan)：clear_pose(keep_mode=True) + 按计划静音/绑定 + slot 校验。
  - action_window / iter_action_frames：同一 frame_range 取整、frame_set、depsgraph update。
  - measure_edge_deform(rest_lengths, posed_lengths, gate)：绝对边长增量口径单源，
    返回 max_mm / p95_mm / over_count / worst_edges / delta。

输出策略（摘要 JSON、空间缺陷 JSON、viewer posed_positions）留在各自工具，
本模块不写判词、不落盘、不生成任何报告。
"""
from __future__ import annotations

from collections import defaultdict
import math
import os as _os
import sys as _sys

import numpy as np

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根（core/ 一层，2026-12-20 下沉）

from rigcheck_util import edge_delta_mm  # noqa: E402  （绝对增量口径唯一来源）


def action_window(act, step=1):
    """返回 (帧列表, 起始帧, 结束帧)；frame_range 按整数四舍五入，step 至少为 1。"""
    f0, f1 = (int(round(x)) for x in act.frame_range)
    step = max(1, int(step))
    return list(range(f0, f1 + 1, step)), f0, f1


def slot_matches_arm(slot, arm):
    """Action Slot 是否属于当前 Armature；slot=None 表示无 slot（旧动作/无槽位）。"""
    if slot is None:
        return True
    target = getattr(slot, "target_id", None)
    if target is not None:
        return target == arm
    ident = getattr(slot, "identifier", None)
    if ident:
        return ident == ("OB" + getattr(arm, "name", ""))
    return True


def _strip_timing(strip):
    """NLA Strip 的时间映射事实（不同 strip 可有不同偏移/缩放/循环）。"""
    def _num(name):
        v = getattr(strip, name, None)
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    return {
        "frame_start": _num("frame_start"),
        "frame_end": _num("frame_end"),
        "action_frame_start": _num("action_frame_start"),
        "action_frame_end": _num("action_frame_end"),
        "repeat": _num("repeat"),
        "scale": _num("scale"),
        "extrapolation": getattr(strip, "extrapolation", None),
        "blend_type": getattr(strip, "blend_type", None),
        "blend_in": _num("blend_in"),
        "blend_out": _num("blend_out"),
        "use_auto_blend": bool(getattr(strip, "use_auto_blend", False)),
        "influence": _num("influence"),
        "use_animated_influence": bool(getattr(strip, "use_animated_influence", False)),
        "use_reverse": bool(getattr(strip, "use_reverse", False)),
        "use_animated_time": bool(getattr(strip, "use_animated_time", False)),
        "use_animated_time_cyclic": bool(getattr(strip, "use_animated_time_cyclic", False)),
        "strip_time": _num("strip_time"),
    }


def nla_references(arm):
    """Action 名 → 全部 NLA 引用（track + strip + 静音状态 + 时间映射 + slot 归属）。

    不把 action→track 压成单值 dict：同一个 Action 可以被多条 track/strip 引用，
    压平会静默丢掉其余引用并掩盖歧义。list 顺序即 Blender 集合遍历顺序。
    """
    refs = defaultdict(list)
    ad = getattr(arm, "animation_data", None)
    tracks = list(getattr(ad, "nla_tracks", []) or [])
    for ti, track in enumerate(tracks):
        for si, strip in enumerate(getattr(track, "strips", []) or []):
            act = getattr(strip, "action", None)
            if act is None:
                continue
            slot = getattr(strip, "action_slot", None)
            refs[getattr(act, "name", "")].append({
                "track": getattr(track, "name", ""),
                "track_index": ti,
                "strip": getattr(strip, "name", ""),
                "strip_index": si,
                "track_mute": bool(getattr(track, "mute", False)),
                "strip_mute": bool(getattr(strip, "mute", False)),
                "slot": getattr(slot, "identifier", None) if slot is not None else None,
                "slot_matches_arm": slot_matches_arm(slot, arm),
                "timing": _strip_timing(strip),
            })
    return dict(refs)


def _choose_nla_ref(name, refs):
    """歧义时的确定性选择：优先同名 track，其次第一条未静音引用，最后第一条。"""
    for r in refs:
        if r["track"] == name:
            return r
    for r in refs:
        if not r["track_mute"] and not r["strip_mute"]:
            return r
    return refs[0]


def build_action_plan(arm, actions):
    """把 Action 列表解析为显式绑定计划（保留全部 NLA 引用，重复引用标记 ambiguous）。"""
    refs = nla_references(arm)
    plans = []
    for act in actions:
        name = getattr(act, "name", "")
        rlist = refs.get(name, [])
        if rlist:
            chosen = _choose_nla_ref(name, rlist)
            tracks, seen = [], set()
            for r in rlist:
                key = (r["track"], r["track_index"])
                if key not in seen:
                    seen.add(key)
                    tracks.append(r["track"])
            timings = {repr(sorted(r["timing"].items())) for r in rlist}
            plans.append({
                "action": act, "name": name, "in_nla": True,
                "track": chosen["track"], "track_index": chosen["track_index"],
                "tracks": tracks, "refs": rlist,
                "strip": chosen["strip"], "strip_index": chosen["strip_index"],
                "timing": dict(chosen["timing"]),
                "slot": chosen["slot"],
                "slot_matches_arm": chosen["slot_matches_arm"],
                "ambiguous": len(rlist) > 1,
                "timing_differs": len(timings) > 1,
            })
        else:
            plans.append({
                "action": act, "name": name, "in_nla": False,
                "track": None, "track_index": None,
                "tracks": [], "refs": [], "ambiguous": False,
                "strip": None, "strip_index": None, "timing": None,
                "slot": None, "slot_matches_arm": True, "timing_differs": False,
            })
    return plans


def prepare_action(arm, plan):
    """清姿态并按计划绑定 Action；返回 {'in_nla','track','slot','skip','ambiguous'}。

    兼容直接传 Action：现场构造单 action 计划，避免老调用方另抄一份绑定逻辑。
    NLA 动作：清 current action，只留计划选定 track（按 track_index 定位，避免同名歧义）。
    非 NLA：静音全部 track 后 bind_action 选 slot；有 slots 但无匹配 slot ⇒ skip=True。
    """
    from riglib import bind_action, clear_pose

    if not isinstance(plan, dict):
        plan = build_action_plan(arm, [plan])[0]
    clear_pose(arm, keep_mode=True)
    if getattr(arm, "animation_data", None) is None:
        arm.animation_data_create()
    ad = arm.animation_data
    tracks = list(getattr(ad, "nla_tracks", []) or [])
    if plan.get("in_nla"):
        # Animated Strip Time 由当前 active Action 的 F-Curve 驱动 strip_time；
        # 此时清除 active Action 会让时间曲线停摆。只在普通 NLA 采样时清掉它，
        # 并保留原 slot，保证 Blender 5.x 分层 Action 仍能求值该驱动曲线。
        timing = plan.get("timing") or {}
        keep_driver = bool(timing.get("use_animated_time")) and ad.action is not None
        if not keep_driver:
            ad.action = None
        want_idx = plan.get("track_index")
        want_name = plan.get("track")
        chosen_track = None
        for i, t in enumerate(tracks):
            hit = (i == want_idx) if want_idx is not None else (getattr(t, "name", "") == want_name)
            t.mute = not hit
            if hit:
                chosen_track = t
        # 同一 track 里可能有多个 strip：锁定选定 strip，其余 strip 静音，
        # 避免其它动作/时间偏移的同轨 strip 混入单动作采样。
        want_strip_idx = plan.get("strip_index")
        if chosen_track is not None and want_strip_idx is not None:
            for j, st in enumerate(getattr(chosen_track, "strips", []) or []):
                st.mute = (j != int(want_strip_idx))
        slot_ok = bool(plan.get("slot_matches_arm", True))
        return {"in_nla": True, "track": want_name, "slot": plan.get("slot"),
                "strip": plan.get("strip"), "slot_matches_arm": slot_ok,
                "skip": not slot_ok, "skip_reason": None if slot_ok else "slot_not_for_arm",
                "ambiguous": bool(plan.get("ambiguous")),
                "timing_differs": bool(plan.get("timing_differs")),
                "animated_time_driver_kept": keep_driver}
    for t in tracks:
        t.mute = True
    act = plan["action"]
    _, slot = bind_action(arm, act)
    slots = list(getattr(act, "slots", []) or [])
    return {"in_nla": False, "track": None, "slot": slot,
            "skip": bool(slots) and slot is None,
            "ambiguous": bool(plan.get("ambiguous"))}


SAMPLING_ACTION_LOCAL = "action_local"
SAMPLING_NLA_SCENE = "nla_scene"
SAMPLING_NLA_ANIMATED = "nla_animated_scene"


def plan_sampling_domain(plan):
    """动作计划默认采样域：直接绑定 action-local；NLA 是 scene 帧；
    Strip 启用 Animated Strip Time 时映射不再可解析，采样整个 Strip 场景窗。"""
    t = (plan or {}).get("timing") or {}
    if plan and plan.get("in_nla") and t.get("use_animated_time"):
        return SAMPLING_NLA_ANIMATED
    return SAMPLING_NLA_SCENE if (plan and plan.get("in_nla") and t) else SAMPLING_ACTION_LOCAL


def strip_cycle_count(plan):
    """NLA Strip 的整数重复周期数（至少 1）；用于 repeat / repeat+scale 验证。"""
    t = (plan or {}).get("timing") or {}
    try:
        rep = float(t.get("repeat") or 1.0)
    except (TypeError, ValueError):
        rep = 1.0
    return max(1, int(rep + 1e-6))


def scene_frame_for_action(plan, action_frame, domain=None, cycle=0):
    """把 Action 本地帧映射到实际 Blender scene 帧（偏移/缩放/反向/重复周期）。"""
    domain = domain or plan_sampling_domain(plan)
    if domain == SAMPLING_NLA_ANIMATED:
        raise ValueError("Animated Strip Time 的 Scene→Action 映射由曲线驱动，不能解析反推")
    if domain == SAMPLING_ACTION_LOCAL or not plan or not plan.get("in_nla"):
        return float(action_frame)
    t = plan.get("timing") or {}
    fs, fe = t.get("frame_start"), t.get("frame_end")
    afs, afe = t.get("action_frame_start"), t.get("action_frame_end")
    scale = t.get("scale")
    if fs is None or afs is None:
        return float(action_frame)
    if scale is None or float(scale) <= 0:
        if fe is not None and afe is not None and abs(float(afe) - float(afs)) > 1e-9:
            scale = (float(fe) - float(fs)) / (float(afe) - float(afs))
        else:
            scale = 1.0
    scale = float(scale)
    cycle = int(cycle)
    if cycle < 0:
        raise ValueError("cycle 不能为负")
    cycle_len = abs(float(afe) - float(afs)) * scale if (afe is not None) else 0.0
    cycles = strip_cycle_count(plan)
    # 重复播放时，非末周期的末帧与下一周期首帧重合，Blender 在边界取下一周期首帧
    if (cycle < cycles - 1 and not t.get("use_reverse") and afe is not None
            and abs(float(action_frame) - float(afe)) < 1e-9):
        cycle, action_frame = cycle + 1, afs
    offset = float(fs) + cycle * cycle_len
    if t.get("use_reverse") and afe is not None:
        return offset + (float(afe) - float(action_frame)) * scale
    return offset + (float(action_frame) - float(afs)) * scale


def plan_sampling_window(plan, step=1, domain=None):
    """返回 (scene_frames, action_frames, domain)；NLA 只采落在 Strip 活跃窗内的帧。

    Animated Strip Time 无法从 Action 本地帧解析反推，直接遍历 Strip 场景窗，
    action_frames 记为 None（真实执行语义优先，不伪装成已知本地帧号）。
    """
    act = plan["action"]
    domain = domain or plan_sampling_domain(plan)
    t = plan.get("timing") or {}
    if domain == SAMPLING_NLA_ANIMATED:
        fs, fe = t.get("frame_start"), t.get("frame_end")
        if fs is None or fe is None:
            return [], [], domain
        step = max(1, int(step))
        sf = list(range(int(math.ceil(float(fs))), int(math.floor(float(fe))) + 1, step))
        return sf, [None] * len(sf), domain
    local_frames, _, _ = action_window(act, step)
    if domain == SAMPLING_ACTION_LOCAL:
        return list(local_frames), list(local_frames), domain
    fs, fe = t.get("frame_start"), t.get("frame_end")
    afs, afe = t.get("action_frame_start"), t.get("action_frame_end")
    scene_frames, action_frames = [], []
    cycles = strip_cycle_count(plan)
    for af in local_frames:
        if afs is not None and afe is not None:
            if float(af) < float(afs) - 1e-6 or float(af) > float(afe) + 1e-6:
                continue
        # repeat>1：端点 af==afe 放到末周期采样，避免落在中间周期边界被折叠成下一周期首帧
        cyc = (cycles - 1) if (cycles > 1 and afe is not None
                               and abs(float(af) - float(afe)) < 1e-9) else 0
        sf = scene_frame_for_action(plan, af, domain=domain, cycle=cyc)
        if fs is not None and sf < float(fs) - 1e-6:
            continue
        if fe is not None and sf > float(fe) + 1e-6:
            continue
        scene_frames.append(int(round(sf)))
        action_frames.append(int(af))
    return scene_frames, action_frames, domain


def iter_plan_frames(plan, step=1, domain=None):
    """产出计划采样帧记录（scene_frame / action_frame / domain）。

    注意：本函数**不修改场景帧**，调用方在消费时显式 set_frame(scene_frame)。
    这样 `list(iter_plan_frames(...))` 只拿窗口、不会把场景提前推到最后一帧；
    此前生成器内部 set_frame 被 list() 提前耗尽，导致逐帧测量全落在末帧。
    """
    scene_frames, action_frames, domain = plan_sampling_window(plan, step=step, domain=domain)
    for sf, af in zip(scene_frames, action_frames):
        yield {"scene_frame": int(sf),
               "action_frame": None if af is None else int(af),
               "domain": domain}


def set_frame(frame):
    """统一把场景切到指定帧并刷 depsgraph（Blender 5.2 后台 frame_set 不会自动刷）。

    支持浮点帧（子帧采样）：整数部分 + subframe 传给 Blender，不静默取整。
    """
    import bpy
    val = float(frame)
    whole = int(math.floor(val))
    sub = val - whole
    bpy.context.scene.frame_set(whole, subframe=sub)
    bpy.context.view_layer.update()


class ActionEvaluationContext:
    """动作求值上下文：进入时 prepare_action，退出时恢复 Action/slot/NLA/帧/姿态。

    不缓存逐帧几何，只负责生命周期；使用方显式 set_frame 并逐帧求值。
    """

    def __init__(self, arm, plan):
        self.arm = arm
        self.plan = plan
        self.bound = None
        self._saved = None
        self._bpy = None

    def __enter__(self):
        import bpy
        self._bpy = bpy
        arm = self.arm
        ad = getattr(arm, "animation_data", None)
        scene = bpy.context.scene
        tracks = []
        if ad is not None:
            for t in getattr(ad, "nla_tracks", []) or []:
                tracks.append((t, bool(getattr(t, "mute", False)),
                               [(st, bool(getattr(st, "mute", False)))
                                for st in getattr(t, "strips", []) or []]))
            prev = {"action": ad.action, "slot": getattr(ad, "action_slot", None),
                    "use_nla": bool(getattr(ad, "use_nla", True))}
        else:
            prev = {"action": None, "slot": None, "use_nla": None}
        pose = [(pb, pb.matrix_basis.copy()) for pb in getattr(arm, "pose", None).bones] if getattr(arm, "pose", None) else []
        self._saved = {
            "prev": prev, "tracks": tracks, "pose": pose,
            "frame": float(getattr(scene, "frame_current", 1.0))
                     + float(getattr(scene, "frame_subframe", 0.0)),
        }
        self.bound = prepare_action(arm, self.plan)
        return self

    def set_frame(self, frame):
        set_frame(frame)
        # Animated Strip Time：strip_time 曲线同帧更新后，NLA 求值仍可能沿用上一帧
        # 缓存的 strip_time；同一帧再 frame_set 一次强制依赖图重算（Blender 5.2 实测）。
        if self.plan and plan_sampling_domain(self.plan) == SAMPLING_NLA_ANIMATED:
            set_frame(frame)

    def samples(self, step=1, domain=None):
        for fr in iter_plan_frames(self.plan, step=step, domain=domain):
            self.set_frame(fr["scene_frame"])
            yield fr

    def __exit__(self, exc_type, exc, tb):
        saved = self._saved or {}
        bpy = self._bpy
        arm = self.arm
        ad = getattr(arm, "animation_data", None)
        if ad is not None:
            prev = saved.get("prev") or {}
            try:
                ad.action = prev.get("action")
            except Exception:
                pass
            try:
                ad.action_slot = prev.get("slot")
            except Exception:
                pass
            if prev.get("use_nla") is not None:
                try:
                    ad.use_nla = bool(prev.get("use_nla"))
                except Exception:
                    pass
        for t, t_mute, strips in saved.get("tracks", []):
            try:
                t.mute = t_mute
            except Exception:
                pass
            for st, s_mute in strips:
                try:
                    st.mute = s_mute
                except Exception:
                    pass
        if bpy is not None:
            fr = float(saved.get("frame", bpy.context.scene.frame_current))
            whole = int(math.floor(fr))
            sub = fr - whole
            try:
                bpy.context.scene.frame_set(whole, subframe=sub)
            except Exception:
                bpy.context.scene.frame_set(whole, subframe=0.0)
            for pb, mat in saved.get("pose", []):
                try:
                    pb.matrix_basis = mat.copy()
                except Exception:
                    pass
            bpy.context.view_layer.update()
        return False


def action_evaluation_context(arm, plan):
    """with action_evaluation_context(arm, plan) as ctx: ... 退出自动恢复场景状态。"""
    return ActionEvaluationContext(arm, plan)


def iter_action_frames(act, step=1, frames=None):
    """逐帧切帧并刷新依赖图；frames 可传 action_window 的结果避免重复取整。"""
    if frames is None:
        frames, _, _ = action_window(act, step)
    for f in frames:
        set_frame(f)
        yield int(f)


def _edge_length_arrays(rest_lengths, posed_lengths):
    rest = np.asarray(rest_lengths, dtype=np.float64)
    posed = np.asarray(posed_lengths, dtype=np.float64)
    if rest.shape != posed.shape:
        raise ValueError(f"rest/posed 边长形状不一致: {rest.shape} vs {posed.shape}")
    return rest, posed


def edge_length_ratio(rest_lengths, posed_lengths):
    """统一边长比口径：posed / rest（相对拉伸判据的原始事实，零边保护为 1.0）。"""
    rest, posed = _edge_length_arrays(rest_lengths, posed_lengths)
    out = np.ones_like(posed, dtype=np.float64)
    np.divide(posed, rest, out=out, where=rest > 0)
    return out


def measure_edge_metrics(rest_lengths, posed_lengths, gate=None, top_n=0):
    """统一几何原始测量事实（不判定、不套阈值策略）。

    同时返回绝对毫米增量与双向边长比，以及 p95/p99/max/超线边集合；
    clip_suite / probe / defect_export 各自只消费自己需要的指标与判定策略。
    """
    rest, posed = _edge_length_arrays(rest_lengths, posed_lengths)
    delta = np.asarray(edge_delta_mm(posed, rest), dtype=np.float64)
    ratio = edge_length_ratio(rest, posed)
    if delta.size == 0:
        return {
            "edge_count": 0,
            "delta": delta, "delta_mm": delta, "ratio": ratio,
            "max_mm": 0.0, "p95_mm": 0.0,
            "p99_ratio": 1.0, "max_ratio": 1.0,
            "over_count": 0, "over_indices": np.empty(0, dtype=np.int64),
            "worst_edges": [], "gate": gate,
        }
    if gate is None:
        over_idx = np.empty(0, dtype=np.int64)
    else:
        over_idx = np.nonzero(delta > float(gate))[0]
    worst_edges = []
    if top_n and len(over_idx):
        order = over_idx[np.argsort(-delta[over_idx])][:max(0, int(top_n))]
        worst_edges = [(int(i), float(delta[i])) for i in order]
    return {
        "edge_count": int(delta.size),
        "delta": delta, "delta_mm": delta, "ratio": ratio,
        "max_mm": float(delta.max()),
        "p95_mm": float(np.percentile(delta, 95)),
        "p99_ratio": float(np.percentile(ratio, 99)),
        "max_ratio": float(ratio.max()),
        "over_count": int(len(over_idx)),
        "over_indices": over_idx,
        "worst_edges": worst_edges,
        "gate": gate,
    }


def measure_edge_deform(rest_lengths, posed_lengths, gate, top_n=0):
    """绝对边长增量（mm）口径的兼容包装：策略 gate 与 raw facts 分离。"""
    metrics = measure_edge_metrics(rest_lengths, posed_lengths, gate=gate, top_n=top_n)
    return {
        "max_mm": metrics["max_mm"], "p95_mm": metrics["p95_mm"],
        "over_count": metrics["over_count"],
        "over_indices": metrics["over_indices"],
        "worst_edges": metrics["worst_edges"],
        "delta": metrics["delta"],
    }
