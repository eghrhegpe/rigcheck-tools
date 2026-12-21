# -*- coding: utf-8 -*-
"""core.pose_state 统一姿态状态保护层：正常/异常/清姿态抛错退出都必须恢复 rotation_mode。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import pose_state


class _PB:
    def __init__(self, name, mode):
        self.name = name
        self.rotation_mode = mode


class _Arm:
    def __init__(self, modes):
        self.pose = type("P", (), {"bones": [_PB(n, m) for n, m in modes.items()]})()

    def modes(self):
        return {pb.name: pb.rotation_mode for pb in self.pose.bones}


class PoseStateGuardTest(unittest.TestCase):
    def test_capture_and_restore_only_touches_changed(self):
        arm = _Arm({"A": "QUATERNION", "B": "XYZ", "C": "AXIS_ANGLE"})
        modes = pose_state.capture_rotation_modes(arm)
        self.assertEqual(modes, {"A": "QUATERNION", "B": "XYZ", "C": "AXIS_ANGLE"})
        arm.pose.bones[0].rotation_mode = "XYZ"
        arm.pose.bones[2].rotation_mode = "QUATERNION"
        seen = []
        pose_state.restore_rotation_modes(arm, modes, flush=lambda: seen.append("flush"))
        self.assertEqual(arm.modes(), {"A": "QUATERNION", "B": "XYZ", "C": "AXIS_ANGLE"})
        self.assertEqual(seen, ["flush"])

    def test_normal_exit_clears_then_restores_then_flushes(self):
        arm = _Arm({"A": "QUATERNION"})
        order = []

        def clear(a):
            order.append(("clear", a.modes()["A"]))
            a.pose.bones[0].rotation_mode = "XYZ"

        with pose_state.preserve_pose_state(arm, clear=clear, flush=lambda: order.append("flush")):
            arm.pose.bones[0].rotation_mode = "XYZ"
            order.append(("body", arm.modes()["A"]))

        self.assertEqual(order, [("body", "XYZ"), ("clear", "XYZ"), "flush"])
        self.assertEqual(arm.modes(), {"A": "QUATERNION"})

    def test_body_exception_still_clears_and_restores(self):
        arm = _Arm({"A": "QUATERNION", "B": "XYZ"})
        calls = []

        def clear(a):
            calls.append("clear")
            a.pose.bones[1].rotation_mode = "QUATERNION"

        with self.assertRaisesRegex(RuntimeError, "boom"):
            with pose_state.preserve_pose_state(arm, clear=clear, flush=lambda: calls.append("flush")):
                arm.pose.bones[0].rotation_mode = "XYZ"
                raise RuntimeError("boom")
        self.assertEqual(calls, ["clear", "flush"])
        self.assertEqual(arm.modes(), {"A": "QUATERNION", "B": "XYZ"})

    def test_clear_exception_still_restores_modes(self):
        arm = _Arm({"A": "QUATERNION", "B": "AXIS_ANGLE"})
        calls = []

        def clear(a):
            calls.append("clear")
            raise ValueError("clear failed")

        with self.assertRaisesRegex(ValueError, "clear failed"):
            with pose_state.preserve_pose_state(arm, clear=clear, flush=lambda: calls.append("flush")):
                arm.pose.bones[0].rotation_mode = "XYZ"
                arm.pose.bones[1].rotation_mode = "XYZ"
        self.assertEqual(calls, ["clear", "flush"])
        self.assertEqual(arm.modes(), {"A": "QUATERNION", "B": "AXIS_ANGLE"})

    def test_missing_bone_in_capture_is_left_alone(self):
        arm = _Arm({"A": "QUATERNION"})
        arm.pose.bones[0].rotation_mode = "XYZ"
        pose_state.restore_rotation_modes(arm, {"A": "QUATERNION", "GONE": "XYZ"})
        self.assertEqual(arm.modes(), {"A": "QUATERNION"})


if __name__ == "__main__":
    unittest.main()
