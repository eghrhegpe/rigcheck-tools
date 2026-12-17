# -*- coding: utf-8 -*-
"""core.axis_scene.load_axis_scene：Blender 轴脚本共用启动上下文（用假 bpy 纯 Python 测）。"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _Mat:
    def __init__(self, dz): self.dz = dz
    def __matmul__(self, co): return (co[0], co[1], co[2] + self.dz)


class _Vert:
    def __init__(self, co): self.co = co


class _MeshData:
    def __init__(self, verts, attrs):
        self.vertices = verts
        self.attributes = attrs


class _Obj:
    def __init__(self, typ, nverts=0, attrs=()):
        self.type = typ
        self.matrix_world = _Mat(1.0)
        vs = [_Vert((float(i), 0.0, float(i))) for i in range(nverts)]
        self.data = _MeshData(vs, list(attrs))


def test_load_axis_scene_context():
    attr_data = [SimpleNamespace(value=1), SimpleNamespace(value=2), SimpleNamespace(value=1)]
    attr = SimpleNamespace(name="part_group", data=attr_data)
    rig = _Obj("ARMATURE")
    small = _Obj("MESH", nverts=1, attrs=[])
    mesh = _Obj("MESH", nverts=3, attrs=[attr])
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[small, rig, mesh])
    old_bpy = sys.modules.get("bpy")
    old_argv = sys.argv[:]
    sys.modules["bpy"] = fake_bpy
    sys.argv = ["prog", "--", "/tmp/out.blend"]
    try:
        from core.axis_scene import load_axis_scene
        dst, r, m, me, V, n, H, lo, part = load_axis_scene()
    finally:
        sys.argv = old_argv
        if old_bpy is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = old_bpy
    assert dst == "/tmp/out.blend"
    assert r is rig and m is mesh and me is mesh.data
    assert n == 3
    assert V.tolist() == [[0.0, 0.0, 1.0], [1.0, 0.0, 2.0], [2.0, 0.0, 3.0]], V
    assert H == 2.0 and lo == 1.0
    assert part.tolist() == [1, 2, 1]


CASES = [("主臂/主臂/主网格/rest 顶点/高度/part", test_load_axis_scene_context)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("axis_scene 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
