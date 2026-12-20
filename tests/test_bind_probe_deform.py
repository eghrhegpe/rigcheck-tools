# -*- coding: utf-8 -*-
"""bind_probe_deform：参数解析/选骨/报告阶段单测 + 真实 Blender 合成骨架冒烟。"""
try:
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from bind import bind_probe_deform as pd  # noqa: E402


class _B:
    def __init__(self, name, deform=True):
        self.name = name
        self.use_deform = deform


class _PB:
    def __init__(self, b):
        self.bone = b
        self.name = b.name


class _Arm:
    def __init__(self, bones):
        self.name = "FakeArm"
        self.data = types.SimpleNamespace(bones=bones)
        self.pose = types.SimpleNamespace(bones=[_PB(b) for b in bones], get=lambda n: None)


class TestProbeDeformStages(unittest.TestCase):
    def test_parse_args_defaults_and_overrides(self):
        d = pd.parse_probe_deform_args(["--out", "/tmp/x.json"])
        self.assertEqual(d.deg, 45.0)
        self.assertFalse(d.poses)
        self.assertEqual(d.height_pct, 0.9)
        o = pd.parse_probe_deform_args(["--out", "/tmp/x.json", "--poses", "--deg", "30", "--quick"])
        self.assertEqual(o.deg, 30.0)
        self.assertTrue(o.poses and o.quick)

    def test_select_bones_filter_skip_quick(self):
        arm = _Arm([_B("DEF-upper_arm.L"), _B("DEF-thigh.L"), _B("DEF-helper", False)])
        bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
            bones="", skip_bones="", quick=False))
        self.assertEqual([b.name for b in bones], ["DEF-upper_arm.L", "DEF-thigh.L"])
        bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
            bones="", skip_bones="DEF-thigh.L", quick=False))
        self.assertEqual([b.name for b in bones], ["DEF-upper_arm.L"])
        bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
            bones="DEF-thigh.*", skip_bones="", quick=False))
        self.assertEqual([b.name for b in bones], ["DEF-thigh.L"])

    def test_report_blocked_when_no_results(self):
        arm = _Arm([])
        setup = pd.ProbeSetup(arm, [], types.SimpleNamespace(poses=False), [], 1.8, 16.2,
                              (0, 0, 0), (0, 0, 1.8), [], [])
        scan = pd.ProbeScanResult([], [], [], 0)
        old = (pd.bone_axis_report, pd.roll_report, pd.obj_info)
        pd.bone_axis_report = lambda a, m: []
        pd.roll_report = lambda a: []
        pd.obj_info = lambda m, lo, hi: []
        try:
            rep, ecc, agg_obj, agg_long, agg_short = pd.build_deform_report(setup, scan)
        finally:
            pd.bone_axis_report, pd.roll_report, pd.obj_info = old
        self.assertEqual(rep["deform_verdict"]["verdict"], "BLOCKED")
        self.assertEqual(rep["poses_run"], 0)
        self.assertEqual(rep["tool_rev"], pd.PROBE_DEFORM_REV)

    def test_real_blender_smoke_single_bone(self):
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete(use_global=False)
        ad = bpy.data.armatures.new("Arm")
        arm = bpy.data.objects.new("Arm", ad)
        bpy.context.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        b1 = ad.edit_bones.new("Root")
        b1.head, b1.tail = (0, 0, 0), (0, 0, 1)
        b2 = ad.edit_bones.new("Spine")
        b2.head, b2.tail = (0, 0, 1), (0, 0, 2)
        b2.parent = b1
        bpy.ops.object.mode_set(mode="OBJECT")
        me = bpy.data.meshes.new("Body")
        me.from_pydata([(-.2, -.2, 1), (.2, -.2, 1), (.2, .2, 1), (-.2, .2, 1),
                        (-.2, -.2, 2), (.2, -.2, 2), (.2, .2, 2), (-.2, .2, 2)],
                       [], [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                            (2, 3, 7, 6), (3, 0, 4, 7)])
        me.update()
        ob = bpy.data.objects.new("Body", me)
        bpy.context.collection.objects.link(ob)
        vg = ob.vertex_groups.new(name="Spine")
        vg.add(list(range(8)), 1.0, "REPLACE")
        mod = ob.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        ob.parent = arm
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "probe.json")
            old_argv = sys.argv[:]
            sys.argv = ["blender", "--", "--out", out]
            try:
                rc = pd.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(rc, 0)
            import json
            rep = json.loads(Path(out).read_text(encoding="utf-8"))
            self.assertEqual(rep["armature"], "Arm")
            self.assertGreater(rep["poses_run"], 0)
            self.assertIn(rep["deform_verdict"]["verdict"], ("PASS", "FAIL"))
            self.assertEqual(len(rep["all_poses"]), rep["poses_run"])
            self.assertTrue(all("gt_edge" in r for r in rep["all_poses"]))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
