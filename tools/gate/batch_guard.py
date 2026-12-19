# -*- coding: utf-8 -*-
"""批量写的前后守门：别把「不该动的状态」顺手存进去（ADR-009 §二十.72/.75）。

起因是实打实的事故：批量归一化 21 件时，脚本为了冻结姿态静音了 NLA、清空了 active
action，然后**原样save**——5 件动画件被存成了静音。事后靠对着 `.work` 中间件比对才
找回来。`regen_guard` 只守「重生成」，守不住「自己写的批量脚本」。

用法：
    old = snapshot(rig, meshes)          # 动手之前
    ... 批量写权重 / 归一化 / 砍影响数 ...
    new = snapshot(rig, meshes)
    ok, changes = guard(old, new, allow=("frame",))
    assert ok, changes
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

POSE_EPS = 1e-5


def _round(v):
    return [round(x, 6) for x in v]


def snapshot(rig, meshes=(), scene=None):
    """快照「不该动」的场景与动画状态。meshes 用来记录 modifier 绑定与可见性。"""
    import bpy

    scene = scene or bpy.context.scene
    ad = rig.animation_data
    tracks = []
    for t in (ad.nla_tracks if ad else []):
        tracks.append({
            "name": t.name,
            "mute": bool(t.mute),
            "solo": bool(getattr(t, "is_solo", False)),
            "strips": [(s.action.name if s.action else None, round(s.frame_start, 3),
                        round(s.frame_end, 3), _slot_id(s)) for s in t.strips],
        })
    pose = {}
    for pb in rig.pose.bones:
        pose[pb.name] = (_round(pb.location), _round(pb.rotation_quaternion),
                         _round(pb.scale), pb.rotation_mode)
    mods = {}
    for m in meshes:
        mods[m.name] = [(x.type, x.object.name if getattr(x, "object", None) else None,
                         x.show_viewport) for x in m.modifiers]
    return {
        "frame": int(scene.frame_current),
        "frame_range": (int(scene.frame_start), int(scene.frame_end)),
        "action": ad.action.name if (ad and ad.action) else None,
        "action_slot": _slot_id(ad) if ad else None,
        "tracks": tracks,
        "pose": pose,
        "mods": mods,
        "rig_visible": (not rig.hide_viewport, not rig.hide_get()),
        "mode": getattr(rig, "mode", "OBJECT"),
    }


def _slot_id(owner):
    slot = getattr(owner, "action_slot", None)
    return slot.identifier if slot is not None else None


def diff(old, new):
    """返回差异列表，每项 (类别, 细节)。类别名就是 guard 的放行键。"""
    out = []
    if old["frame"] != new["frame"]:
        out.append(("frame", (old["frame"], new["frame"])))
    if old["frame_range"] != new["frame_range"]:
        out.append(("frame_range", (old["frame_range"], new["frame_range"])))
    if old["action"] != new["action"] or old["action_slot"] != new["action_slot"]:
        out.append(("action", (old["action"], old["action_slot"],
                               new["action"], new["action_slot"])))
    if old["rig_visible"] != new["rig_visible"]:
        out.append(("visibility", (old["rig_visible"], new["rig_visible"])))
    old_t = {t["name"]: t for t in old["tracks"]}
    new_t = {t["name"]: t for t in new["tracks"]}
    for name in old_t.keys() - new_t.keys():
        out.append(("track_removed", name))
    for name in new_t.keys() - old_t.keys():
        out.append(("track_added", name))
    for name in old_t.keys() & new_t.keys():
        a, b = old_t[name], new_t[name]
        if a["mute"] != b["mute"]:
            out.append(("track_mute", (name, a["mute"], b["mute"])))
        if a["solo"] != b["solo"]:
            out.append(("track_solo", (name, a["solo"], b["solo"])))
        if a["strips"] != b["strips"]:
            out.append(("track_strip", (name, a["strips"], b["strips"])))
    changed = [n for n in old["pose"] if old["pose"][n] != new["pose"].get(n)]
    if changed:
        out.append(("pose", changed))
    for name, a in old["mods"].items():
        if a != new["mods"].get(name):
            out.append(("modifier", (name, a, new["mods"].get(name))))
    return out


def guard(old, new, allow=()):
    """allow 里的类别视为允许变动（例如批量归一化允许 frame 被复位）。"""
    allow = set(allow)
    bad = [c for c in diff(old, new) if c[0] not in allow]
    return (not bad), bad


def frames_move(rig, meshes, frames=(1, 15, 30, 45), euler="XYZ"):
    """帧位移探针：**必须**两次 frame_set 再取 depsgraph。

    只设一次帧就取样，会读到上一次求值的结果，表现为「所有帧位移恒定」——本轮就被
    这个假象吓过一次（以为是动画死了，其实只是取样时点）。返回值 {帧: 最大位移mm}。
    """
    import bpy
    import math

    scene = bpy.context.scene
    out = {}
    for f in frames:
        scene.frame_set(f)
        scene.frame_set(f)          # 第二次才刷新
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        mx = 0.0
        for m in meshes:
            ev = m.evaluated_get(dg)
            me = ev.to_mesh()
            for i, v in enumerate(me.vertices):
                mx = max(mx, (v.co - m.data.vertices[i].co).length * 1000.0)
            ev.to_mesh_clear()
        out[f] = round(mx, 1)
    return out


def frames_look_dead(disp, tol=0.2):
    """所有帧位移几乎相同 → 判「动画没生效」，先怀疑取样/静音而不是动画本身。"""
    vals = list(disp.values())
    if not vals:
        return True
    return (max(vals) - min(vals)) <= tol
