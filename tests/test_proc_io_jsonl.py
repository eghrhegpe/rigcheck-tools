# -*- coding: utf-8 -*-
"""test_proc_io_jsonl.py — jsonl_line / write_jsonl / append_jsonl 编码与落盘边界。"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from proc_io import append_jsonl, jsonl_line, read_jsonl, write_jsonl  # noqa: E402

assert jsonl_line({"裙": 1}) == '{"裙": 1}\n', repr(jsonl_line({"裙": 1}))
assert jsonl_line({"a": 1}, ensure_ascii=True) == '{"a": 1}\n'

with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    p = d / "sub" / "rows.jsonl"
    out = write_jsonl(p, [{"n": 1, "名字": "甲"}, {"n": 2}])
    assert out == str(p) and p.is_file()
    raw = p.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n"), raw
    assert read_jsonl(p) == [{"n": 1, "名字": "甲"}, {"n": 2}]

    # 非原子写同口径；空表生成空文件
    p2 = d / "non_atomic.jsonl"
    write_jsonl(p2, [{"x": 1}], atomic=False)
    assert read_jsonl(p2) == [{"x": 1}]
    p3 = d / "empty.jsonl"
    write_jsonl(p3, [])
    assert p3.read_text(encoding="utf-8") == ""

    # append：不存在则建父目录、逐条追加不截断、每行立刻可读
    ap = d / "logs" / "a.jsonl"
    append_jsonl(ap, {"a": 1, "中文": "乙"})
    append_jsonl(ap, [1, 2])
    assert read_jsonl(ap) == [{"a": 1, "中文": "乙"}, [1, 2]]
    assert ap.read_bytes().endswith(b"\n") and b"\r\n" not in ap.read_bytes()

    # mkdir=False 时不替不存在的父目录兜底（保留调用方容错分支可观察）
    try:
        append_jsonl(d / "missing_dir" / "b.jsonl", {"x": 1}, mkdir=False)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("mkdir=False 应抛出 FileNotFoundError")

print("proc_io jsonl 全过")


# AST 守卫：活跃脚本写文件时不得再手拼 json.dumps(...) + "\n"（统一走 jsonl_line/write_jsonl/append_jsonl）
import ast

ALLOW = {"proc_io.py", "verdict.py"}   # 实现自身 / stdout RESULT 行（不是 JSONL 文件）
bad = []
for fp in ROOT.rglob("*.py"):
    rel = fp.relative_to(ROOT).as_posix()
    if (rel.startswith(("tests/", "reports/", "archive/", "_archive/")) or "/tests/" in rel
            or "/reports/" in rel or "/archive/" in rel or "/_archive/" in rel or "egg-info" in rel
            or rel.startswith(".") or fp.name in ALLOW):
        continue
    try:
        tree = ast.parse(fp.read_text(encoding="utf-8"))
    except Exception:
        continue
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "write" and len(n.args) == 1):
            continue
        arg = n.args[0]
        nodes = list(ast.walk(arg))
        has_dumps = any(isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)
                        and x.func.attr == "dumps" for x in nodes)
        has_nl = any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add)
                     and isinstance(x.right, ast.Constant) and x.right.value == "\n"
                     for x in nodes)
        if has_dumps and has_nl:
            bad.append(f"{rel}:{n.lineno}")
assert not bad, "仍有脚本手写 json.dumps(...)+换行 落盘: " + ", ".join(bad)
print("JSONL 写盘 AST 守卫通过")
