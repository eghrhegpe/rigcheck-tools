# -*- coding: utf-8 -*-
"""probe_helpers_equiv.py — 第六批三个"搬进 core"的助手，逐项对账（需 Blender）。

三件事各有一个独立读数，不共用一把尺：

1. `core.weight.read_weights`  —— 用**假对象**跑，完全不需要 Blender 网格：
   顶点组、缺失组、同名组、一顶点多组四种情形，逐元素比（不是近似）。
2. `core.geom.seg_dist` 被 7 处 mathutils 版 `seg`/`sd` 转发 —— 随机点比，
   报 max|Δ| 与 ulp；mathutils 是 float32，这层差是类型上限，不是算法差。
3. `riglib.pose_by_world` —— 真件上比 `matrix_basis` 四元数与蒙皮顶点：
   原四份副本各自还 `_clear`/`mute`/`_flush`，这里连"约束静音状态"一起比。
   （注：这一份是**并发会话**收进 riglib 的；本探针照样去验它，避免"谁收的都算数"）
   `core.pose.pose_by_world` 曾在本批写了一份，发现与 riglib 撞车后已删除——同一语义不能有两份。

用法：
    $RIGCHECK_BLENDER -b -P _rigcheck/probe_helpers_equiv.py -- <rig.glb>
默认 rig 用 /tmp/rebuild6/base3.glb（重建产物的 md5 应为 de2237ab…）。
"""
import os, tempfile
import math
import random
import struct
import sys
import types
from pathlib import Path
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent)); import limits as LIM

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


# ── 1 权重读取 ───────────────────────────────────────────────────────────────
def _fake_ob(groups, verts):
    """groups: [(name, index)]；verts: [[(group_index, weight), …], …]"""
    vg = [types.SimpleNamespace(name=n, index=i) for n, i in groups]
    vs = [types.SimpleNamespace(index=k, groups=[types.SimpleNamespace(group=g, weight=w) for g, w in gs])
          for k, gs in enumerate(verts)]
    return types.SimpleNamespace(vertex_groups=vg, data=types.SimpleNamespace(vertices=vs))


def _ref_read_w(ob, names):
    """改造前的实现（逐字抄自 breadth_ab.py@HEAD 之前）。"""
    idx = {g.name: g.index for g in ob.vertex_groups}
    n = len(ob.data.vertices)
    out = {nm: [0.0] * n for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in out.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    return out


def check_read_weights():
    from core.weight import read_weights
    cases = [
        ("常规", [("DEF-spine", 0), ("DEF-thigh.L", 2)], [[(0, 1.0)], [(0, .25), (2, .75)], [(2, 1.0)]]),
        ("缺失组", [("DEF-spine", 0)], [[(0, 1.0)], [], [(0, .5)]]),
        ("同名组", [("dup", 0), ("dup", 1)], [[(0, 1.0)], [(1, .4)], [(0, .2), (1, .8)]]),
        ("一顶点多组", [("a", 0), ("b", 1), ("c", 2)], [[(0, .1), (1, .2), (2, .3)], [], [(1, .9)]]),
    ]
    worst, bad = 0.0, 0
    for tag, groups, verts in cases:
        ob = _fake_ob(groups, verts)
        names = ["DEF-spine", "DEF-thigh.L", "dup", "a", "b", "c", "not_there"]
        got, want = read_weights(ob, names), _ref_read_w(ob, names)
        if set(got) != set(want):
            bad += 1
            print("  FAIL %-8s 键集 %s ≠ %s" % (tag, sorted(got), sorted(want)))
            continue
        for k in want:
            for x, y in zip(got[k], want[k]):
                worst = max(worst, abs(float(x) - float(y)))
            if list(map(float, got[k])) != want[k]:
                bad += 1
                print("  FAIL %-8s %s %s ≠ %s" % (tag, k, list(got[k]), want[k]))
        print("  %-8s 键 %d，最长 %d" % (tag, len(got), len(want[list(want)[0]]) if want else 0))
    print("READ_WEIGHTS maxΔ=%.1e 不符=%d  %s" % (worst, bad, "PASS" if bad == 0 else "FAIL"))
    return bad == 0


# ── 2 点-骨段距离（mathutils 副本 → core） ───────────────────────────────────
def _ref_seg(p, a, b):
    """改造前的 mathutils 版（seg / sd 逐字相同）。"""
    ab = b - a
    L2 = ab.length_squared
    if L2 < 1e-12:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / L2))
    return (p - (a + ab * t)).length


def check_seg():
    from mathutils import Vector
    from core.geom import seg_dist
    random.seed(20251211)
    worst, worst_ulp = 0.0, 0
    for _ in range(4000):
        a = Vector([random.uniform(-1, 1) for _ in range(3)])
        b = Vector([random.uniform(-1, 1) for _ in range(3)])
        p = Vector([random.uniform(-1, 1) for _ in range(3)])
        d0, d1 = _ref_seg(p, a, b), seg_dist(p, a, b)
        worst = max(worst, abs(d0 - d1))
        if d0:
            worst_ulp = max(worst_ulp, int(abs(d0 - d1) / max(abs(d0), 1e-30) / 1.1920929e-07))
    # 退化骨（a==b）单独钉：原实现按点距，不能被 1e-12 判成"除零"
    deg = Vector((0.3, -0.2, 0.1))
    d0, d1 = _ref_seg(Vector((1, 1, 1)), deg, deg), seg_dist(Vector((1, 1, 1)), deg, deg)
    print("SEG maxΔ=%.2e（%.0f ulp） 退化骨 Δ=%.2e  %s" % (
        worst, worst_ulp, abs(d0 - d1), "PASS" if worst < LIM.tol("float32") and abs(d0 - d1) < LIM.tol("float32") else "FAIL"))
    return worst < LIM.tol("float32") and abs(d0 - d1) < LIM.tol("float32")


