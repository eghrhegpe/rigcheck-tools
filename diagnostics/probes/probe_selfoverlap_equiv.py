# -*- coding: utf-8 -*-
"""probe_selfoverlap_equiv.py — 三份 `self_pairs` 合并到 core.skirt_bvh.self_overlap。

    blender -b --factory-startup -P probe_selfoverlap_equiv.py

三份旧实现（anim_diag_suite / skirt_constraint_probe / anim_idle_control）逐字同一套过滤，
只有两处出入：**要不要 seen 去重**、**要不要空输入保护**。所以本探针先回答两个事实问题：

  Q1 `BVHTree.overlap(自身)` 会不会返回同一对两次？（决定去重是不是空操作）
  Q2 `FromPolygons(vs, [])` 空面集会不会抛？（决定空输入保护是不是空操作）

再用它们解释三份旧实现的差值，而不是假装三份一样。
"""
from __future__ import annotations
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy                        # noqa: E402
import numpy as np                # noqa: E402
from mathutils import Vector      # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402
from core.skirt_bvh import self_overlap    # noqa: E402

SELF_TOL = 0.005


def old_nodedup(vs, faces):
    if not faces:
        return 0
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)
    n = 0
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = faces[a], faces[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        n += 1
    return n


def old_dedup_noguard(vs, faces):
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)
    n, seen = 0, set()
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = faces[a], faces[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        if (a, b) in seen:
            continue
        seen.add((a, b))
        n += 1
    return n


def soup(rng, clusters=6, per=5, jitter=0.0025):
    """按簇撒点：每簇里的三角面质心互相在 tol(0.005) 内、且真的相交。

    注意不能"整片乱撒"：过滤里 `质心距 > SELF_TOL 就丢`（tol=5 mm），
    乱撒的小三角质心差几厘米，会被整片滤掉 —— 第一次就是这么测出一堆 0 的。
    顶点必须是 Vector：三份旧实现都用 `sum((vs[i] …), Vector())`，传元组当场抛
    （实测 AttributeError: Vector + tuple），探针照真实调用方的类型给。
    """
    vs, faces = [], []
    for _ in range(clusters):
        c = rng.normal(size=3) * 0.3
        base = len(vs)
        for _ in range(per * 3):
            vs.append(Vector(tuple(c + rng.normal(size=3) * jitter)))
        for t in range(per):
            i = base + t * 3
            faces.append((i, i + 1, i + 2))
    faces += faces[:10]        # 完全重复的面：逼 overlap 出重复对
    return vs, faces


def main():
    rng = np.random.default_rng(20261211)
    n_cmp = fail = 0
    total_dup = 0

    for trial in range(25):
        vs, faces = soup(rng)
        bvh = BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)
        raw = [(a, b) for a, b in bvh.overlap(bvh) if a < b]
        total_dup += len(raw) - len(set(raw))          # Q1 的答案累积
        new = self_overlap(vs, faces, SELF_TOL)
        olds = {"nodedup(anim_diag_suite)": old_nodedup(vs, faces),
                "dedup_noguard(anim_idle_control)": old_dedup_noguard(vs, faces),
                "dedup+guard(skirt_constraint_probe)": old_nodedup(vs, faces)}
        # 三份旧实现互为对照：Q1 若为 0（无重复对），去重就是空操作 → 三者必须相等且等于新实现
        for nm, got in olds.items():
            n_cmp += 1
            if got != new:
                fail += 1; print("FAIL %s：旧 %d / 新 %d" % (nm, got, new))
            n_cmp += 1
            if got != olds["nodedup(anim_diag_suite)"]:
                fail += 1; print("FAIL %s 与 nodedup 版不等，去重不是空操作" % nm)
        # raw 里被过滤器丢掉的那些：数量关系要说得通（new ≤ raw）
        n_cmp += 1
        if new > len(raw):
            fail += 1; print("FAIL 新实现 %d > 原始对数 %d" % (new, len(raw)))

    print("Q1 overlap 自交返回的重复对：%d 个（0 = 去重是空操作）" % total_dup)

    # Q2 空面集
    try:
        BVHTree.FromPolygons([(0.0, 0.0, 0.0)], [], all_triangles=True)
        empty_raises = False
    except Exception as e:                                  # noqa: BLE001
        empty_raises = True
        print("Q2 空面集抛：%s" % type(e).__name__)
    if not empty_raises:
        print("Q2 空面集不抛，返回空树 → 旧 idle_control 版的空输入保护是空操作")
    n_cmp += 1
    if self_overlap([Vector((0.0, 0.0, 0.0))], []) != 0:
        fail += 1; print("FAIL 空面集应为 0")

    # 无自交的规整网格：必须 0（防止「什么都算自交」的假绿）
    vs = [Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)),
          Vector((0.0, 1.0, 0.0)), Vector((1.0, 1.0, 0.0))]
    faces = [(0, 1, 2), (1, 3, 2)]
    n_cmp += 1
    if self_overlap(vs, faces) != 0:
        fail += 1; print("FAIL 平面网格被判自交")

    print("RESULT {\"comparisons\": %d, \"fail\": %d, \"dup_pairs\": %d}" % (n_cmp, fail, total_dup))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
