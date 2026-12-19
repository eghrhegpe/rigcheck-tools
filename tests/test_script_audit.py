# -*- coding: utf-8 -*-
"""test_script_audit.py — `script_audit.norm_body` 的口径钉住（2026-12-11）

为什么需要这份测试：审计台账是"哪些副本该删"的唯一依据，而它前三版都栽在同一件事上——
**规范化把关键载荷抹掉，导致互不相干的函数被判成同一段代码**：

    第 1 版  所有 Assign 归一成 `Assign()`   → 摆机位与蒙皮求值同组（200 组，48%）
    第 2 版  常量抹掉（`C`/`S`）             → 五个不同 verdict 判定同组（79 组，25%）
    第 3 版  断言归一成 `Assert()`（本轮）   → 8 个不同测试同组（43→41 组）

所以这里钉的是**分辨力**：该分的必须分开（不同断言/不同关键字实参/不同下标/不同 f-string），
同时**该合的仍要合**（只有变量名不同、真副本仍要被抓出来）——两边一起钉，防止以后
"把规范化削弱到恒不相等"这种反向作弊。
"""
import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from infrastructure.inventory import script_audit as A  # noqa: E402
from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def h(src: str) -> str:
    """一段 def 源码 → 规范化字符串。"""
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef))
    return A.norm_body(node)


SRC = """
def f():
    assert a.girth > 0.5
    assert b.ok
    assert c is None
    assert d.count == 3
"""


def t_assert_payload_matters():
    """四条 assert 的测试彼此必须可分（否则测试跑表全部塌成一组）。"""
    a = h("""
def f():
    assert a > 1
""")
    b = h("""
def f():
    assert b < 2
""")
    assert a != b, (a, b)


def t_assert_same_body_still_merges():
    """真副本（只有变量名不同）仍要判成同一段——分辨力不能矫枉过正。"""
    a = h("""
def f():
    assert m.girth > 0.5
""")
    b = h("""
def f():
    assert q.girth > 0.5
""")
    assert a == b, (a, b)


def t_keyword_args_matter():
    """`snap(o)` 与 `snap(o, world=False)` 是两段逻辑。"""
    a = h("""
def f():
    return snap(o)
""")
    b = h("""
def f():
    return snap(o, world=False)
""")
    assert a != b, (a, b)


def t_keyword_value_matters():
    a = h("""
def f():
    return snap(o, world=True)
""")
    b = h("""
def f():
    return snap(o, world=False)
""")
    assert a != b, (a, b)


def t_subscript_index_matters():
    a = h("""
def f():
    return o["head"]
""")
    b = h("""
def f():
    return o["tail"]
""")
    assert a != b, (a, b)


def t_fstring_content_matters():
    a = h("""
def f():
    print(f"PASS {name}")
""")
    b = h("""
def f():
    print(f"ok   {name}")
""")
    assert a != b, (a, b)


def t_attribute_and_constant_still_matter():
    """前两轮已经修过的两条，别回退。"""
    assert h('def f():\n    return o.scale\n') != h('def f():\n    return o.rotation\n')
    assert h('def f():\n    return 0.5\n') != h('def f():\n    return 0.6\n')


def t_structural_same():
    """同结构的 if/for 副本（只有阈值与变量不同之外的部分一致）仍算同一段。"""
    a = h("""
def f(vs):
    out = []
    for v in vs:
        if v > 0.5:
            out.append(v)
    return out
""")
    b = h("""
def f(ts):
    acc = []
    for t in ts:
        if t > 0.5:
            acc.append(t)
    return acc
""")
    assert a == b, (a, b)


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
