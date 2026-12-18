# -*- coding: utf-8 -*-
"""core.view_cam 视图/相机原语（假 mathutils/bpy 纯 Python 测）。"""
from __future__ import annotations

import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _V:
    def __init__(self, data):
        self._d = [float(x) for x in data]

    def __getitem__(self, i): return self._d[i]
    def __setitem__(self, i, v): self._d[i] = float(v)
    def __add__(self, o): return _V(a + b for a, b in zip(self._d, o._d))
    def __sub__(self, o): return _V(a - b for a, b in zip(self._d, o._d))
    def __truediv__(self, s): return _V(a / s for a in self._d)
    def __mul__(self, s): return _V(a * s for a in self._d)
    def __neg__(self): return _V(-a for a in self._d)
    @property
    def x(self): return self._d[0]
    @property
    def y(self): return self._d[1]
    @property
    def z(self): return self._d[2]
    def dot(self, o): return sum(a * b for a, b in zip(self._d, o._d))
    def cross(self, o):
        a, b = self._d, o._d
        return _V((a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]))
    def normalized(self):
        n = math.sqrt(self.dot(self)) or 1.0
        return _V(a / n for a in self._d)
    def to_track_quat(self, track, up):
        return _Q(track, up, tuple(self._d))
    def as_tuple(self): return tuple(self._d)


class _Q:
    def __init__(self, track, up, direction):
        self.track, self.up, self.direction = track, up, direction
    def to_euler(self): return ("E", self.track, self.up, self.direction)


class _M:
    def __init__(self, rows): self.rows = [list(r) for r in rows]
    def transposed(self): return _M(list(zip(*self.rows)))
    def to_4x4(self): return self


def _fake_mathutils():
    m = types.ModuleType("mathutils")
    m.Vector = _V
    m.Matrix = _M
    return m


def test_view_setup_axes_and_place_cam():
    old_mu = sys.modules.get("mathutils")
    sys.modules["mathutils"] = _fake_mathutils()
    try:
        from core.view_cam import place_cam, view_setup
        V = [(0, 0, 0), (2, 0, 0), (0, 4, 0), (0, 0, 1)]
        c, size, views, up = view_setup(V)
        assert c.as_tuple() == (1.0, 2.0, 0.5), c.as_tuple()
        assert size == 4.0
        assert up.as_tuple() == (0.0, 1.0, 0.0)
        assert views["front"].as_tuple() == (0.0, 0.0, 1.0)
        assert views["left"].as_tuple() == (1.0, 0.0, 0.0)
        cam = SimpleNamespace(matrix_world=None)
        place_cam(cam, c, views["front"], 10.0, up)
        m = cam.matrix_world
        assert isinstance(m, _M)
        # translation = c + zc*dist
        assert m.translation.as_tuple() == (1.0, 2.0, 10.5), m.translation.as_tuple()
    finally:
        if old_mu is None:
            sys.modules.pop("mathutils", None)
        else:
            sys.modules["mathutils"] = old_mu


def test_aim_at():
    old_mu = sys.modules.get("mathutils")
    sys.modules["mathutils"] = _fake_mathutils()
    try:
        from core.view_cam import aim_at
        cam = SimpleNamespace(location=_V((1.0, 2.0, 3.0)), rotation_euler=None)
        aim_at(cam, (4.0, 6.0, 3.0), up="X")
        assert cam.rotation_euler == ("E", "-Z", "X", (3.0, 4.0, 0.0))
        cam2 = SimpleNamespace(location=_V((0.0, 0.0, 0.0)), rotation_quaternion=None)
        aim_at(cam2, (0.0, -2.0, 0.0), quat=True)
        assert cam2.rotation_quaternion.track == "-Z" and cam2.rotation_quaternion.up == "Y"
        assert cam2.rotation_quaternion.direction == (0.0, -2.0, 0.0)
    finally:
        if old_mu is None:
            sys.modules.pop("mathutils", None)
        else:
            sys.modules["mathutils"] = old_mu


def test_new_ortho_camera():
    linked = []
    scene = SimpleNamespace(camera=None)
    cam_d = SimpleNamespace(type=None, clip_start=None, clip_end=None, ortho_scale=None)
    cam_obj = SimpleNamespace(data=cam_d)
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.context = SimpleNamespace(scene=scene, collection=SimpleNamespace(
        objects=SimpleNamespace(link=lambda o: linked.append(o))))
    fake_bpy.data = SimpleNamespace(
        cameras=SimpleNamespace(new=lambda name: cam_d),
        objects=SimpleNamespace(new=lambda name, data: cam_obj))
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    try:
        from core.view_cam import new_ortho_camera
        cam = new_ortho_camera(scene, "c")
        assert cam is cam_obj and scene.camera is cam_obj and linked == [cam_obj]
        assert cam_d.type == "ORTHO" and cam_d.clip_start == 1e-4 and cam_d.clip_end == 100.0
    finally:
        if old is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = old


CASES = [("视图轴与正交机位", test_view_setup_axes_and_place_cam),
         ("相机/灯光瞄准", test_aim_at),
         ("创建正交相机并挂场景", test_new_ortho_camera)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("view_cam 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
