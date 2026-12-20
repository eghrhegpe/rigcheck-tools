# -*- coding: utf-8 -*-
"""DELIVER_STEP_SPECS（交付步骤表）的约束测试。

步骤从 cmd_deliver 的 5 段手写 if 收敛成「表 + 执行器」后，最容易坏的是
表与执行体脱节：加了 spec 没加 handler、顺序与 DELIVER_CHAIN 对不上、
dry-run 计划不再按 ≥3 段拆。这里用纯函数断言锁住这些不变量。
"""
from __future__ import annotations

import ast
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run as R
from rigcheck_tools import DELIVER_CHAIN


def test_steps_derived_from_specs():
    names = tuple(s["name"] for s in R.DELIVER_STEP_SPECS)
    assert names == R.DELIVER_STEPS, (names, R.DELIVER_STEPS)
    assert names == ("split", "gate", "bind", "deform", "anim")
    assert len(set(names)) == len(names), names


def test_report_keys_match_chain():
    spec = {s["name"]: s["report"] for s in R.DELIVER_STEP_SPECS}
    for c in DELIVER_CHAIN:
        assert c["role"] in spec, c
        assert spec[c["role"]] == c["report"], (c["role"], spec[c["role"]], c["report"])
    assert "bind" in spec and "split" in spec


def test_handlers_exist_for_each_step():
    """每个 spec 必须有同名的 _step_<name> 闭包，否则执行循环 KeyError。"""
    tree = ast.parse((HERE / "workflows" / "delivery" / "delivery.py").read_text(encoding="utf-8"))
    fn_names = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    missing = [s["name"] for s in R.DELIVER_STEP_SPECS if ("_step_" + s["name"]) not in fn_names]
    assert not missing, missing


def test_scope_plan_reads_spec_order():
    """任意 from/to：跑 = hi-lo+1 步、之前复用、之后不需要、末步按 hi 判是否固化。"""
    steps = R.DELIVER_STEPS
    reps = {k: pathlib.Path("/nonexistent/a_%s.json" % k) for k in steps}
    for lo in range(len(steps)):
        for hi in range(lo, len(steps)):
            lines = R._scope_plan("a", lo, hi, reps, pathlib.Path("/tmp"), "")
            body = "\n".join(lines[:-1])
            assert body.count(" 跑") == hi - lo + 1, (lo, hi, body)
            assert lines[-1].strip().startswith("末步："), lines[-1]
            if hi == len(steps) - 1:
                assert "固化 asset.json" in lines[-1] and "不固化" not in lines[-1]
            else:
                assert f"停在 {steps[hi]}" in lines[-1] and "不固化" in lines[-1]


CASES = [("步骤表派生顺序", test_steps_derived_from_specs),
         ("报告键与 DELIVER_CHAIN 一致", test_report_keys_match_chain),
         ("每步都有 handler", test_handlers_exist_for_each_step),
         ("dry-run 计划按表顺序", test_scope_plan_reads_spec_order)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("步骤表 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)