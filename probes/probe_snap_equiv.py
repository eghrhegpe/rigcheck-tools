# -*- coding: utf-8 -*-
"""probe_snap_equiv.py — `snap` 家族收敛的等价性证据（Blender 内跑）

`snap` 有 4 种语义：世界坐标数组 / 局部坐标数组 / 多件 dict / 单件数组。
这里在同一份真资产上，把"旧写法（就地重算）"与"core.eval 唯一实现"逐元素比，
要求 **np.array_equal 完全相等**（不是近似）——都是 float32 源头，换实现不该动一位。

    blender -b -P _rigcheck/probe_snap_equiv.py -- <rig.glb>
"""
import sys

import bpy
import numpy as np

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, HERE)
from core.eval import vert_array, vert_map  # noqa: E402

_argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv
path = next((a for a in _argv if a.lower().endswith((".glb", ".blend", ".gltf"))), "")
if not path:
    print("SNAP_EQUIV 缺少资产路径：blender -b -P probe_snap_equiv.py -- <rig.glb>")
    sys.exit(2)
for o in list(bpy.data.objects):
    if o.type in ("MESH", "ARMATURE"):
        bpy.data.objects.remove(o, do_unlink=True)
print("SNAP_PATH", repr(path)); bpy.ops.import_scene.gltf(filepath=path)
mesh = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
ms = [o for o in bpy.context.scene.objects if o.type == "MESH"]


def old_world(o):
    dg = bpy.context.evaluated_depsgraph_get()
    e = o.evaluated_get(dg)
    me = e.to_mesh()
    a = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices])
    e.to_mesh_clear()
    return a


def old_local(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    a = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear()
    return a


def old_map(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for m in objs:
        e = m.evaluated_get(dg)
        me = e.to_mesh()
        out[m.name] = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices], dtype=np.float64)
        e.to_mesh_clear()
    return out


rows = []


def chk(tag, a, b):
    if isinstance(a, dict):
        same = set(a) == set(b) and all(np.array_equal(a[k], b[k]) for k in a)
        delta = max((float(np.max(np.abs(a[k] - b[k]))) for k in a if k in b), default=0.0)
        n = sum(len(v) for v in a.values())
    else:
        same = np.array_equal(a, b)
        delta = float(np.max(np.abs(a - b)))
        n = len(a)
    rows.append((tag, n, delta, "PASS" if same else "FAIL"))


chk("世界坐标数组", old_world(mesh), vert_array(mesh))
chk("局部坐标数组", old_local(mesh), vert_array(mesh, world=False))
chk("多件 dict", old_map(ms), vert_map(ms))

bad = sum(1 for r in rows if r[3] != "PASS")
print("SNAP_EQUIV objects=%d verts=%d" % (len(ms), len(mesh.data.vertices)))
for tag, n, d, v in rows:
    print("  %-14s n=%-6d maxΔ=%.2e  %s" % (tag, n, d, v))
print("VERDICT", "PASS" if bad == 0 else "FAIL")
sys.exit(0 if bad == 0 else 1)
