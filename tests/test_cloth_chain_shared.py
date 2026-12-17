# -*- coding: utf-8 -*-
"""core.cloth_chain.split_chains 共享实现（假 bpy/mathutils 纯 Python 测）。"""
from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _V:
    def __init__(self, x, y=None, z=None):
        if isinstance(x, _V): self.x, self.y, self.z = x.x, x.y, x.z
        elif y is None: self.x, self.y, self.z = x
        else: self.x, self.y, self.z = x, y, z
    def __add__(self, o): return _V(self.x + o.x, self.y + o.y, self.z + o.z)
    def __sub__(self, o): return _V(self.x - o.x, self.y - o.y, self.z - o.z)
    def __mul__(self, k): return _V(self.x * k, self.y * k, self.z * k)
    __rmul__ = __mul__
    def dot(self, o): return self.x * o.x + self.y * o.y + self.z * o.z
    @property
    def length_squared(self): return self.dot(self)
    def copy(self): return _V(self.x, self.y, self.z)


class _EBone:
    def __init__(self, name): self.name = name; self.head = self.tail = self.parent = None; self.use_connect = False
    def align_roll(self, v): pass


class _EBones(dict):
    def new(self, name):
        b = _EBone(name); self[name] = b; return b
    def remove(self, b):
        del self[b.name]


class _Bone:
    def __init__(self, name, h, t, parent=None, conn=False):
        self.name, self.head_local, self.tail_local = name, _V(h), _V(t)
        self.parent, self.use_connect = parent, conn


class _Group:
    def __init__(self, name): self.name, self.index = name, 0; self.weights = []
    def add(self, vi, w, mode): self.weights.append((vi[0], round(w, 4)))


class _VGs(list):
    def __getitem__(self, key):
        if isinstance(key, str):
            g = self.get(key)
            if g is None: raise KeyError(key)
            return g
        return super().__getitem__(key)
    def __contains__(self, item): return any(g.name == item for g in self)
    def __iter__(self): return iter(list.__iter__(self))
    def get(self, name): return next((g for g in self if g.name == name), None)
    def new(self, name):
        g = _Group(name); g.index = len(self); self.append(g); return g
    def remove(self, g):
        if any(x is g for x in self): list.remove(self, g)


def _fake_env():
    root = _Bone("SKIRT-ROOT", (0, 0, 1), (0, 0, 0.8))
    b1 = _Bone("SKIRT-1", (0, 0, 0.8), (0, 0, 0.4), root, False)
    b2 = _Bone("SKIRT-2", (0, 0, 0.4), (0, 0, 0.0), b1, True)
    eb = _EBones()
    for b in (root, b1, b2):
        eb[b.name] = _EBone(b.name)
    arm = types.SimpleNamespace(data=types.SimpleNamespace(bones=[root, b1, b2], edit_bones=eb))
    vgs = _VGs([_Group("SKIRT-1"), _Group("SKIRT-2")])
    vgs[0].index, vgs[1].index = 0, 1
    verts = [types.SimpleNamespace(index=0, co=_V(0, 0, 0.7),
                                  groups=[types.SimpleNamespace(group=0, weight=1.0)]),
             types.SimpleNamespace(index=1, co=_V(0, 0, 0.1),
                                  groups=[types.SimpleNamespace(group=1, weight=1.0)])]
    ob = types.SimpleNamespace(data=types.SimpleNamespace(vertices=verts), vertex_groups=vgs)
    linked = []
    modes = []
    fake_bpy = types.ModuleType("bpy")
    class _Objs(list):
        pass
    class _VL:
        def __init__(self):
            self.objects = _Objs([types.SimpleNamespace(name="x", select_set=lambda v: None)])
            self.active = None
    fake_bpy.context = types.SimpleNamespace(view_layer=_VL())
    fake_bpy.ops = types.SimpleNamespace(object=types.SimpleNamespace(mode_set=lambda mode: modes.append(mode)))
    return fake_bpy, arm, ob, eb, vgs, modes


def _run(fn, fake_bpy):
    old_b, old_m = sys.modules.get("bpy"), sys.modules.get("mathutils")
    fm = types.ModuleType("mathutils"); fm.Vector = _V
    sys.modules["bpy"], sys.modules["mathutils"] = fake_bpy, fm
    try: return fn()
    finally:
        if old_b is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old_b
        if old_m is None: sys.modules.pop("mathutils", None)
        else: sys.modules["mathutils"] = old_m


def test_split_chains_variants():
    from core.cloth_chain import split_chains
    # cloth_bake: guard seg=1 返回原名
    fake_bpy, arm, ob, eb, vgs, modes = _fake_env()
    _run(lambda: split_chains(arm, ob, 1, keep_connect=True, guard=True), fake_bpy)
    assert [b.name for b in arm.data.bones] == ["SKIRT-ROOT", "SKIRT-1", "SKIRT-2"]
    assert modes == [] and len(vgs) == 2
    # cloth_bake: seg=2 保持连接、权重重分配
    fake_bpy, arm, ob, eb, vgs, modes = _fake_env()
    names = _run(lambda: split_chains(arm, ob, 2, keep_connect=True, guard=True, print_weights=True), fake_bpy)
    assert names == ["SKIRT-1-0", "SKIRT-1-1", "SKIRT-2-0", "SKIRT-2-1"]
    assert modes == ["EDIT", "OBJECT"]
    assert eb["SKIRT-1-0"].use_connect is False and eb["SKIRT-1-1"].use_connect is True
    assert eb["SKIRT-1-0"].parent is eb["SKIRT-ROOT"]
    assert eb["SKIRT-2-0"].use_connect is True and eb["SKIRT-2-1"].use_connect is True
    assert [g.name for g in vgs] == ["SKIRT-1-0", "SKIRT-2-1"]
    assert vgs.get("SKIRT-1-0").weights == [(0, 1.0)]
    assert vgs.get("SKIRT-2-1").weights == [(1, 1.0)]
    # cloth_bake_ssd: seg=1 仍切片改名且断开连接
    fake_bpy, arm, ob, eb, vgs, modes = _fake_env()
    names = _run(lambda: split_chains(arm, ob, 1, keep_connect=False), fake_bpy)
    assert names == ["SKIRT-1-0", "SKIRT-2-0"]
    assert eb["SKIRT-1-0"].use_connect is False and eb["SKIRT-2-0"].use_connect is False
    assert [g.name for g in vgs] == names


CASES = [("切链/权重三角核双变体", test_split_chains_variants)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("cloth_chain 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
