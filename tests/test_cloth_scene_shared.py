# -*- coding: utf-8 -*-
"""core.cloth_scene 共用场景步骤（假 bpy/addon_utils 纯 Python 测）。"""
from __future__ import annotations

import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _GB:
    def __init__(self): self.identity_called = False
    def identity(self): self.identity_called = True


class _Bones(dict):
    def __iter__(self): return iter(self.values())


class _PoseBone:
    def __init__(self):
        self.rotation_mode = None
        self.rotation_euler = [0.0, 0.0, 0.0]
        self.kept = []
        self.matrix_basis = _GB()
    def keyframe_insert(self, attr, index=None, frame=None):
        self.kept.append((attr, index, frame))


class _Modifier:
    def __init__(self, name, typ): self.name, self.type = name, typ; self.object = None


class _Modifiers(list):
    def new(self, name, typ):
        m = _Modifier(name, typ); self.append(m); return m
    def remove(self, m): super().remove(m)


class _MW:
    def __init__(self, name): self.name = name
    def copy(self): return _MW(self.name)


class _ObjMap(dict):
    def __init__(self, objs, new):
        super().__init__({o.name: o for o in objs})
        self._new = new
    def new(self, name, data):
        o = self._new(name, data)
        self[name] = o
        return o


class _Obj:
    def __init__(self, name, typ="MESH"):
        self.name, self.type = name, typ
        self.matrix_world = _MW(name)
        self.modifiers = _Modifiers()
        self.hide_render = self.hide_viewport = False
        self.data = SimpleNamespace(vertices=[1, 2, 3])
        self.collision = SimpleNamespace(thickness_outer=0, cloth_friction=0, damping=0)
        self.pose = SimpleNamespace(bones={})
        self.parent = None
    def evaluated_get(self, dg): return self


def _fake_env():
    sc = SimpleNamespace(frame_start=None, frame_end=None, frame_set=lambda f: sc.frames.append(f) if hasattr(sc, "frames") else None,
                         objects=[], collection=SimpleNamespace(objects=SimpleNamespace(link=lambda o: sc.links.append(o))))
    sc.frames = []; sc.links = []
    arm = _Obj("arm", "ARMATURE")
    arm.data.vrm_addon_extension = SimpleNamespace(spring_bone1=SimpleNamespace(enable_animation=True))
    th, cf = _PoseBone(), _PoseBone()
    arm.pose.bones = _Bones({"L_Thigh": th, "L_Calf": cf})
    sc.objects = [arm]
    parts = []
    for nm in ("tripo_part_1", "tripo_part_2"):
        p = _Obj(nm); parts.append(p)
    fake_bpy = types.ModuleType("bpy")
    opened = []
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: opened.append(kw)))
    fake_bpy.context = SimpleNamespace(scene=sc, evaluated_depsgraph_get=lambda: object())
    created = {}
    def _obj_new(name, me):
        o = _Obj(name); o.data = me; created[name] = o; return o
    fake_bpy.data = SimpleNamespace(
        objects=_ObjMap(parts + [arm], _obj_new),
        meshes=SimpleNamespace(new_from_object=lambda ob: f"MESH:{ob.name}"),
    )
    fake_addon = types.ModuleType("addon_utils")
    enabled = []
    fake_addon.enable = lambda *a, **kw: enabled.append((a, kw))
    return sc, arm, parts, opened, enabled, created, fake_bpy, fake_addon, th, cf


def _run(fn, env):
    fake_bpy, fake_addon = env[6], env[7]
    old_b, old_a = sys.modules.get("bpy"), sys.modules.get("addon_utils")
    sys.modules["bpy"], sys.modules["addon_utils"] = fake_bpy, fake_addon
    try:
        return fn(env)
    finally:
        for n, old in (("bpy", old_b), ("addon_utils", old_a)):
            if old is None: sys.modules.pop(n, None)
            else: sys.modules[n] = old


def test_init_scene_legs_pose():
    env = _fake_env()
    from core.cloth_scene import init_cloth_scene, make_leg_colliders, raise_leg_pose

    def run(env):
        sc, arm, parts, opened, enabled, created, fake_bpy, fake_addon, th, cf = env
        s, a = init_cloth_scene("/tmp/src.blend", 140)
        assert s is sc and a is arm
        assert opened == [{"filepath": "/tmp/src.blend"}]
        assert sc.frame_start == 1 and sc.frame_end == 140 and sc.frames == [1]
        assert arm.data.vrm_addon_extension.spring_bone1.enable_animation is False
        assert th.matrix_basis.identity_called and cf.matrix_basis.identity_called

        legs = make_leg_colliders(sc, arm, 0.004)
        assert len(legs) == 2
        for (ob, lg), nm in zip(legs, ("tripo_part_1", "tripo_part_2")):
            assert ob is parts[0 if nm.endswith("1") else 1]
            assert lg is created["COLL_" + nm]
            assert lg.matrix_world.name == nm
            assert [m.type for m in lg.modifiers] == ["ARMATURE", "COLLISION"]
            assert lg.modifiers[0].object is arm
            assert lg.collision.thickness_outer == 0.004
            assert ob.hide_render and ob.hide_viewport and lg in sc.links

        raise_leg_pose(sc, arm, 70.0, 12, 10)
        assert th.rotation_mode == "XYZ" and cf.rotation_mode == "XYZ"
        assert sc.frames[-3:] == [1, 10, 22], sc.frames
        assert math.isclose(th.rotation_euler[0], math.radians(70.0), abs_tol=1e-9)
        assert math.isclose(cf.rotation_euler[0], math.radians(70.0 * 0.55), abs_tol=1e-9)
        assert [k[2] for k in th.kept] == [1, 10, 22]
        assert [k[2] for k in cf.kept] == [1, 10, 22]
    _run(run, env)


def test_configure_cloth_settings():
    from core.cloth_scene import configure_cloth_settings
    cs = SimpleNamespace(effector_weights=SimpleNamespace(gravity=0.0))
    configure_cloth_settings(cs, quality=6, mass=0.3, tension=20, bending=0.8,
                             vertex_group_mass="PIN2", pin_stiffness=2.0, gravity=0.5)
    assert (cs.quality, cs.mass, cs.air_damping) == (6, 0.3, 1.0)
    assert cs.tension_stiffness == cs.compression_stiffness == 20
    assert (cs.shear_stiffness, cs.bending_stiffness) == (5, 0.8)
    assert (cs.vertex_group_mass, cs.pin_stiffness) == ("PIN2", 2.0)
    assert cs.effector_weights.gravity == 0.5


CASES = [("初始化/腿部碰撞体/抬腿摆姿", test_init_scene_legs_pose), ("布料模拟参数契约", test_configure_cloth_settings)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("cloth_scene 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
