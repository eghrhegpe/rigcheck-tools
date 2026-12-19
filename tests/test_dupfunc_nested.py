"""dupfunc_scan.walk_with_path：嵌套函数必须带出外层路径，且不能重复计数。

这份测试存在的理由：`--nested` 的全部价值在于「能看见顶层 t.body 看不见的那类」，
而它依赖的正是 walk_with_path 给出的 `外层.内层` 路径。路径错了，两个不同作用域
里体相同的函数会被并成一组，读数就变成假的。
"""
import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.lint.dupfunc_scan import norm_body, walk_with_path  # noqa: E402


class WalkWithPathTest(unittest.TestCase):
    def test_top_level_path_is_bare_name(self):
        t = ast.parse("def foo():\n    return 1\n")
        got = [(fn.name, path) for fn, path in walk_with_path(t)]
        self.assertEqual(got, [("foo", "foo")])

    def test_nested_path_has_outer_prefix(self):
        src = (
            "def outer():\n"
            "    def inner():\n"
            "        return 2\n"
            "    return inner()\n"
        )
        t = ast.parse(src)
        got = {path for _, path in walk_with_path(t)}
        self.assertEqual(got, {"outer", "outer.inner"})

    def test_three_levels(self):
        src = (
            "def a():\n"
            "    def b():\n"
            "        def c():\n"
            "            return 3\n"
            "        return c()\n"
            "    return b()\n"
        )
        t = ast.parse(src)
        self.assertIn("a.b.c", {p for _, p in walk_with_path(t)})

    def test_function_inside_if_is_not_lost(self):
        """函数定义在 if/with 里也要收到（nested_dup_scan 的原始动机）。"""
        src = (
            "import sys\n"
            "if sys.version_info:\n"
            "    def cond():\n"
            "        return 4\n"
        )
        t = ast.parse(src)
        self.assertIn("cond", {p for _, p in walk_with_path(t)})

    def test_each_function_yielded_once(self):
        """walk 会对每个节点重复下探，实现里必须保证只 yield 一次。"""
        src = (
            "def outer():\n"
            "    def inner():\n"
            "        return 5\n"
            "    return inner()\n"
        )
        t = ast.parse(src)
        paths = [p for _, p in walk_with_path(t)]
        self.assertEqual(len(paths), len(set(paths)), paths)

    def test_two_scopes_same_body_are_distinct_groups(self):
        """真问题：同名同体但作用域不同的两个函数，路径必须能区分。

        core/topo.components() 内联的 find/union 就是靠这一步暴露的 ——
        当初 dupfunc 只走顶层，把它当成了不存在。
        """
        src1 = "def outer():\n    def find(p, x):\n        while p[x] != x:\n            x = p[x]\n        return x\n"
        src2 = "def wrapper():\n    def find(p, x):\n        while p[x] != x:\n            x = p[x]\n        return x\n"
        p1 = {p for _, p in walk_with_path(ast.parse(src1)) if p.endswith("find")}
        p2 = {p for _, p in walk_with_path(ast.parse(src2)) if p.endswith("find")}
        self.assertEqual(p1, {"outer.find"})
        self.assertEqual(p2, {"wrapper.find"})
        self.assertNotEqual(p1, p2)


class NormBodyTest(unittest.TestCase):
    def test_docstring_stripped(self):
        t = ast.parse('def f():\n    """说明"""\n    return 1\n')
        self.assertNotIn("说明", norm_body(t.body[0]))

    def test_blank_lines_dropped(self):
        t = ast.parse("def f():\n    a = 1\n\n\n    return a\n")
        self.assertEqual(len(norm_body(t.body[0]).splitlines()), 2)


class GitDecodeTest(unittest.TestCase):
    def test_index_doc_decode_under_gbk(self):
        """GBK locale 下 `git show` 的中文输出不许在后台读线程里崩掉。"""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["PYTHONUTF8"] = "0"
        env["PYTHONIOENCODING"] = "gbk"
        env.pop("PYTHONCOERCECLOCALE", None)
        code = (
            "import pathlib, sys;"
            "sys.path.insert(0, %r);"
            "from infrastructure.lint import dupfunc_scan as d;"
            "p = pathlib.Path(%r) / 'README.md';"
            "print(len(d.uf_doc_text(p, index=True)))"
            % (str(HERE.parent), str(HERE.parent))
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env,
                           cwd=str(HERE.parent))
        self.assertEqual(r.returncode, 0, r.stderr[-1000:])
        self.assertNotIn("UnicodeDecodeError", r.stderr)
        self.assertGreater(int(r.stdout.strip()), 0)


if __name__ == "__main__":
    unittest.main()
