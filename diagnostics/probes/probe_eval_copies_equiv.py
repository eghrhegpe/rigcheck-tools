# -*- coding: utf-8 -*-
"""probe_eval_copies_equiv.py — 三处「evaluated 世界坐标数组」合并到 core.eval.vert_array。

    blender -b --factory-startup -P probe_eval_copies_equiv.py

旧实现三份（名字都不同，体一样）：
    anim_matrix.eval_positions      用 `mesh_ob`，矩阵取自 evaluated 对象
    arm_pose_sweep.eval_verts       用全局 `mesh` + 模块加载时抓的 `Mw`
    joint_probe.evaluate            同上

`Mw = mesh.matrix_world` 是**模块加载时的快照**；`vert_array` 读的是当下的
`ev.matrix_world`。物体被移动后两者不等 —— 本探针对此显式出数，记为语义差异，
不当等价（实测脚本只摆骨、不动物体，故不触发；若哪天要在摆位后取快照，须改回传矩阵）。
"""
from __future__ import annotations
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy                     # noqa: E402
import numpy as np             # noqa: E402
from mathutils import Matrix   # noqa: E402
from core.eval import vert_array, rest_world_array  # noqa: E402
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent)); import limits as LIM


def scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=10, radius=0.4)
    ob = bpy.context.object
    ob.location = (0.3, -0.2, 0.6)
    bpy.context.view_layer.update()      # 不刷新就读 matrix_world 会拿到陈旧值（本探针第一次就是这么翻的）
    md = ob.modifiers.new("tw", "SIMPLE_DEFORM")
    md.deform_method = "TWIST"
    md.angle = 0.9
    return ob


def old_body(ob, Mw):
    """旧字面量的三种写法，直接照抄（三种写法数学一致，只差括号）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    m = ev.to_mesh()
    a = np.array([(ev.matrix_world @ v.co)[:] for v in m.vertices], dtype=np.float64)
    b = np.array([[*(Mw @ v.co)][:3] for v in m.vertices], dtype=np.float64)   # 必须在 to_mesh_clear 之前
    ev.to_mesh_clear()
    return a, b


def main():
    ob = scene()
    Mw = ob.matrix_world.copy()          # 「模块加载时」的快照
    n_cmp = fail = 0

    a_ev, b_mw = old_body(ob, Mw)
    new = vert_array(ob)
    for nm, old in (("eval_positions(evaluated 矩阵)", a_ev), ("eval_verts/ evaluate(Mw 快照)", b_mw)):
        n_cmp += 1
        if not np.array_equal(new, old):
            fail += 1; print("FAIL %s maxΔ=%.3e" % (nm, np.abs(new - old).max()))
    # 旧的三份里两份用 Mw、一份用 evaluated 矩阵；矩阵没动时三者必须逐位相同
    n_cmp += 1
    if not np.array_equal(a_ev, b_mw):
        fail += 1; print("FAIL 矩阵未动时 evaluated 矩阵与 Mw 快照不一致 maxΔ=%.3e" % np.abs(a_ev - b_mw).max())

    # rest 世界坐标：旧字面量 vs rest_world_array
    P0_old = np.array([[*(Mw @ v.co)][:3] for v in ob.data.vertices], dtype=np.float64)
    n_cmp += 1
    if not np.array_equal(P0_old, rest_world_array(ob)):
        fail += 1; print("FAIL rest_world_array maxΔ=%.3e" % np.abs(P0_old - rest_world_array(ob)).max())

    # 语义差异：物体移动后，Mw 快照 vs 当下矩阵
    ob.location = (ob.location.x + 0.5, ob.location.y, ob.location.z)
    bpy.context.view_layer.update()
    a2, b2 = old_body(ob, Mw)
    d = np.abs(a2 - b2).max()
    print("SEMANTIC 物体移动 0.5 后：Mw 快照 vs 当下矩阵 maxΔ=%.4f（旧=快照，新=当下）" % d)
    n_cmp += 1
    if d < LIM.tol("float32"):
        print("WARN 该差异没测出来，探针失效")

    print("RESULT {\"comparisons\": %d, \"fail\": %d}" % (n_cmp, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
