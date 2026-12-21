# -*- coding: utf-8 -*-
"""生成 bind_probe_deform 的最小真实 Blender 夹具（单骨架 + 2 骨 + 带权重方体）。

用法：
  blender -b --factory-startup --python-exit-code 1 -P fixtures/make_probe_deform_fixture.py -- --out /tmp/probe.blend
  blender -b --factory-startup --python-exit-code 1 -P fixtures/make_probe_deform_fixture.py -- --self-test
"""
import os
import sys
import tempfile
import types
from pathlib import Path

import bpy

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


def self_test():
    d = pd.parse_probe_deform_args(["--out", str(Path(tempfile.gettempdir()) / "x.json")])
    assert d.deg == 45.0 and not d.poses and d.height_pct == 0.9
    o = pd.parse_probe_deform_args(["--out", str(Path(tempfile.gettempdir()) / "x.json"), "--poses", "--deg", "30", "--quick"])
    assert o.deg == 30.0 and o.poses and o.quick
    arm = _Arm([_B("DEF-upper_arm.L"), _B("DEF-thigh.L"), _B("DEF-helper", False)])
    bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
        bones="", skip_bones="", quick=False))
    assert [b.name for b in bones] == ["DEF-upper_arm.L", "DEF-thigh.L"]
    bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
        bones="", skip_bones="DEF-thigh.L", quick=False))
    assert [b.name for b in bones] == ["DEF-upper_arm.L"]
    bones, _ = pd.select_probe_bones(arm, types.SimpleNamespace(
        bones="DEF-thigh.*", skip_bones="", quick=False))
    assert [b.name for b in bones] == ["DEF-thigh.L"]
    setup = pd.ProbeSetup(_Arm([]), [], types.SimpleNamespace(poses=False), [], 1.8, 16.2,
                          (0, 0, 0), (0, 0, 1.8), [], [])
    scan = pd.ProbeScanResult([], [], [], 0)
    old = (pd.bone_axis_report, pd.roll_report, pd.obj_info)
    pd.bone_axis_report = lambda a, m: []
    pd.roll_report = lambda a: []
    pd.obj_info = lambda m, lo, hi: []
    try:
        rep, _ecc, _ao, _al, _as = pd.build_deform_report(setup, scan)
    finally:
        pd.bone_axis_report, pd.roll_report, pd.obj_info = old
    assert rep["deform_verdict"]["verdict"] == "BLOCKED"
    assert rep["poses_run"] == 0 and rep["tool_rev"] == pd.PROBE_DEFORM_REV
    print("PROBE_DEFORM_SELFTEST_OK")


def build(out_path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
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
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("PROBE_DEFORM_FIXTURE bones=%d verts=%d out=%s" % (len(ad.bones), len(me.vertices), out_path))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if args.self_test:
        self_test()
    elif args.out:
        build(args.out)
    else:
        raise SystemExit("需要 --out 或 --self-test")
