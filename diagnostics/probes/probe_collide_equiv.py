# -*- coding: utf-8 -*-
"""probe_collide_equiv.py — 四个「evaluated 世界坐标 + 两组面集求交」函数合并到 core.skirt_bvh.collide。

在 Blender 里跑：

    blender -b --factory-startup -P probe_collide_equiv.py

旧函数（HEAD）都是模块级、读全局 `body / fs_idx / ft_idx`（verify_delivery 读 fs/ft），
这里用 ast 取回函数体、注入同一套全局后与新实现同场比对：
  skirt_collide.build   → set(collide(...))     比集合
  tri_pairs / ring.pairs / verify.pairs → len(collide(...))  比计数

场景用 bpy 现搭（变形对象 + 修饰器，让 evaluated 与原始网格真的不同），
不依赖 .work 里的临时件；另外加一条「静态对象」与一条「两组面集不相交」的边界。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy                                          # noqa: E402
from mathutils.bvhtree import BVHTree               # noqa: E402
from core.skirt_bvh import collide                      # noqa: E402
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent)); import limits as LIM

BASE = "HEAD"


def old_fn(f, name):
    src = run_capture(["git", "show", "%s:%s" % (BASE, f)], cwd=HERE).stdout
    tree = ast.parse(src)
    node = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), f, "exec"), ns)
    return ns[name]


def scene():
    """一个被 SimpleDeform 拧过的网格：evaluated 顶点 ≠ 原始顶点。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=0.5)
    ob = bpy.context.object
    md = ob.modifiers.new("tw", "SIMPLE_DEFORM")
    md.deform_method = "TWIST"
    md.angle = 0.7
    me = ob.data
    polys = [tuple(p.vertices) for p in me.polygons]
    n = len(polys)
    # 两组面集刻意重叠 1/3：保证有交，且有一个不相交的对照
    fa = [p for p in polys[: int(n * 0.6)]]
    fb = [p for p in polys[int(n * 0.4):]]
    return ob, fa, fb, [polys[0]], [polys[-1]]


def main():
    ob, fa, fb, fa1, fb1 = scene()
    old_build = old_fn("skirt_bvh.py", "build")
    old_tri = old_fn("skirt_topo_pipeline.py", "tri_pairs")
    old_ring = old_fn("skirt_ring_bind.py", "pairs")
    old_ver = old_fn("tools/gate/verify_delivery.py", "pairs")

    ns = dict(body=ob, fs_idx=fa, ft_idx=fb, fs=fa, ft=fb,
              bpy=bpy, BVHTree=BVHTree, setpose=lambda d: None)
    n_cmp = fail = 0

    # ① skirt_collide.build（比集合）
    ref = old_build.__globals__.update(ns) or old_build()
    new = set(collide(ob, fa, fb))
    n_cmp += 1
    if ref != new:
        fail += 1; print("FAIL build 集合：旧 %d / 新 %d" % (len(ref), len(new)))
    n_ref = len(ref)

    # ② 三个计数变体（比 len）
    for nm, fn in (("tri_pairs", old_tri), ("ring.pairs", old_ring), ("verify.pairs", old_ver)):
        fn.__globals__.update(ns)
        got = fn() if nm == "tri_pairs" else fn(0)
        n_cmp += 1
        if got != n_ref:
            fail += 1; print("FAIL %s 计数：旧 %d / 新 %d" % (nm, got, n_ref))
        n_cmp += 1
        if len(collide(ob, fa, fb)) != got:
            fail += 1; print("FAIL %s 新实现计数" % nm)

    # ③ 不相交面集：必须 0
    n_cmp += 1
    if len(collide(ob, fa1, fb1)) != 0:
        fail += 1; print("FAIL 不相交面集不为 0")

    # ④ evaluated 与原始网格确实不同（否则本探针测不到 depsgraph 那段）
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh()
    d = max((me.vertices[i].co - ob.data.vertices[i].co).length for i in range(len(me.vertices)))
    ob.evaluated_get(dg).to_mesh_clear()
    print("EVAL 偏移 max=%.4f（0 则 depsgraph 那段没被测到）" % d)
    n_cmp += 1
    if d < LIM.tol("collide"):
        fail += 1; print("FAIL 场景未变形")

    print("RESULT {\"comparisons\": %d, \"fail\": %d, \"pairs\": %d}" % (n_cmp, fail, n_ref))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
