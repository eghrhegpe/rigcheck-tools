# -*- coding: utf-8 -*-
"""probe_b15_helpers.py — 批15 四组「同名同体」合并的等价性。

    blender -b --factory-startup -P probe_b15_helpers.py

合并内容（旧体全部从 BASE 取回，注入同一套全局后与新实现同场比）：
  world_rot   glb_ruler.world_rot  → core.xform.world_rot（core 里早有）
  sha16       face_crop / uv_iris_px / skeleton_readout → riglib.sha256_file(p, 16)
  longest_run edge_diff / vrt_report → core.geom.longest_run
  clean       skirt_batch_recheck / skirt_mode_qa → core.skirt_bvh.clear_weights(body, me, idxs)
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy                                # noqa: E402
import numpy as np                        # noqa: E402
import riglib                             # noqa: E402
from core.xform import world_rot as new_world_rot   # noqa: E402
from core.geom import longest_run as new_longest    # noqa: E402
from core.skirt_bvh import clear_weights                # noqa: E402
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent)); import limits as LIM

BASE = "HEAD"


def old(f, name, ns=None):
    src = run_capture(["git", "show", "%s:%s" % (BASE, f)], cwd=HERE).stdout
    tree = ast.parse(src)
    node = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == name)
    env = dict(np=np, hashlib=__import__("hashlib"))
    env.update(ns or {})
    exec(compile(ast.Module(body=[node], type_ignores=[]), f, "exec"), env)
    return env[name]


def main():
    n_cmp = fail = 0

    # ---- sha16：三份旧体 vs riglib.sha256_file(p,16)
    olds = [old("tools/uv/face_crop.py", "sha16"), old("uv_iris_px.py", "sha16"),
            old("bone/bone_skeleton_readout.py", "sha16")]
    with tempfile.TemporaryDirectory() as td:
        for i, size in enumerate((0, 1, 1000, 1 << 20, (1 << 20) + 7)):
            p = os.path.join(td, "f%d.bin" % i)
            with open(p, "wb") as fh:
                fh.write(os.urandom(size))
            ref = riglib.sha256_file(p, 16)
            for k, fn in enumerate(olds):
                n_cmp += 1
                if fn(p) != ref:
                    fail += 1; print("FAIL sha16 #%d size=%d" % (k, size))
            n_cmp += 1
            if len(ref) != 16:
                fail += 1; print("FAIL sha16 长度 %d" % len(ref))

    # ---- longest_run：两份旧体（floor / threshold 两个参数名）vs core.geom
    o_floor = old("tools/viewer/edge_diff.py", "longest_run")
    o_thr = old("tools/viewer/vrt_report.py", "longest_run")
    rng = np.random.default_rng(7)
    for _ in range(60):
        dev = np.round(rng.normal(size=rng.integers(5, 80)), 3)
        for lvl in (0.0, 0.5, 1.0, -0.5, 0.05):
            ref = new_longest(dev, lvl)
            for nm, fn in (("edge_diff", o_floor), ("vrt_report", o_thr)):
                n_cmp += 1
                if fn(dev, lvl) != ref:
                    fail += 1; print("FAIL longest_run %s lvl=%.2f" % (nm, lvl))
    n_cmp += 1
    if new_longest(np.array([0.1] * 5), 0.05) != 5:
        fail += 1; print("FAIL longest_run 全超限应为 5")

    # ---- world_rot：旧体 vs core.xform（造一根骨，摆个角度）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.armature_add()
    arm = bpy.context.object
    arm.pose.bones[0].rotation_mode = "XYZ"
    arm.pose.bones[0].rotation_euler = (0.3, -0.2, 0.5)
    bpy.context.view_layer.update()
    o_wr = old("glb_ruler.py", "world_rot")
    bone = arm.pose.bones[0].name
    a, b = o_wr(arm, bone), new_world_rot(arm, bone)
    n_cmp += 1
    if max(abs(a[i][j] - b[i][j]) for i in range(3) for j in range(3)) > 0:
        fail += 1; print("FAIL world_rot 逐元素不等")
    # 静止姿态应为单位阵
    arm.pose.bones[0].rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    I = new_world_rot(arm, bone)
    n_cmp += 1
    if max(abs(I[i][j] - (1 if i == j else 0)) for i in range(3) for j in range(3)) > LIM.tol("float32"):
        fail += 1; print("FAIL world_rot 静止姿态不是单位阵")

    # ---- clear_weights：旧 clean()（读全局）vs 新函数（显式传参）
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=4, y_subdivisions=4)
    body = bpy.context.object
    me = body.data
    g1 = body.vertex_groups.new(name="g1")
    g2 = body.vertex_groups.new(name="g2")
    idxs = list(range(len(me.vertices)))
    for i in idxs:
        g1.add([i], 0.5, "REPLACE")
        g2.add([i], 1.0, "REPLACE")

    def weight_snapshot():
        return [(i, sorted((g.group, round(g.weight, 6)) for g in me.vertices[i].groups)) for i in idxs]

    o_clean = old("skirt_batch_recheck.py", "clean", dict(body=body, me=me, skirtV=idxs))
    o_clean()
    after_old = weight_snapshot()
    n_cmp += 1
    if any(gs for _, gs in after_old):
        fail += 1; print("FAIL 旧 clean 没清干净")

    for i in idxs:                         # 重新上权重，跑新实现
        g1.add([i], 0.5, "REPLACE")
        g2.add([i], 1.0, "REPLACE")
    clear_weights(body, me, idxs)
    n_cmp += 1
    if weight_snapshot() != after_old:
        fail += 1; print("FAIL clear_weights 与旧 clean 结果不同")

    print("RESULT {\"comparisons\": %d, \"fail\": %d}" % (n_cmp, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
