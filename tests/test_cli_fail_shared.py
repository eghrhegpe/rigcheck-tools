# -*- coding: utf-8 -*-
"""core.cli.fail 业务拒绝唯一出口（stderr + rc=2）契约与内联守卫。"""
from __future__ import annotations
import ast
import contextlib
import io
import sys
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_fail_contract():
    from core.cli import fail
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            fail("boom")
    except SystemExit as e:
        assert e.code == 2, e.code
    else:
        raise AssertionError("fail 应抛 SystemExit")
    assert buf.getvalue() == "boom\n", buf.getvalue()

    buf2 = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf2):
            fail("another", code=3)
    except SystemExit as e:
        assert e.code == 3, e.code
    else:
        raise AssertionError("显式 code 应透传")
    assert buf2.getvalue() == "another\n", buf2.getvalue()


def test_no_inline_fail_helper():
    """活跃代码里「打印到 stderr + SystemExit(2)」的本地判死壳只走 core.cli.fail。"""
    src = ("import sys\n"
           "def _fail(msg):\n"
           "    print(msg, file=sys.stderr)\n"
           "    raise SystemExit(2)\n")
    assert any(_is_local_fail_def(n) for n in ast.walk(ast.parse(src))), "负控未命中"

    skip_dirs = {".git", "__pycache__", "archive", "probes", "probe", "reports", "tests",
                 ".gate_cache", "node_modules", "legacy", "papers", "b1probe"}
    bad = []
    for path in sorted(HERE.rglob("*.py")):
        rel = path.relative_to(HERE).as_posix()
        if set(rel.split("/")[:-1]) & skip_dirs:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if _is_local_fail_def(node):
                bad.append(f"{rel}:{node.lineno}:{node.name}")
    assert not bad, "本地判死壳未收敛到 core.cli.fail: %r" % bad[:8]


def _is_local_fail_def(node):
    if not isinstance(node, ast.FunctionDef) or not node.args.args:
        return False
    body = [x for x in node.body
            if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant)
                    and isinstance(x.value.value, str))]
    if len(body) != 2:
        return False
    p, r = body
    if not (isinstance(p, ast.Expr) and isinstance(p.value, ast.Call)):
        return False
    call = p.value
    if getattr(call.func, "id", None) != "print" or not call.args:
        return False
    arg0 = call.args[0]
    if isinstance(arg0, ast.Name):
        ok = arg0.id == node.args.args[0].arg
    elif isinstance(arg0, ast.JoinedStr):
        ok = any(isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name)
                 and v.value.id == node.args.args[0].arg for v in arg0.values)
    else:
        ok = False
    if not ok:
        return False
    if not any(k.arg == "file" and "stderr" in ast.unparse(k.value) for k in call.keywords):
        return False
    if not (isinstance(r, ast.Raise) and isinstance(r.exc, ast.Call)):
        return False
    if getattr(r.exc.func, "id", None) != "SystemExit":
        return False
    if len(r.exc.args) != 1 or ast.unparse(r.exc.args[0]) != "2":
        return False
    return True


CASES = [("fail 契约", test_fail_contract), ("本地判死壳守卫", test_no_inline_fail_helper)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("cli.fail 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)