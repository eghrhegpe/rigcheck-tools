# -*- coding: utf-8 -*-
"""core.parts.arm 部位语义单测：骨链定义、认领区域、链内权重分段与允许骨集。

不需要 bpy/bmesh：Arm.bones/claim/weight/allowed 都是纯 ctx 计算。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.parts.arm import Arm


class _P:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class _Ref:
    y_arm_max = 0.4
    z_hip = 0.5
    H = 1.0


def _ramp(t, a, b):
    return max(0.0, min(1.0, (t - a) / (b - a)))


def _ctx(co=()):
    return {"ref": _Ref(), "n": len(co), "co": list(co), "ramp": _ramp}


def _approx(got, want, tol=1e-9):
    return abs(got - want) <= tol


def t_bones_four_per_side_and_chain_parents():
    arm = Arm()
    bones = arm.bones(_ctx())
    assert [b[0] for b in bones] == [
        "DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L",
        "DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R",
    ]
    y = _Ref.y_arm_max
    z = _Ref.z_hip + 0.30 * _Ref.H
    sh_t = arm.SH_T
    exp_ys = [0.07, sh_t, 0.67, 0.845, 1.0]
    for side, sg in (("L", 1), ("R", -1)):
        side_bones = [b for b in bones if b[0].endswith("." + side)]
        assert len(side_bones) == 4
        assert side_bones[0][1] == (0, exp_ys[0] * sg * y, z)
        assert side_bones[0][2] == (0, sh_t * sg * y, z)
        assert side_bones[0][3] == "DEF-chest"
        for i, nm in enumerate(("upper_arm", "forearm", "hand"), start=1):
            prev = ("shoulder", "upper_arm", "forearm")[i - 1]
            assert side_bones[i][1] == (0, exp_ys[i] * sg * y, z), nm
            assert side_bones[i][2] == (0, exp_ys[i + 1] * sg * y, z), nm
            assert side_bones[i][3] == f"DEF-{prev}.{side}", nm


def t_claim_lateral_band_and_taken_respected():
    arm = Arm()
    co = [
        _P(0.0, 0.09, 0.80),    # 左臂带内 → armL
        _P(0.0, -0.09, 0.80),   # 右臂带内 → armR
        _P(0.0, 0.05, 0.80),    # |y| 低于 0.20*y_arm_max=0.08 → 不认领
        _P(0.0, 0.09, 0.69),    # 低于 z_hip+0.20*H=0.70 → 不认领
        _P(0.0, 0.09, 0.91),    # 高于 z_hip+0.40*H=0.90 → 不认领
        _P(0.3, 0.20, 0.80),    # 左侧带内（x 不参与判据）→ armL
    ]
    got = arm.claim(_ctx(co), taken={0, 5})
    assert got == {1: "armR"}, got
    got2 = arm.claim(_ctx(co), taken=set())
    assert got2 == {0: "armL", 1: "armR", 5: "armL"}, got2


def _do_weight(arm, pt, side, armpit=None):
    if armpit is not None:
        arm.ARMPIT = armpit
    co = [pt]
    ctx = _ctx(co)
    acc = {}

    def W(bone, i, w):
        assert i == 0
        acc[bone] = acc.get(bone, 0.0) + w

    arm.weight(ctx, 0, side, W)
    return acc


def t_weight_ramp_thresholds():
    arm = Arm()
    arm.ARMPIT = 0.0
    ymax = _Ref.y_arm_max
    e0 = (arm.ELB - arm.SPAN / 2) / ymax
    e1 = (arm.ELB + arm.SPAN / 2) / ymax
    assert e0 < e1

    def at_t(t, z=0.60):
        return _do_weight(arm, _P(0.0, t * ymax, z), "L")

    # t<0.24：肩→胸渐变，低于 0.20 完全给胸
    w = at_t(0.10)
    assert set(w) == {"DEF-chest"} and _approx(w["DEF-chest"], 1.0), w
    w = at_t(0.22)
    k = _ramp(0.22, 0.20, 0.24)
    assert set(w) == {"DEF-shoulder.L", "DEF-chest"}
    assert _approx(w["DEF-shoulder.L"], k) and _approx(w["DEF-chest"], 1.0 - k), w
    # 0.24..0.30：上臂→肩渐变
    w = at_t(0.27)
    k = _ramp(0.27, 0.24, 0.30)
    assert _approx(w["DEF-upper_arm.L"], k) and _approx(w["DEF-shoulder.L"], 1.0 - k), w
    # 0.30..e0：整段上臂
    w = at_t(0.50)
    assert w == {"DEF-upper_arm.L": 1.0}, w
    # 肘渐变带：upper→forearm 线性
    tm = (e0 + e1) / 2
    w = at_t(tm)
    k = _ramp(tm, e0, e1)
    assert _approx(w["DEF-upper_arm.L"], 1.0 - k) and _approx(w["DEF-forearm.L"], k), w
    # e1..0.833：整段前臂
    w = at_t(0.80)
    assert w == {"DEF-forearm.L": 1.0}, w
    # 0.833..0.852：腕渐变 forearm→hand
    w = at_t(0.84)
    k = _ramp(0.84, 0.833, 0.852)
    assert _approx(w["DEF-hand.L"], k) and _approx(w["DEF-forearm.L"], 1.0 - k), w
    # >=0.852：整段手
    w = at_t(0.90)
    assert w == {"DEF-hand.L": 1.0}, w
    # 右臂侧别后缀
    w = _do_weight(arm, _P(0.0, -0.5 * ymax, 0.60), "R")
    assert w == {"DEF-upper_arm.R": 1.0}, w


def t_weight_flap_override_forces_shoulder_dominant():
    arm = Arm()
    arm.ARMPIT = 0.0
    ymax = _Ref.y_arm_max
    # t=0.35(>=0.30), |y|=0.14<0.16, z=0.80>FLAPZ(0.795) → 肩顶翘边压回 shoulder
    w = _do_weight(arm, _P(0.0, 0.14, 0.80), "L")
    assert _approx(w["DEF-shoulder.L"], 0.75) and _approx(w["DEF-upper_arm.L"], 0.25), w
    # 同样 t 但 z 在 FLAPZ 下 → 不触发，维持整段上臂
    w2 = _do_weight(arm, _P(0.0, 0.35 * ymax, 0.60), "L")
    assert w2 == {"DEF-upper_arm.L": 1.0}, w2


def t_weight_armpit_gives_share_to_chest():
    arm = Arm()
    arm.ARMPIT = 1.0
    ymax = _Ref.y_arm_max
    zarm = _Ref.z_hip + 0.355 * _Ref.H
    # t=0.10，z=0.80 < zarm=0.855：原本 chest=1，扣 c 后仍 total=1
    w = _do_weight(arm, _P(0.0, 0.10 * ymax, 0.80), "L")
    assert set(w) == {"DEF-chest", "DEF-shoulder.L"} or set(w) == {"DEF-chest"}
    assert _approx(sum(w.values()), 1.0), w
    # t=0.25：基础 upper=1/6, shoulder=5/6；腋下再切 c 给 chest
    w = _do_weight(arm, _P(0.0, 0.25 * ymax, 0.80), "L")
    c = 0.65 * 1.0 * (1.0 - _ramp(0.25, 0.22, 0.34))
    base_u = _ramp(0.25, 0.24, 0.30)
    base_s = 1.0 - base_u
    assert _approx(w["DEF-chest"], c), w
    assert _approx(w["DEF-upper_arm.L"], base_u * (1 - c)), w
    assert _approx(w["DEF-shoulder.L"], base_s * (1 - c)), w
    assert _approx(sum(w.values()), 1.0), w
    # z >= zarm 不触发腋下补偿
    w_hi = _do_weight(arm, _P(0.0, 0.25 * ymax, zarm + 0.01), "L")
    assert "DEF-chest" not in w_hi, w_hi
    assert _approx(w_hi["DEF-upper_arm.L"], base_u) and _approx(w_hi["DEF-shoulder.L"], base_s), w_hi


def t_allowed_set():
    arm = Arm()
    assert arm.allowed(_ctx()) == {
        "DEF-chest",
        "DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L",
        "DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R",
    }


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))