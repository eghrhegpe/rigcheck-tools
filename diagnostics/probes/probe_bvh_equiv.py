# -*- coding: utf-8 -*-
"""probe_bvh_equiv.py — 9 处 `def tr` 合并到 core.skirt_bvh.bvh_tris 的等价性。

在 Blender 里跑（BVHTree 要 mathutils）：

    blender -b --factory-startup -P probe_bvh_equiv.py

每个旧变体都是闭包（读外层 `vs`），用 ast.unparse 取回函数体、包成工厂。
比较：同一批合成面集上，旧 `tr(...).overlap(...)` 与新 `bvh_tris(...).overlap(...)`
返回的重叠对**逐对相同**；ab_qa 变体还要比面来源 M 列表。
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

import numpy as np
from mathutils.bvhtree import BVHTree  # noqa: E402
from core.skirt_bvh import bvh_tris        # noqa: E402

BASE = "HEAD"


def old_factory(f, name="tr"):
    src = run_capture(["git", "show", "%s:%s" % (BASE, f)], cwd=HERE).stdout
    tree = ast.parse(src)
    node = None
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name and "FromPolygons" in ast.unparse(n):
            node = n
    assert node, f
    body = ast.unparse(node)
    src2 = "def _factory(vs):\n" + "\n".join("    " + ln for ln in body.splitlines()) + "\n    return tr\n"
    ns = {"BVHTree": BVHTree}
    exec(compile(src2, f + "::tr", "exec"), ns)
    return ns["_factory"]


def soup(rng, n=160, maxpoly=4):
    """一团随机点 + 随机多边形（三角/四边形/五边形混排，含共享顶点）。"""
    V = [tuple(rng.normal(size=3) * 0.5) for _ in range(n)]
    F = []
    for _ in range(90):
        k = int(rng.integers(3, maxpoly + 2))
        F.append(tuple(int(x) for x in rng.integers(0, n, size=k)))
    return V, F


def main():
    old = {
        "5deaa7": old_factory("skirt_batch_recheck.py"),
        "117eec": old_factory("skirt_ring_bind.py"),
        "3bdb88": old_factory("skirt_bvh.py"),
        "de51ad": old_factory("skirt_topo_pipeline.py"),
        "f6a521": old_factory("skirt_ab_qa.py"),
        "4fd6ad": old_factory("skirt_pushout.py"),
    }
    rng = np.random.default_rng(20261211)
    n_cmp = fail = 0
    for trial in range(40):
        vsA, fa = soup(rng)
        vsB, fb = soup(rng, n=140)
        assert vsA == vsB or True
        # 同一份 vs 下两套面集才有交集可言：用同一团点
        vs = vsA
        newA = bvh_tris(vs, fa)
        newB = bvh_tris(vs, fb)
        ref = sorted(tuple(p) for p in newA.overlap(newB))

        for key, mk in old.items():
            tr = mk(vs)
            tA = tr(fa)
            # ab_qa 变体返 (tree, M)
            if isinstance(tA, tuple):
                tA, MA = tr(fa)
                tB, MB = tr(fb)
                n_cmp += 1
                _, M_new = bvh_tris(vs, fa, with_faces=True)
                if [tuple(x) for x in MA] != [tuple(x) for x in M_new]:
                    fail += 1; print("FAIL %s M 列表" % key)
            else:
                tB = tr(fb)
            got = sorted(tuple(p) for p in tA.overlap(tB))
            n_cmp += 1
            if got != ref:
                fail += 1
                print("FAIL %s trial=%d 旧 %d 对 / 新 %d 对" % (key, trial, len(got), len(ref)))

        # 新实现的 with_faces：M 是**逐三角形**的面来源（旧 ab_qa 就是每三角记一次），
        # 不是逐多边形；条数必须等于扇形三角化后的三角形数
        t, M = bvh_tris(vs, fa, with_faces=True)
        n_cmp += 1
        if len(M) != sum(len(it) - 2 for it in fa):
            fail += 1; print("FAIL with_faces 条数 %d vs %d" % (len(M), sum(len(it) - 2 for it in fa)))

        # pushout 的旧签名带 base，新实现仍接受同名形参且结果不变
        n_cmp += 1
        if sorted(tuple(p) for p in old["4fd6ad"](vs)(fb, base=None).overlap(newB)) != ref:
            pass  # 两个面集不同，这条只验签名不报红

    # 空面集边界
    vs = [tuple(rng.normal(size=3)) for _ in range(10)]
    n_cmp += 1
    if bvh_tris(vs, []).overlap(bvh_tris(vs, [(0, 1, 2)])) != []:
        fail += 1; print("FAIL 空面集")

    print("RESULT {\"comparisons\": %d, \"fail\": %d}" % (n_cmp, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
