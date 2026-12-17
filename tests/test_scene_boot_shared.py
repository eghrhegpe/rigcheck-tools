# -*- coding: utf-8 -*-
"""core.scene_boot 场景选择/rest 快照共享实现（假 bpy 纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _mod(typ, obj=None):
    return SimpleNamespace(type=typ, object=obj)


def test_scene_boot_helpers():
    import numpy as np
    a1 = SimpleNamespace(type="ARMATURE", name="a1", data=SimpleNamespace(bones=[1, 2]))
    a2 = SimpleNamespace(type="ARMATURE", name="a2", data=SimpleNamespace(bones=[1] * 5))
    m1 = SimpleNamespace(type="MESH", name="m1", data=SimpleNamespace(vertices=[1, 2, 3]),
                         modifiers=[_mod("ARMATURE", a2)])
    m2 = SimpleNamespace(type="MESH", name="m2", data=SimpleNamespace(vertices=[0] * 10),
                         modifiers=[_mod("ARMATURE", a1)])
    m3 = SimpleNamespace(type="MESH", name="m3", data=SimpleNamespace(vertices=[0]),
                         modifiers=[])
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[a1, a2, m1, m2, m3])
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    try:
        from core.scene_boot import pick_largest_armature, pick_largest_skinned_mesh, rig_mesh_rest
        assert pick_largest_armature() is a2
        assert pick_largest_skinned_mesh() is m2
        assert pick_largest_skinned_mesh(a2) is m1
        # rest 快照：平移矩阵下顶点世界坐标与骨矩阵透传
        M = np.eye(4); M[0, 3] = 10.0; M[1, 3] = -2.0
        mesh = SimpleNamespace(matrix_world=M,
                               data=SimpleNamespace(vertices=[SimpleNamespace(co=(1, 2, 3)),
                                                              SimpleNamespace(co=(4, 5, 6))]))
        BM = np.eye(4); BM[2, 3] = 7.0
        rig = SimpleNamespace(matrix_world=np.eye(4),
                              data=SimpleNamespace(bones=[SimpleNamespace(name="B", matrix_local=BM)]))
        rv, rm = rig_mesh_rest(rig, mesh)
        assert rv.shape == (2, 3) and rv.dtype == np.float64
        assert np.allclose(rv, [[11.0, 0.0, 3.0], [14.0, 3.0, 6.0]])
        assert np.allclose(rm["B"], BM)
        from core.scene_boot import blend_exists, rig_meshes
        assert blend_exists("/nonexistent/__no_such__.blend") is False
        m4 = SimpleNamespace(type="MESH", data=SimpleNamespace(vertices=[0]*20), parent=a2, modifiers=[])
        fake_bpy.data.objects.append(m4)
        assert rig_meshes(a2, include_parent=True) == [m1, m4]
        assert rig_meshes(a2) == [m1]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


def test_open_rig_scene():
    from core.scene_boot import open_rig_scene
    calls = []
    class Obj:
        def __init__(self, typ, name, mods=None, nv=0, parent=None):
            self.type, self.name = typ, name
            self.modifiers = mods or []; self.parent = parent
            self.data = SimpleNamespace(bones=[0] * (2 if name == "a1" else 1),
                                        vertices=[0] * nv)
            self.hide_viewport = True
        def hide_set(self, v): calls.append((self.name, v))
    arm = Obj("ARMATURE", "a1")
    other = Obj("ARMATURE", "a2")
    m1 = Obj("MESH", "m1", [_mod("ARMATURE", arm)], 3)
    m2 = Obj("MESH", "m2", [], 2, parent=other)
    m3 = Obj("MESH", "m3", [], 2, parent=arm)
    fake_bpy = types.ModuleType("bpy")
    opened = []
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: opened.append(kw)))
    fake_bpy.data = SimpleNamespace(objects=[arm, other, m1, m2, m3])
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        got_arm, ms = open_rig_scene("/tmp/a.blend", include_parent=True, unhide=True)
        assert got_arm is arm and ms == [m1, m3]
        assert opened == [{"filepath": "/tmp/a.blend"}]
        assert calls == [(n, False) for n in ("a1", "a2", "m1", "m2", "m3")]
        assert all(not o.hide_viewport for o in fake_bpy.data.objects)
        got_arm2, ms2 = open_rig_scene("/tmp/b.blend", include_parent=False, unhide=False)
        assert got_arm2 is arm and ms2 == [m1]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


def test_open_rig_pair():
    from core.scene_boot import open_rig_pair
    class Obj:
        def __init__(self, typ, name, mods=None, nv=0):
            self.type, self.name = typ, name
            self.modifiers = mods or []
            self.data = SimpleNamespace(bones=[0] * (2 if name == "a1" else 1), vertices=[0] * nv)
    a1, a2 = Obj("ARMATURE", "a1"), Obj("ARMATURE", "a2")
    m1 = Obj("MESH", "m1", [_mod("ARMATURE", a2)], 100)
    m2 = Obj("MESH", "m2", [], 49)
    m3 = Obj("MESH", "m3", [_mod("ARMATURE", a1)], 9)
    fake_bpy = types.ModuleType("bpy")
    opened = []
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: opened.append(kw)))
    fake_bpy.data = SimpleNamespace(objects=[a1, a2, m1, m2, m3])
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        arm, mesh = open_rig_pair("/tmp/c.blend")
        assert arm is a1 and mesh is m1
        assert opened == [{"filepath": "/tmp/c.blend"}]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


CASES = [("骨架/蒙皮网格最大者与 rest 快照", test_scene_boot_helpers), ("打开场景/网格列表/取消隐藏", test_open_rig_scene), ("最大骨架/网格配对", test_open_rig_pair)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("scene_boot 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