# ── 3 世界系旋转摆骨头 ───────────────────────────────────────────────────────
def _ref_pose_by_world(arm, bone, rot, ps, pose_util):
    """改造前的实现（四份副本逐字相同）。"""
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    ps._clear(arm)
    pose_util.mute(pb)
    m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (m.inverted() @ rot @ m).to_quaternion()
    ps._flush()
    return True


def check_pose_by_world(rig):
    import bpy
    from mathutils import Matrix
    from core import pose_prims as ps
    from core import pose_util
    from riglib import pose_by_world
    from core.eval import vert_array

    arm = next(o for o in rig.objects if o.type == "ARMATURE")
    meshes = [o for o in rig.objects if o.type == "MESH"]
    bones = [b.name for b in arm.pose.bones][:6]
    worst_m, worst_v, mismatch = 0.0, 0.0, 0
    for bn in bones:
        for ang in (12.0, -25.0):
            rot = Matrix.Rotation(math.radians(ang), 3, "X")
            ok0 = _ref_pose_by_world(arm, bn, rot, ps, pose_util)
            q0 = arm.pose.bones[bn].rotation_quaternion.copy()
            mute0 = tuple(c.mute for c in getattr(arm.pose.bones[bn], "constraints", []))
            v0 = {m.name: vert_array(m) for m in meshes}
            ok1 = pose_by_world(arm, bn, rot)
            q1 = arm.pose.bones[bn].rotation_quaternion.copy()
            mute1 = tuple(c.mute for c in getattr(arm.pose.bones[bn], "constraints", []))
            v1 = {m.name: vert_array(m) for m in meshes}
            if ok0 != ok1 or mute0 != mute1:
                mismatch += 1
            worst_m = max(worst_m, max(abs(a - b) for a, b in zip(q0, q1)))
            import numpy as np
            for k in v0:
                worst_v = max(worst_v, float(np.abs(v0[k] - v1[k]).max()))
            print("  %-16s %+5.0f° ok=%s→%s Δq=%.1e 静音同=%s"
                  % (bn, ang, ok0, ok1, max(abs(a - b) for a, b in zip(q0, q1)), mute0 == mute1))
    print("POSE_BY_WORLD maxΔq=%.2e maxΔvert=%.2e 不一致=%d  %s" % (
        worst_m, worst_v, mismatch, "PASS" if worst_m < LIM.tol("float32") and worst_v < LIM.tol("float32") and mismatch == 0 else "FAIL"))
    return worst_m < LIM.tol("float32") and worst_v < LIM.tol("float32") and mismatch == 0


# ── 4 静态归属（脚本式文件 import 就执行，不能靠 import 判归属） ──────────────
STATIC = {
    "core.geom":  ("seg_dist", ["rig_from_component.py", "rig_from_uvisland.py", "rig_from_obj.py",
                                "tools/weight/weight_sleeve_isolate.py", "papers/edge_forensics.py",
                                "papers/owner_dist_probe.py", "tests/test_snapshot.py"]),
    "core.weight": ("read_weights", ["tools/body/breadth_ab.py", "diagnostics/experiment/param_sweep.py", "weight_spatial.py"]),
    "core.rig": ("new_bone", ["rig_parts.py", "rig_min_full.py", "skirt_rig_min.py"]),
    "riglib": ("pose_by_world", ["mesh/mesh_long_edge_cut.py", "tools/weight/weight_procedural_probe.py",
                                 "weight_bind_probe.py", "weight_fix_probe.py"]),
}


def check_static():
    """AST 判归属：调用方必须 from <core> import <sym>，且本文件里不再有同名 def。

    为什么不 import：这些脚本是脚本式写法，模块级就跑 parse_kv_argv，import 会直接退出。
    """
    import ast
    bad = []
    for mod, (sym, files) in STATIC.items():
        for f in files:
            tree = ast.parse((HERE / f).read_text(encoding="utf-8"))
            imported, defined = False, False
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and n.module == mod:
                    if any(a.name == sym for a in n.names):   # 允许 as 别名（seg / weights / _dist）
                        imported = True
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == sym:
                    defined = True
            if not imported or defined:
                bad.append("%s: %s import=%s 本地 def=%s" % (f, mod + "." + sym, imported, defined))
    for f, why in ((b.split(":")[0], b) for b in bad):
        print("  FAIL", why)
    print("STATIC 归属 %d 处，坏 %d  %s" % (
        sum(len(v[1]) for v in STATIC.values()), len(bad), "PASS" if not bad else "FAIL"))
    return not bad


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ok = check_read_weights()
    ok = check_seg() and ok
    ok = check_static() and ok
    rig_path = argv[0] if argv else os.path.join(tempfile.gettempdir(), "rebuild6", "base3.glb")
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=rig_path)
    print("\n== POSE 用件 %s" % rig_path)
    ok = check_pose_by_world(bpy.data) and ok
    print("\nVERDICT", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
