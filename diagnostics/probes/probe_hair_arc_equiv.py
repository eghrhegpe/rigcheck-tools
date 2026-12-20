# -*- coding: utf-8 -*-
"""probe_hair_arc_equiv.py — hair_arc 合并的等价性（4 份旧实现 → 1 份）。

旧的四处写法：
  hair_bind.pos_fn(pts) -> pos(u)         模块级闭包，只吃标量
  hair_bind.arc_param(pts, P)             模块级
  hair_bind2.arc_param / hair_bind2.pos_at 模块级（pos_at 吃数组）
  hair_lock: 函数内 `def pos(u)` 与 `def arc_param(P)`，读外层 pts/cum/seglen/total

证明：从 BASE 取回每个旧定义（内层的用 ast.unparse 包成工厂函数，外层量按原样重算），
在同一批随机折线/顶点上比**逐位相等**；退化脊线（全点重合）单独一条，记账为语义变化。

用法：python3 probe_hair_arc_equiv.py [--base <commit>]
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import argparse
import ast
import subprocess
import sys

import numpy as np

from hair import hair_arc

DEF = "HEAD"


def _src(base, f):
    out = run_capture(["git", "show", "%s:%s" % (base, f)]).stdout
    if not out:
        raise SystemExit("取不到 %s:%s" % (base, f))
    return out


def _module_func(base, f, name):
    tree = ast.parse(_src(base, f))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"np": np}
    exec(compile(ast.Module(body=[node], type_ignores=[]), f, "exec"), ns)
    return ns[name]


def _nested(base, f, outer, inner_names):
    """内层定义：unparse 后塞进工厂，外层量按旧文件里的原样算式重算。"""
    tree = ast.parse(_src(base, f))
    defs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in inner_names]
    assert len(defs) == len(inner_names), (f, [d.name for d in defs])
    body = "\n".join(ast.unparse(d).replace("\n    ", "\n    ") for d in defs)
    # 外层量：hair_lock 里的原式（注意 total=cum[-1] 没有 1e-9 保护，退化时就是 inf/nan）
    pre = ("    seglen = np.linalg.norm(np.diff(pts, axis=0), axis=1)\n"
           "    cum = np.concatenate([[0], np.cumsum(seglen)]); total = cum[-1]\n")
    src = "def _factory(pts):\n" + pre + "%s\n    return %s\n" % (
        "\n".join("    " + ln for ln in body.splitlines()), ", ".join(inner_names))
    ns = {"np": np}
    exec(compile(src, f + "::inner", "exec"), ns)
    return ns["_factory"]


def ridge(rng, n=6):
    """一条弯曲脊线（等弧长附近有折角，能压到 dist<best 的比较分支）。"""
    return np.cumsum(rng.normal(size=(n, 3)) * 0.08, axis=0) + rng.normal(size=3)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEF)
    a = ap.parse_args(argv)

    old_pf = _module_func(a.base, "hair_bind.py", "pos_fn")
    old_arc_bind = _module_func(a.base, "hair_bind.py", "arc_param")
    old_arc_b2 = _module_func(a.base, "hair_bind2.py", "arc_param")
    old_pos_at = _module_func(a.base, "hair_bind2.py", "pos_at")
    lock = _nested(a.base, "hair_lock.py", "build", ["pos", "arc_param"])

    rng = np.random.default_rng(20261211)
    n_cmp = fail = 0
    us = np.array([-0.5, 0.0, 1e-9, 0.25, 1 / 3, 0.5, 0.75, 1.0, 1.5])
    for _ in range(60):
        pts = ridge(rng)
        P = np.vstack([pts.mean(0) + rng.normal(size=3) * 0.3 for _ in range(24)])
        lock_pos, lock_arc = lock(pts)

        # ① 标量取点：三份旧实现 + 新实现
        for u in us:
            ref = np.asarray(old_pf(pts)(u))
            for nm, got in (("bind.pos_fn", np.asarray(old_pf(pts)(u))),
                            ("b2.pos_at", np.asarray(old_pos_at(pts, u))),
                            ("lock.pos", np.asarray(lock_pos(u))),
                            ("hair_arc.pos_at", np.asarray(hair_arc.pos_at(pts, u)))):
                n_cmp += 1
                if not np.array_equal(got, ref):
                    fail += 1
                    print("FAIL 标量 u=%.4f %s" % (u, nm))

        # ② 数组取点：旧三份都是标量版（int(np.floor(f)) 遇数组直接抛），
        #    新实现向量化后必须等于"逐个标量调旧实现"的拼装结果
        arr = np.vstack([np.asarray(old_pos_at(pts, u)) for u in us])
        n_cmp += 1
        if not np.array_equal(hair_arc.pos_at(pts, us), arr):
            fail += 1; print("FAIL 数组取点（应与逐标量拼装逐位相同）")

        # ③ 弧长参数：三份旧实现 + 新实现
        ref = old_arc_bind(pts, P)
        for nm, got in (("b2.arc_param", old_arc_b2(pts, P)),
                        ("lock.arc_param", lock_arc(P)),
                        ("hair_arc.arc_param", hair_arc.arc_param(pts, P))):
            n_cmp += 1
            if not np.array_equal(got, ref):
                fail += 1
                print("FAIL arc %s maxΔ=%.3e" % (nm, np.max(np.abs(got - ref))))

    # ④ 退化脊线（显式语义变化，不算失败）
    deg = np.zeros((5, 3))
    q = np.ones((4, 3))
    lock_pos, lock_arc = lock(deg)
    new_arc = hair_arc.arc_param(deg, q)
    lock_v = lock_arc(q)
    print("DEGENERATE 脊线总长 0：lock 旧=%s → 新=%s（语义变化：nan/inf 变 0，实测输入不触发）"
          % ("nan/inf" if not np.all(np.isfinite(lock_v)) else "finite", np.unique(new_arc)))

    print("RESULT {\"comparisons\": %d, \"fail\": %d}" % (n_cmp, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
