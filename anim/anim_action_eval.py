# -*- coding: utf-8 -*-
"""anim_action_eval.py — 动作探针共享的动作执行与逐帧形变测量底座。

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
import os as _os
import sys as _sys

import numpy as np

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from rigcheck_util import edge_delta_mm  # noqa: E402  （绝对增量口径唯一来源）


def action_window(act, step=1):
    """返回 (帧列表, 起始帧, 结束帧)；frame_range 按整数四舍五入，step 至少为 1。"""
    f0, f1 = (int(round(x)) for x in act.frame_range)
    step = max(1, int(step))
    return list(range(f0, f1 + 1, step)), f0, f1


def nla_references(arm):
    """Action 名 → 全部 NLA 引用（track + strip + 静音状态）。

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
            plans.append({
                "action": act, "name": name, "in_nla": True,
                "track": chosen["track"], "track_index": chosen["track_index"],
                "tracks": tracks, "refs": rlist,
                "ambiguous": len(rlist) > 1,
            })
        else:
            plans.append({
                "action": act, "name": name, "in_nla": False,
                "track": None, "track_index": None,
                "tracks": [], "refs": [], "ambiguous": False,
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
        ad.action = None
        want_idx = plan.get("track_index")
        want_name = plan.get("track")
        for i, t in enumerate(tracks):
            if want_idx is not None:
                t.mute = (i != want_idx)
            else:
                t.mute = (getattr(t, "name", "") != want_name)
        return {"in_nla": True, "track": want_name, "slot": None,
                "skip": False, "ambiguous": bool(plan.get("ambiguous"))}
    for t in tracks:
        t.mute = True
    act = plan["action"]
    _, slot = bind_action(arm, act)
    slots = list(getattr(act, "slots", []) or [])
    return {"in_nla": False, "track": None, "slot": slot,
            "skip": bool(slots) and slot is None,
            "ambiguous": bool(plan.get("ambiguous"))}


def set_frame(frame):
    """统一把场景切到指定帧并刷 depsgraph（Blender 5.2 后台 frame_set 不会自动刷）。"""
    import bpy
    bpy.context.scene.frame_set(int(frame))
    bpy.context.view_layer.update()


def iter_action_frames(act, step=1, frames=None):
    """逐帧切帧并刷新依赖图；frames 可传 action_window 的结果避免重复取整。"""
    if frames is None:
        frames, _, _ = action_window(act, step)
    for f in frames:
        set_frame(f)
        yield int(f)


def edge_length_ratio(rest_lengths, posed_lengths):
    """统一边长比口径：posed / rest（用于 clip_suite 的相对拉伸 p99/smax 判据）。

    与 measure_edge_deform 共用同一份 rest/posed 形状校验；不改变 mm gate 口径。
    """
    rest = np.asarray(rest_lengths, dtype=np.float64)
    posed = np.asarray(posed_lengths, dtype=np.float64)
    if rest.shape != posed.shape:
        raise ValueError(f"rest/posed 边长形状不一致: {rest.shape} vs {posed.shape}")
    return posed / rest


def measure_edge_deform(rest_lengths, posed_lengths, gate, top_n=0):
    """统一形变度量：绝对边长增量（mm）→ max / p95 / 超线数 / 最坏边。

    入参为同一批边的 rest/posed 长度数组；返回 dict 中 `delta` 保留全量绝对增量，
    供逐边跨帧最大、骨归因、空间证据等消费端复用，不改变各工具输出目标。
    """
    rest = np.asarray(rest_lengths, dtype=np.float64)
    posed = np.asarray(posed_lengths, dtype=np.float64)
    if rest.shape != posed.shape:
        raise ValueError(f"rest/posed 边长形状不一致: {rest.shape} vs {posed.shape}")
    delta = np.asarray(edge_delta_mm(posed, rest), dtype=np.float64)
    if delta.size == 0:
        return {"max_mm": 0.0, "p95_mm": 0.0, "over_count": 0,
                "over_indices": np.empty(0, dtype=np.int64),
                "worst_edges": [], "delta": delta}
    over_idx = np.nonzero(delta > float(gate))[0]
    worst_edges = []
    if top_n and len(over_idx):
        order = over_idx[np.argsort(-delta[over_idx])][:max(0, int(top_n))]
        worst_edges = [(int(i), float(delta[i])) for i in order]
    return {
        "max_mm": float(delta.max()),
        "p95_mm": float(np.percentile(delta, 95)),
        "over_count": int(len(over_idx)),
        "over_indices": over_idx,
        "worst_edges": worst_edges,
        "delta": delta,
    }
