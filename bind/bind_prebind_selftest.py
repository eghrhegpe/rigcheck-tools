"""bind_prebind_selftest.py — 绑前闸门自测（批41）：合成骨架，不需要任何资产。

建两个只有手臂（可带腿）的骨架：T 姿 5° 下垂 / A 姿 80° 下垂，
跑 rig_build_tpose.prebind_guard 与 core.prebind.report，断言判词与退出语义。
CI 的 bpy-bind job 里跑（有 bpy、无资产）。

  blender -b --factory-startup -P bind/bind_prebind_selftest.py
退出码 0=全过，1=有断言不成立。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import math
import sys

import bpy

from core.prebind import DROOP_OK, report
from tools.rig.rig_build_tpose import prebind_guard


def make_rig(droop_deg, with_leg=True, with_hand=True):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm = bpy.data.armatures.new("A")
    rig = bpy.data.objects.new("Rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.edit_bones
    th = math.radians(droop_deg)
    ua = eb.new("DEF-upper_arm.L")
    ua.head = (0.0, 0.0, 0.3)
    ua.tail = (math.cos(th) * 0.35, 0.0, 0.3 - math.sin(th) * 0.35)
    fo = eb.new("DEF-forearm.L")
    fo.head = ua.tail
    fo.tail = (ua.tail[0] + math.cos(th) * 0.25, 0.0, ua.tail[2] - math.sin(th) * 0.25)
    fo.parent = ua
    if with_hand:
        hd = eb.new("DEF-hand.L")
        hd.head = fo.tail
        hd.tail = (fo.tail[0] + 0.1, 0.0, fo.tail[2])
        hd.parent = fo
    if with_leg:
        tg = eb.new("DEF-thigh.L")
        tg.head = (0.1, 0.0, 0.2)
        tg.tail = (0.1, 0.0, -0.1)
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


CASES = []


def ok(cond, name, extra=""):
    CASES.append((bool(cond), name, extra))


def main():
    g = prebind_guard(make_rig(5))
    ok(g["verdict"] == "OK", "5° 下垂判 OK", str(g))
    ok(g["scope"] == "arms+legs", "有腿骨时 scope=arms+legs", str(g["scope"]))

    g = prebind_guard(make_rig(80))
    ok(g["verdict"] == "FAIL", "80° 下垂判 FAIL（生成器会 exit 5）", str(g))
    ok(g["droop_deg"] > DROOP_OK, "FAIL 落在超线侧", str(g["droop_deg"]))

    g = prebind_guard(make_rig(5, with_leg=False))
    ok(g["verdict"] == "OK" and g["scope"] == "arms", "无腿骨退化成 arms 判据", str(g))
    ok(g["bone_gap_mm"] is None, "无腿骨时 gap 为 None", str(g["bone_gap_mm"]))

    r = report((0, 0, 300), (350, 0, 300), (450, 0, 300), (100, 0, 200), (100, 0, -100))
    ok(r["verdict"] == "OK", "core.prebind.report 与 guard 同口径", str(r))

    bad = [c for c in CASES if not c[0]]
    for c, n, e in CASES:
        print(("  ok   " if c else "  FAIL ") + n + ("  " + e if e and not c else ""))
    print("PREBIND_SELFTEST %d/%d" % (len(CASES) - len(bad), len(CASES)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
