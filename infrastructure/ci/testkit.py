# -*- coding: utf-8 -*-
"""infrastructure/ci/testkit.py — 测试脚手架的**唯一实现**（扫本模块判定函数 → 逐条跑 → 报告 + 退出码）。

此前 25 个 `test_*.py` 各自抄一份 runner，差异只在四件事：扫哪个前缀、失败要不要中断、
末行怎么措辞、是逐条打还是攒到最后打。这四件事参数化之后只剩本文件一份实现。

四种协议（各自语义确实不同，所以是四个函数而不是一个带六个开关的函数）：

    sweep(...)          逐条跑，失败**不中断**，边跑边打 PASS/FAIL，末行 "n/N PASS"；
                        AssertionError 记 FAIL，其余异常照常抛出（真 bug 不该被吞成 FAIL）。
    sweep_collect(...)  逐条跑，失败**攒起来**，末行先给总数，再逐条列 "  × name → err"。
    sweep_or_raise(...) 逐条跑，失败**立即抛出**（不 catch），末行 "\\n<label> 判据 N 项全过"。
    run_cases(...)      显式 CASES 表 + 每例一个临时目录（fn(d)），末行 "n/N 过"。

统一约定：末行汇总、返回 0/1，调用方 `sys.exit(main())` 或 `raise SystemExit(main())`。

用法：

    from infrastructure.ci import testkit
    def main():
        return testkit.sweep(globals())                     # t_* → PASS/FAIL → r"n/N PASS"

调用方只要换掉自己那份循环，stdout 必须逐字节不变（`probe_testkit_equiv.py` 对 HEAD
与本地的每个文件做 stdout+exit 对比，Δ 非 0 即判红）。
"""
from __future__ import annotations
import os as _os, sys as _sys  # layout bootstrap
_rc_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
if _rc_ROOT not in _sys.path:
    _sys.path.insert(0, _rc_ROOT)

import tempfile
from pathlib import Path

__all__ = ["sweep", "sweep_collect", "sweep_or_raise", "sweep_fixed", "run_cases",
           "collect", "save_png"]


def collect(scope, prefix="t_"):
    """按名排序取本模块的判定函数：模块级可调用 + 本模块里 unittest.TestCase 子类的方法。

    2026-12-11 补第二类：此前只收模块级函数，于是「同一文件既写 `def test_x()` 又写
    `class XxxTest(unittest.TestCase)`」的写法里，类方法**一条都不跑**，而汇总只报模块级
    的条数——看起来全过。test_weight_rebind 就因此静默漏了 6 条（声明 34 / 自报 30 以外的
    另外几条也在别的文件里同样漏着）。名字统一成 `类名.方法名`，失败时能一眼看出是谁。
    """
    out = [(k, v) for k, v in sorted(scope.items())
           if k.startswith(prefix) and callable(v)]
    import inspect
    import unittest
    for k in sorted(scope):
        cls = scope.get(k)
        if not (inspect.isclass(cls) and issubclass(cls, unittest.TestCase)
                and cls is not unittest.TestCase):
            continue
        for m in sorted(dir(cls)):
            if not m.startswith(prefix):
                continue
            fn = getattr(cls, m, None)
            if not callable(fn) or getattr(fn, "__test__", True) is False:
                continue
            out.append((f"{k}.{m}", _as_case(cls, m)))
    return out


def _as_case(cls, meth):
    """把 TestCase 的一个方法包成无参可调用（setUp/tearDown 照 unittest 的顺序跑）。"""
    def run():
        inst = cls(meth)
        setup = getattr(inst, "setUp", None)
        teardown = getattr(inst, "tearDown", None)
        if setup:
            setup()
        try:
            getattr(inst, meth)()
        finally:
            if teardown:
                teardown()
    run.__name__ = f"{cls.__name__}_{meth}"
    return run


def sweep(scope, prefix="t_", *, ok="PASS {name}", bad="FAIL {name} -> {err}",
          summary="{n}/{total} PASS", catch=(AssertionError,), err_fmt=repr):
    """逐条跑、边跑边打、失败不中断。返回 1 表示有失败。"""
    fns = collect(scope, prefix)
    fails = 0
    for name, fn in fns:
        try:
            fn()
        except catch as e:
            fails += 1
            print(bad.format(name=name, err=err_fmt(e)))
            continue
        print(ok.format(name=name))
    print(summary.format(n=len(fns) - fails, total=len(fns), fails=fails))
    return 1 if fails else 0


