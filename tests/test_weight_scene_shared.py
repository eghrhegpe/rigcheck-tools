# -*- coding: utf-8 -*-
"""core.weight_scene 共用场景启动与骨列表解析（假 bpy 纯 Python 测）。"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _Bone:
    def __init__(self, name, children=0): self.name = name; self.children = children


class _PoseBone:
    def __init__(self, val=0.0):
        self.vals = {}
        self.matrix_basis = "old"
    def __getitem__(self, k): return self.vals[k]
    def __setitem__(self, k, v): self.vals[k] = v
    def get(self, k, default=None): return self.vals.get(k, default)


class _Bones(dict):
    def __iter__(self): return iter(self.values())


class _Obj:
    def __init__(self, typ, parent=None, modifiers=()):
        self.type = typ
        self.parent = parent
        self.modifiers = list(modifiers)
        self.hidden = False
        self.hide_viewport = True
        self.bones = []
        self.data = SimpleNamespace(bones=self.bones)
        self.pose = SimpleNamespace(bones={})
    def hide_set(self, flag): self.hidden = flag


def test_open_weight_scene_and_reset_pose():
    arm = _Obj("ARMATURE"); arm.bones = [_Bone("head"), _Bone("spine")]
    arm.pose.bones = _Bones({"thigh_parent.L": _PoseBone(), "other": _PoseBone()})
    arm.pose.bones["thigh_parent.L"]["IK_FK"] = 1.0
    other_arm = _Obj("ARMATURE"); other_arm.bones = [_Bone("x")]
    mod = SimpleNamespace(type="ARMATURE", object=arm)
    mesh = _Obj("MESH", parent=arm, modifiers=[mod])
    unrelated = _Obj("MESH", parent=other_arm)
    calls = []
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[arm, other_arm, mesh, unrelated])
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: calls.append(("open", kw))))
    fake_bpy.context = SimpleNamespace(view_layer=SimpleNamespace(update=lambda: calls.append(("update",))))
    fake_mu = types.ModuleType("mathutils")
    ident = object()
    fake_mu.Matrix = SimpleNamespace(Identity=lambda n: ident if n == 4 else None)
    old_b, old_m = sys.modules.get("bpy"), sys.modules.get("mathutils")
    sys.modules["bpy"], sys.modules["mathutils"] = fake_bpy, fake_mu
    try:
        from core.weight_scene import open_weight_scene
        a, ms = open_weight_scene("/tmp/a.blend", reset_pose=True)
        assert a is arm and ms == [mesh]
        assert calls[0] == ("open", {"filepath": "/tmp/a.blend"}) and ("update",) in calls
        assert arm.pose.bones["thigh_parent.L"]["IK_FK"] == 0.0
        assert arm.pose.bones["other"].matrix_basis is ident
        assert mesh.hidden is False and mesh.hide_viewport is False and unrelated.hidden is False
        # reset_pose=False 不更新视图层、不复位姿态
        calls.clear(); arm.pose.bones["other"].matrix_basis = "keep"
        open_weight_scene("/tmp/b.blend", reset_pose=False)
        assert calls == [("open", {"filepath": "/tmp/b.blend"})]
        assert arm.pose.bones["other"].matrix_basis == "keep"
    finally:
        for name, old in (("bpy", old_b), ("mathutils", old_m)):
            if old is None: sys.modules.pop(name, None)
            else: sys.modules[name] = old


def test_weight_bones_default_and_override():
    from core.weight_scene import weight_bones
    argv = ["--side", "R"]
    from core import cli
    opt = cli.opt_in(argv)
    assert weight_bones(opt, "R") == ["DEF-foot.R", "DEF-shin.R", "DEF-toe.R"]
    argv2 = ["--bones", "DEF-foot.L, DEF-shin.L"]
    opt2 = cli.opt_in(argv2)
    assert weight_bones(opt2, "L") == ["DEF-foot.L", " DEF-shin.L"]


class _Groups(dict):
    def __iter__(self): return iter(self.values())


class _WeightVert:
    def __init__(self, co, groups=()):
        self.co = co
        self.index = 0
        self.groups = list(groups)


def test_load_weight_mesh_band_context():
    import numpy as np
    arm = _Obj("ARMATURE")
    mesh = _Obj("MESH", parent=arm)
    g_foot = SimpleNamespace(name="DEF-foot.L", index=0)
    g_shin = SimpleNamespace(name="DEF-shin.L", index=1)
    mesh.vertex_groups = _Groups({"DEF-foot.L": g_foot, "DEF-shin.L": g_shin})
    v0 = _WeightVert((1.0, 0.0, 0.0), [SimpleNamespace(group=0, weight=1.0)])
    v1 = _WeightVert((2.0, 0.0, 1.0), [])
    for i, v in enumerate((v0, v1)): v.index = i
    mesh.data = SimpleNamespace(vertices=[v0, v1])
    mesh.matrix_world = SimpleNamespace(__class__=object)
    class _M:
        def __matmul__(self, co): return (co[0], co[1], co[2] + 1.0)
    mesh.matrix_world = _M()
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[arm, mesh])
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: None))
    fake_bpy.context = SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None))
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    import core.weight as cw
    orig = cw.weight_matrix
    cw.weight_matrix = lambda me, gi: (list(gi), np.zeros((len(me.vertices), len(gi))))
    try:
        from core.weight_scene import load_weight_mesh
        from core import cli
        opt = cli.opt_in(["--side", "L"])
        m, me, co, order, W, xs, zs, xsign = load_weight_mesh("/tmp/a.blend", opt, "L")
        assert m is mesh and me is mesh.data
        assert order == ["DEF-foot.L", "DEF-shin.L"], order
        assert co.tolist() == [[1000.0, 0.0, 1000.0], [2000.0, 0.0, 2000.0]], co
        assert xs.tolist() == [1000.0, 2000.0] and zs.tolist() == [1000.0, 2000.0]
        assert xsign == 1.0
    finally:
        cw.weight_matrix = orig
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


CASES = [("场景启动与姿态复位", test_open_weight_scene_and_reset_pose),
         ("骨列表默认/覆盖", test_weight_bones_default_and_override),
         ("权重网格装载/坐标/骨序", test_load_weight_mesh_band_context)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("weight_scene 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
