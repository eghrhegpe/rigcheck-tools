# -*- coding: utf-8 -*-
"""test_py_argv.py — 本机 CPython 子进程 argv 的唯一构造点（proc_io.py_argv）。"""
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# hook 里跑测试时外层 git 会导出 GIT_*（= `--only` 的临时索引）；本文件会被 testrun 拉起，
# 起手摘掉，免得后续在临时仓里跑 git 时写进外层索引（同 test_proc_io_git 的做法）。
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    os.environ.pop(_k, None)

from proc_io import _host_python, py_argv  # noqa: E402


def test_coerces_to_str():
    # 这两个是「被 str 归一」的输入样本，不是要真去读的路径
    cmd = py_argv(Path("a b.py"), 1, Path("x/y.json"), "--json")  # noqa: cwd-relative
    assert all(isinstance(x, str) for x in cmd), cmd
    assert cmd[1:] == ["a b.py", "1", "x/y.json", "--json"], cmd


def test_first_element_is_existing_interpreter():
    cmd = py_argv("x.py")
    assert os.path.isfile(cmd[0]), cmd[0]          # 空串/假路径会在起子进程时才炸，这里先拦


def test_exe_override_for_bpy_hosts():
    """bpy 宿主里 sys.executable 是 blender 本体：要显式点 CPython。"""
    assert py_argv("x.py", exe="python3")[0] == "python3"


def test_empty_sys_executable_falls_back(monkeypatch=None):
    """嵌入式宿主里 sys.executable 可能是空串：必须退到一个真实存在的解释器。"""
    real = sys.executable
    try:
        sys.executable = ""
        assert os.path.isfile(_host_python()), _host_python()
    finally:
        sys.executable = real


# ---------------- 守卫：活跃脚本不许手拼 [sys.executable, …]
SKIP_PARTS = {".git", "tests", "archive", "reports", "probes", "probe", "__pycache__"}


def _active_py():
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT)
        # 仅这个已安装的引导入口不能依赖源码树的 proc_io。
        if rel.as_posix() == "rigcheck_cli/__init__.py":
            continue
        if any(x in SKIP_PARTS for x in rel.parts):
            continue
        if p.name.startswith("probe") or p.name == "proc_io.py":
            continue
        yield p, p.read_text(encoding="utf-8")


def _sys_aliases(tree):
    """本文件的 sys 模块别名（`import sys as _sys` 也算）——否则守卫只看 `sys.` 会漏。"""
    names = {"sys"}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "sys" and a.asname:
                    names.add(a.asname)
    return names


def test_no_handbuilt_py_argv():
    bad = []
    for p, src in _active_py():
        tree = ast.parse(src)
        aliases = _sys_aliases(tree)
        for n in ast.walk(tree):
            if (isinstance(n, ast.List) and n.elts
                    and isinstance(n.elts[0], ast.Attribute)
                    and n.elts[0].attr == "executable"
                    and isinstance(n.elts[0].value, ast.Name)
                    and n.elts[0].value.id in aliases):
                bad.append("%s:%d" % (p.relative_to(ROOT), n.lineno))
    assert not bad, "手拼 [sys.executable, …]：" + ", ".join(bad[:10])


if __name__ == "__main__":
    test_coerces_to_str()
    test_first_element_is_existing_interpreter()
    test_exe_override_for_bpy_hosts()
    test_empty_sys_executable_falls_back()
    test_no_handbuilt_py_argv()
    print("py_argv 全过")
