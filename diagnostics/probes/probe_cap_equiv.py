# -*- coding: utf-8 -*-
"""probe_cap_equiv.py — cap_hair / hair_cap 合并到 shell_key.cap_top 的等价性。

两处副本（build_head_crop.cap_hair、build_head_crop_shells.hair_cap）函数体逐字同义、
仅缩进与空白不同。合并后唯一实现在 shell_key.cap_top，两文件改成同名别名。

证明方式：从 git（BASE，两文件尚含原函数体的那次提交）取回旧函数体，与新实现
在**同一批网格、同一组 y_min**上跑，比较返回的面索引列表是否逐元素相同。
网格是合成的（盒壳 / 嵌套壳 / 单壳 / 全裁 / 半边），不依赖 .work 里的临时件。

用法：python3 probe_cap_equiv.py [--base <commit>]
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

from shell import shell_key

DEF = "HEAD"          # 改造未提交时用 HEAD；已提交则改钉 <提交>~1


def old_funcs(base):
    out = {}
    for f, name in (("tools/rig/build_head_crop.py", "cap_hair"),
                    ("tools/rig/build_head_crop_shells.py", "hair_cap")):
        src = run_capture(["git", "show", "%s:%s" % (base, f)], cwd=shell_key.ROOT
                             if hasattr(shell_key, "ROOT") else ".").stdout
        if not src:
            raise SystemExit("取不到 %s:%s，检查 --base" % (base, f))
        tree = ast.parse(src)
        node = next(n for n in tree.body
                    if isinstance(n, ast.FunctionDef) and n.name == name)
        ns = {"np": np, "shell_key": shell_key}
        exec(compile(ast.Module(body=[node], type_ignores=[]), f, "exec"), ns)
        out[name] = ns[name]
    return out


def box(y0, y1, s=0.1, n=2):
    """一个轴对齐盒壳：n×n×n 顶点的表面，返回 (V, F(三角))。"""
    xs = np.linspace(-s, s, n)
    ys = np.linspace(y0, y1, n)
    zs = np.linspace(-s, s, n)
    V = np.array([[x, y, z] for x in xs for y in ys for z in zs])
    idx = lambda i, j, k: i * n * n + j * n + k
    F = []
    for j in (0, n - 1):                       # y 上下面
        for i in range(n - 1):
            for k in range(n - 1):
                a, b, c, d = idx(i, j, k), idx(i + 1, j, k), idx(i + 1, j, k + 1), idx(i, j, k + 1)
                F += [(a, b, c), (a, c, d)]
    for i in (0, n - 1):                       # x 侧面
        for j in range(n - 1):
            for k in range(n - 1):
                a, b, c, d = idx(i, j, k), idx(i, j + 1, k), idx(i, j + 1, k + 1), idx(i, j, k + 1)
                F += [(a, b, c), (a, c, d)]
    for k in (0, n - 1):                       # z 侧面
        for i in range(n - 1):
            for j in range(n - 1):
                a, b, c, d = idx(i, j, k), idx(i, j + 1, k), idx(i + 1, j + 1, k), idx(i + 1, j, k)
                F += [(a, b, c), (a, c, d)]
    return V, F


def merge(*parts):
    V, F, off = [], [], 0
    for v, f in parts:
        V.append(v)
        # parse_obj 的面是 ([顶点索引...], [纹理索引...]) 二元组，且索引是 **list**：
        # 旧实现里 `V[f[0]]` 靠 list 才被当花式索引（tuple 会被当多维下标），这里必须照抄
        F += [([a + off, b + off, c + off], []) for a, b, c in f]
        off += len(v)
    return np.vstack(V), F


def cases():
    low = box(0.00, 0.30)
    mid = box(0.30, 0.55)
    top = box(0.70, 1.00, s=0.08, n=3)
    one = box(0.65, 0.90, n=4)
    return {
        "单壳": (one,),
        "上下两壳": (mid, top),
        "三壳含低壳": (low, mid, top),
        "贴边 y=0.70": (box(0.699, 0.90), box(0.0, 0.698)),
        "全裁": (box(0.0, 0.5),),
        "多壳网格": (low, low, mid, top),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEF)
    a = ap.parse_args(argv)
    olds = old_funcs(a.base)
    yrs = (0.70, 0.50, 0.90, 0.0)
    n_cmp = fail = 0
    for cname, parts in cases().items():
        V, F = merge(*parts)
        for ym in yrs:
            ref = olds["cap_hair"](V, F, ym)
            for nm, fn in (("cap_hair", olds["cap_hair"]),
                           ("hair_cap", olds["hair_cap"]),
                           ("cap_top", shell_key.cap_top)):
                got = fn(V, F, ym)
                n_cmp += 1
                if list(got) != list(ref):
                    fail += 1
                    print("FAIL %s y_min=%.2f %s: %d 面 vs 参考 %d 面"
                          % (cname, ym, nm, len(got), len(ref)))
    print("RESULT {\"cases\": %d, \"comparisons\": %d, \"fail\": %d}"
          % (len(cases()), n_cmp, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
