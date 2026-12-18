"""probe.oldext — 把 `HEAD` 版的某个函数体取出来，注入它当时的全局，现场跑。

为什么统一：`probe_b16_split.py` 与 `probe_b21_metrics.py` 各写了一份**完全相同**的 `old_fn`
（批21 跑 script_audit 时 DUP 组从 0 变 1 就是这么来的）。证据件也是仓里的代码，
"旧体基线怎么取"只该有一个答案。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import subprocess


def old_fn(path, name, globs, rev="HEAD"):
    """取 `rev:path` 顶层函数 `name` 的源码，在 `globs` 里 exec 一份，返回该函数。"""
    s = run_capture(["git", "show", "%s:%s" % (rev, path)], check=True).stdout
    t = ast.parse(s)
    n = next(x for x in ast.walk(t) if isinstance(x, ast.FunctionDef) and x.name == name)
    g = dict(globs)
    exec(compile(ast.get_source_segment(s, n), path, "exec"), g)
    return g[name]