def sweep_collect(scope, prefix="test_", *, summary="{n}/{total} 通过",
                  bad_line="  × {name} → {err}", catch_all=None):
    """逐条跑、静默收集失败，末行给总数，随后逐条列失败。"""
    fns = collect(scope, prefix)
    fail = []
    for name, fn in fns:
        try:
            fn()
        except AssertionError as e:
            fail.append(bad_line.format(name=name, err=e))
        except Exception as e:  # noqa: BLE001
            if catch_all is None:
                raise
            fail.append(catch_all.format(name=name, err=repr(e)))
    print(summary.format(n=len(fns) - len(fail), total=len(fns)))
    for line in fail:
        print(line)
    return 1 if fail else 0


def sweep_or_raise(scope, label, prefix="test_", *, utf8=True,
                   ok="ok  {name}", summary="\n{label} 判据 {total} 项全过"):
    """逐条跑、失败即抛（不 catch）。这类文件的契约是"全过或炸"，没有 FAIL 档。"""
    if utf8:
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    fns = collect(scope, prefix)
    for name, fn in fns:
        fn()
        print(ok.format(name=getattr(fn, "__name__", name)))
    print(summary.format(label=label, total=len(fns), n=len(fns)))
    return 0


def sweep_fixed(fns, *, utf8=True, ok="✓ {name}", bad="× {name}: {err}",
                summary="结果：{tail}", red="{n} 项红", green="全绿"):
    """显式用例表（不扫 globals），✓/× 逐条打，末行"结果：全绿 / N 项红"。

    与 `sweep()` 的差别是"跑哪些"由调用方写死：这几件测试的用例顺序与集合本身是契约，
    扫 globals 会把同文件里的辅助函数也扫进去。
    """
    if utf8:
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    badn = 0
    for fn in fns:
        try:
            fn()
        except AssertionError as e:
            badn += 1
            print(bad.format(name=fn.__name__, err=e))
            continue
        print(ok.format(name=fn.__name__))
    print(summary.format(tail=red.format(n=badn) if badn else green, n=badn, total=len(fns)))
    return 1 if badn else 0


def run_cases(cases, *, ok="  PASS {name}", bad_line="  FAIL {name}: {err}",
              summary="{n}/{total} 过"):
    """显式用例表 + 每例一个临时目录：用例签名是 fn(dir)。"""
    fails = 0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for fn in cases:
            try:
                fn(d)
            except AssertionError as e:
                fails += 1
                print(bad_line.format(name=fn.__name__, err=e))
                continue
            print(ok.format(name=fn.__name__))
    print(summary.format(n=len(cases) - fails, total=len(cases)))
    return 1 if fails else 0


def save_png(path, block=True, dx=0):
    """造一张 20×20 的测试 PNG：透明底 +（可选）一块白方块，`dx` 平移几像素。

    快照/机位测试要的是"图变了/没变"，不是真实渲染；像素级可控比渲染快两个数量级。
    """
    import numpy as _np
    from PIL import Image

    a = _np.zeros((20, 20, 4), _np.uint8)
    a[..., 3] = 255
    if block:
        a[6:12, 6 + dx:12 + dx, :3] = 255
    Image.fromarray(a, "RGBA").save(path)
    return str(path)


# ─────────────────────── 断言助手（新测试用这三个） ───────────────────────
# 背景：351 个 test_*.py 里有 17 组各自抄了一份断言助手，光 `check` 这个名
# 就有 4 种签名——比较期望值 / 布尔+计数 / 只有 cond 无 name / 布尔+即时打印。
# 运行时无害（每个文件独立进程），但同名不同义：读代码必须翻到定义才知道在比什么。
#
# 这里给三个语义明确的，新测试请用它们，别再自己抄一份：
#     eq(name, got, want)          比期望值，不等就记一条失败
#     cond(name, ok, detail="")    布尔条件
#     count(name, ok, tally)       布尔条件并累加到调用方的计数表
#
# 老文件不强制迁移：它们是能跑的，批量改 100 多个文件的风险远大于收益。
# 判据只有一条——同一个名字不该有两种意思。

def eq(name, got, want, fails=None):
    """期望值比较。`fails` 传调用方的失败列表（append 一条就记下）。"""
    if got != want:
        line = "%s: got %r, want %r" % (name, got, want)
        if fails is None:
            raise AssertionError(line)
        fails.append(line)


def cond(name, ok, detail="", fails=None):
    """布尔条件。detail 用于说清「哪个前提不成立」。"""
    if ok:
        return True
    line = "%s: 条件不成立 %s" % (name, detail) if detail else "%s: 条件不成立" % name
    if fails is None:
        raise AssertionError(line)
    fails.append(line)
    return False


def count(name, ok, tally):
    """布尔条件并累加到调用方的计数表：`tally` 是 {"pass": n, "fail": n} 这类 dict。"""
    key = "pass" if ok else "fail"
    tally[key] = tally.get(key, 0) + 1
    return ok
