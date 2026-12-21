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


class _Mat:
    def __init__(self, x):
        self.x = x

    def copy(self):
        return _Mat(self.x)


class _Con:
    def __init__(self, mute):
        self.mute = mute


class _FullPB:
    def __init__(self, name, mode, x, mute, ik):
        self.name = name
        self.rotation_mode = mode
        self.matrix_basis = _Mat(x)
        self.constraints = [_Con(mute)]
        self._ik = ik

    def keys(self):
        return ["IK_FK"] if self._ik is not None else []

    def __getitem__(self, k):
        if k == "IK_FK":
            return self._ik
        raise KeyError(k)

    def __setitem__(self, k, v):
        if k == "IK_FK":
            self._ik = v


class _Render:
    def __init__(self):
        self.engine = "BLENDER_EEVEE_NEXT"
        self.resolution_x = 1920
        self.resolution_y = 1080
        self.resolution_percentage = 100
        self.film_transparent = False
        self.filepath = "/tmp/orig"
        self.image_settings = type("I", (), {"file_format": "PNG"})()


class _Shading:
    def __init__(self):
        self.light = "STUDIO"
        self.color_type = "MATERIAL"
        self.show_cavity = False
        self.cavity_type = "WORLD"
        self.background_type = "THEME"
        self.background_color = (0.1, 0.2, 0.3)
        self.show_xray = False
        self.xray_alpha = 0.5


class _Scene:
    def __init__(self):
        self.render = _Render()
        self.display = type("D", (), {"shading": _Shading()})()
        self.camera = object()
        self.objects = []


class _Obj:
    def __init__(self, name, hide, color):
        self.name = name
        self.hide_render = hide
        self.color = color


class PoseTransformAndSceneTest(unittest.TestCase):
    def _arm(self):
        pbs = [_FullPB("A", "QUATERNION", 1.0, False, 0.0),
               _FullPB("B", "XYZ", 2.0, True, None)]
        return type("A", (), {"pose": type("P", (), {"bones": pbs})()})()

    def test_pose_transform_restores_mode_basis_constraints_and_ik(self):
        arm = self._arm()
        order = []
        with self.assertRaisesRegex(RuntimeError, "boom"):
            with pose_state.preserve_pose_transform(
                    arm, flush=lambda: order.append("flush")):
                a, b = arm.pose.bones
                a.rotation_mode = "XYZ"
                a.matrix_basis = _Mat(9.0)
                a.constraints[0].mute = True
                a["IK_FK"] = 1.0
                b.rotation_mode = "QUATERNION"
                b.matrix_basis = _Mat(8.0)
                b.constraints[0].mute = False
                raise RuntimeError("boom")
        a, b = arm.pose.bones
        self.assertEqual((a.rotation_mode, a.matrix_basis.x), ("QUATERNION", 1.0))
        self.assertEqual((b.rotation_mode, b.matrix_basis.x), ("XYZ", 2.0))
        self.assertEqual((a.constraints[0].mute, b.constraints[0].mute), (False, True))
        self.assertEqual(a["IK_FK"], 0.0)
        self.assertEqual(order, ["flush"])

    def test_scene_state_restores_render_camera_shading_and_objects(self):
        sc = _Scene()
        ob = _Obj("Body", False, (1.0, 0.0, 0.0, 1.0))
        sc.objects = [ob]
        old_cam = sc.camera
        with self.assertRaisesRegex(ValueError, "render failed"):
            with pose_state.preserve_scene_state(sc, objects=[ob]):
                sc.render.engine = "BLENDER_WORKBENCH"
                sc.render.resolution_x = 512
                sc.render.resolution_y = 512
                sc.render.resolution_percentage = 50
                sc.render.film_transparent = True
                sc.render.filepath = "/tmp/new"
                sc.render.image_settings.file_format = "JPEG"
                sc.camera = object()
                sh = sc.display.shading
                sh.light = "FLAT"
                sh.color_type = "VERTEX"
                sh.show_cavity = True
                sh.background_type = "VIEWPORT"
                sh.background_color = (1.0, 1.0, 1.0)
                sh.show_xray = True
                sh.xray_alpha = 0.1
                ob.hide_render = True
                ob.color = (0.0, 1.0, 0.0, 1.0)
                raise ValueError("render failed")
        self.assertEqual(sc.render.engine, "BLENDER_EEVEE_NEXT")
        self.assertEqual((sc.render.resolution_x, sc.render.resolution_y,
                          sc.render.resolution_percentage), (1920, 1080, 100))
        self.assertIs(sc.render.film_transparent, False)
        self.assertEqual(sc.render.filepath, "/tmp/orig")
        self.assertEqual(sc.render.image_settings.file_format, "PNG")
        self.assertIs(sc.camera, old_cam)
        sh = sc.display.shading
        self.assertEqual((sh.light, sh.color_type, sh.show_cavity,
                          sh.background_type, tuple(sh.background_color),
                          sh.show_xray, sh.xray_alpha),
                         ("STUDIO", "MATERIAL", False, "THEME", (0.1, 0.2, 0.3),
                          False, 0.5))
        self.assertIs(ob.hide_render, False)
        self.assertEqual(tuple(ob.color), (1.0, 0.0, 0.0, 1.0))

    def test_scene_state_restores_pose_when_body_event_raises(self):
        sc = _Scene()
        arm = self._arm()
        pb = arm.pose.bones[0]
        with self.assertRaises(RuntimeError):
            with pose_state.preserve_scene_state(sc, arm=arm, objects=[]):
                pb.rotation_mode = "XYZ"
                pb.matrix_basis = _Mat(7.0)
                pb.constraints[0].mute = True
                raise RuntimeError("x")
        self.assertEqual(pb.rotation_mode, "QUATERNION")
        self.assertEqual(pb.matrix_basis.x, 1.0)
        self.assertIs(pb.constraints[0].mute, False)


if __name__ == "__main__":
    unittest.main()
