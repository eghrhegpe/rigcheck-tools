# -*- coding: utf-8 -*-
"""Experiment A：足部接触约束纯逻辑 TDD。"""
import copy
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.contact_solver import (target_ground_correction, solve_root_offset,
                                 solve_contact_plan, smooth_offsets)  # noqa: E402


def test_contact_target_correction_zeroes_signed_error():
    tgt = (0.05, 0.02, 0.062)
    adj, dz = target_ground_correction(tgt, sole_z=-0.0024)
    assert abs(dz - 0.0024) < 1e-12
    assert abs(adj[2] - (tgt[2] + 0.0024)) < 1e-12
    adj2, dz2 = target_ground_correction(tgt, sole_z=0.001)
    assert abs(dz2 + 0.001) < 1e-12
    # 修正量受 max_correction 保护
    adj3, dz3 = target_ground_correction(tgt, sole_z=-0.1, max_correction=0.01)
    assert abs(dz3 - 0.01) < 1e-12


def test_contact_solver_preserves_bone_lengths():
    contacts = [{"side": "L", "target": (0.05, 0.0, 0.062), "hip_xy": (0.05, 0.0),
                 "leg_length": 0.3128, "sole_z": -0.0024}]
    before = copy.deepcopy(contacts)
    plan = solve_contact_plan(hip_z=0.36, contacts=contacts)
    assert contacts == before, "求解器不得改写输入/骨长"
    assert plan["targets"]["L"][2] == 0.062 + 0.0024
    assert plan["contact_corrections"]["L"] == 0.0024


def test_contact_solver_no_ground_penetration_after_plan():
    contacts = [
        {"side": "L", "target": (0.05, 0.0, 0.062), "hip_xy": (0.05, 0.0),
         "leg_length": 0.3128, "sole_z": -0.0024},
        {"side": "R", "target": (-0.05, 0.0, 0.062), "hip_xy": (-0.05, 0.0),
         "leg_length": 0.3128, "sole_z": 0.0012},
    ]
    plan = solve_contact_plan(hip_z=0.36, contacts=contacts)
    for s, err in (("L", -0.0024), ("R", 0.0012)):
        new_z = plan["targets"][s][2]
        # 目标修正量 = -err；脚底到目标平面后的残差为 0
        assert abs((err + (new_z - 0.062))) < 1e-12
    assert "L" not in plan["unreachable"] and "R" not in plan["unreachable"]


def test_contact_solver_root_offset_reachability_and_clamp():
    # 髋过高导致目标超可达：根节点应下移；接近 max_offset 时夹住
    c = {"side": "L", "target": (0.0, 0.0, 0.062), "hip_xy": (0.0, 0.0), "leg_length": 0.312}
    r = solve_root_offset(hip_z=0.9, contacts=[c], max_offset=0.02)
    assert abs(r["delta_z"] + 0.02) < 1e-12
    # 髋本来就低于允许高度：不再抬高（根节点偏移只服务可达上界）
    r2 = solve_root_offset(hip_z=0.1, contacts=[c], max_offset=0.02)
    assert abs(r2["delta_z"]) < 0.02
    # 水平不可达时报告 unreachable
    c2 = dict(c, target=(1.0, 0.0, 0.062))
    r3 = solve_root_offset(hip_z=0.3, contacts=[c2])
    assert r3["unreachable"] == ["L"]


def test_contact_transition_is_continuous():
    raw = [0.0, 0.0, 0.0, 0.02, 0.02, 0.0, 0.0, 0.0]
    sm = smooth_offsets(raw, passes=2, max_step=0.004, periodic=True)
    for i in range(len(sm)):
        assert abs(sm[(i + 1) % len(sm)] - sm[i]) <= 0.004 + 1e-12
    # 单点尖峰被摊平但不会消失
    assert max(sm) < max(raw) and max(sm) > 0.0


def test_contact_solver_rotation_invariance_about_z():
    # 绕竖轴旋转目标与髋 xy，水平距离不变 → 根节点偏移不变
    ang = math.radians(37.0)
    c = {"side": "L", "target": (0.12, -0.07, 0.062), "hip_xy": (0.04, 0.02),
         "leg_length": 0.312}
    def rot(x, y):
        return (x * math.cos(ang) - y * math.sin(ang), x * math.sin(ang) + y * math.cos(ang))
    tx, ty = rot(*c["target"][:2]); hx, hy = rot(*c["hip_xy"])
    c2 = dict(c, target=(tx, ty, c["target"][2]), hip_xy=(hx, hy))
    r1 = solve_root_offset(0.42, [c])
    r2 = solve_root_offset(0.42, [c2])
    assert abs(r1["delta_z"] - r2["delta_z"]) < 1e-12


CASES = [("脚底误差→脚踝目标修正", test_contact_target_correction_zeroes_signed_error),
         ("保持骨长/输入不变", test_contact_solver_preserves_bone_lengths),
         ("修正后无地面穿透", test_contact_solver_no_ground_penetration_after_plan),
         ("根节点可达性偏移与限幅", test_contact_solver_root_offset_reachability_and_clamp),
         ("接触过渡连续", test_contact_transition_is_continuous),
         ("绕 Z 旋转不变性", test_contact_solver_rotation_invariance_about_z)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("接触约束 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
