# -*- coding: utf-8 -*-
"""core 姿态原语回归：纯假对象，系统 python 直接跑。

覆盖两处下沉后的单一实现与兼容转发：
- core.pose_util：约束静音账本（pose.pose_util 仅转发）
- core.fk_control：IK/FK 开关读写与回滚（rig.rig_health 仅转发）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import fk_control, pose_util
from pose import pose_util as pose_util_compat
from tools.rig import rig_health


class _Constraint:
    def __init__(self, mute):
        self.mute = mute


class _PoseBone:
    def __init__(self, name, mutes=(), props=None):
        self.name = name
        self.constraints = [_Constraint(m) for m in mutes]
        self._props = dict(props or {})

    def keys(self):
        return list(self._props.keys())

    def __getitem__(self, key):
        return self._props[key]

    def __setitem__(self, key, value):
        self._props[key] = value


class _Rig:
    def __init__(self):
        self._props = {"IK_FK": 1.0, "rig_id": "x"}
        self.pose = type("Pose", (), {})()
        self.pose.bones = [
            _PoseBone("thigh_ik.L", props={"IK_FK.L": 0.0, "FK_IK.R": 1.0}),
            _PoseBone("hand.L", props={"IKFK": 0.5, "unrelated": 2.0}),
        ]

    def keys(self):
        return list(self._props.keys())

    def __getitem__(self, key):
        return self._props[key]

    def __setitem__(self, key, value):
        self._props[key] = value


def main():
    # 1) 兼容转发必须指向同一批函数，而不是再抄一份实现
    assert pose_util_compat.mute is pose_util.mute
    assert pose_util_compat.unmute_all is pose_util.unmute_all
    assert rig_health.force_ik is fk_control.force_ik
    assert rig_health.is_fk_prop is fk_control.is_fk_prop

    # 2) pose_util 静音账本：记账、幂等、还原
    pb = _PoseBone("DEF-a", mutes=(False, True))
    assert pose_util.mute(pb) == 2 and all(c.mute for c in pb.constraints)
    assert pose_util.muted_bones() == ["DEF-a"]
    assert pose_util.mute(pb) == 2 and pose_util.muted_bones() == ["DEF-a"]
    assert pose_util.unmute_all() == 2
    assert [c.mute for c in pb.constraints] == [False, True]
    assert pose_util.unmute_all() == 0 and pose_util.muted_bones() == []

    # 3) IK/FK 开关识别与读写回滚
    assert fk_control.is_fk_prop("IK_FK") and fk_control.is_fk_prop("ikfk.l")
    assert not fk_control.is_fk_prop("FK") and not fk_control.is_fk_prop("IK_FK_thigh")
    rig = _Rig()
    switches = dict(((o, p), v) for o, p, v in fk_control.find_fk_switches(rig))
    assert switches == {
        ("<rig>", "IK_FK"): 1.0,
        ("thigh_ik.L", "IK_FK.L"): 0.0,
        ("thigh_ik.L", "FK_IK.R"): 1.0,
        ("hand.L", "IKFK"): 0.5,
    }, switches

    tokens = fk_control.force_ik(rig)
    assert all(v == 0.0 for _, _, v in fk_control.find_fk_switches(rig))
    assert len(tokens) == 3
    fk_control.restore_fk(rig, tokens)
    assert dict(((o, p), v) for o, p, v in fk_control.find_fk_switches(rig)) == switches

    tokens = fk_control.force_fk(rig)
    assert all(v == 1.0 for _, _, v in fk_control.find_fk_switches(rig))
    assert len(tokens) == 2
    fk_control.restore_fk(rig, tokens)
    assert dict(((o, p), v) for o, p, v in fk_control.find_fk_switches(rig)) == switches

    print("core pose primitives OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())