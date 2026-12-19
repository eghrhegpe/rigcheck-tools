# -*- coding: utf-8 -*-
"""batch_guard 回归（ADR-009 §二十.72 事故）。纯 dict 层面可测，不需要 bpy。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.gate.batch_guard import diff, frames_look_dead, guard
from rigcheck_util import ensure_utf8_stdio

BASE = {
    "frame": 1, "frame_range": (1, 121), "action": None, "action_slot": None,
    "tracks": [{"name": "idle", "mute": False, "solo": False,
                "strips": [("idle", 0.0, 120.0, "OBCongyu_Rig")]}],
    "pose": {"thigh_fk.L": ([0.0, 0.0, 0.0], [0.924, 0.383, 0.0, 0.0], [1.0, 1.0, 1.0], "QUATERNION")},
    "mods": {"Body": [("ARMATURE", "Congyu_Rig", True)]},
    "rig_visible": (True, True), "mode": "OBJECT",
}


def mutate(**kw):
    d = {k: (v.copy() if isinstance(v, (dict, list)) else v) for k, v in BASE.items()}
    d.update(kw)
    return d


def main():
    ensure_utf8_stdio()

    # 1) 静音轨道被抓（本轮事故原型）
    bad = mutate(tracks=[{"name": "idle", "mute": True, "solo": False,
                          "strips": [("idle", 0.0, 120.0, "OBCongyu_Rig")] }])
    ok, changes = guard(BASE, bad)
    assert not ok and changes[0][0] == "track_mute", changes

    # 2) action 被清空被抓
    ok, changes = guard(mutate(action="walk_cycle"), BASE)
    assert not ok and any(c[0] == "action" for c in changes)

    # 3) pose 被清零被抓，且能报出具体骨（原姿态是 45°，被清成单位四元数）
    pb = mutate(pose={"thigh_fk.L": ([0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0], [1.0, 1.0, 1.0], "QUATERNION")})
    ok, changes = guard(BASE, pb)
    assert not ok and any(c[0] == "pose" and "thigh_fk.L" in c[1] for c in changes)

    # 4) 允许 frame 复位时不算违规
    ok, changes = guard(BASE, mutate(frame=30), allow=("frame",))
    assert ok and changes == []

    # 5) 轨道增删单独归类
    t2 = mutate(tracks=BASE["tracks"] + [{"name": "walk", "mute": False, "solo": False,
                                         "strips": [("walk", 0.0, 60.0, "OBCongyu_Rig")]}])
    assert any(c[0] == "track_added" for c in diff(BASE, t2))

    # 6) 帧位移「恒定」判定：真恒定要报，正常跳动不要报
    assert frames_look_dead({1: 147.3, 15: 147.3, 30: 147.3, 45: 147.3})
    assert not frames_look_dead({1: 209.1, 15: 194.7, 30: 171.2, 45: 177.5})

    print("batch_guard 6/6 通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
