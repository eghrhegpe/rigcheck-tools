# -*- coding: utf-8 -*-
"""test_json_write_unified.py — 活跃代码里不再手写 json.dump/open().write/write_text(json.dumps)

为什么要有：读侧已统一到 proc_io.read_json/read_jsonl，写侧也必须走
proc_io.write_json（UTF-8 + 原子替换 + 统一缩进/尾换行），否则 open(...).write
既不关闭句柄也不原子，并发读者会读到半截 JSON。本测试做 AST 静态巡检，
允许清单只保留 JSONL 测试夹具（claim_ledger）与冻结探针本体。
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_PREFIXES = ("tests/", "reports/", "archive/")
EXCLUDE_FILES = {"json_atomic_baseline.py", "gate_mutation_probe.py", "claim_ledger.py"}


def json_dumps(call):
    return (isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in ("json", "_json")
            and call.func.attr == "dumps")


def scan():
    bad = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(EXCLUDE_PREFIXES) or rel in EXCLUDE_FILES:
            continue
        src = path.read_text(encoding="utf-8")
        if not any(tok in src for tok in ("json.dump", "_json.dump", "write_text", ".write(")):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if (isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id in ("json", "_json")
                    and fn.attr == "dump"
                    and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Call)
                    and isinstance(node.args[1].func, ast.Name)
                    and node.args[1].func.id == "open"):
                bad.append(f"{rel}:{node.lineno} json.dump(..., open(...))")
            elif isinstance(fn, ast.Attribute) and fn.attr == "write":
                if (isinstance(fn.value, ast.Call)
                        and isinstance(fn.value.func, ast.Name)
                        and fn.value.func.id == "open"
                        and node.args and json_dumps(node.args[0])):
                    bad.append(f"{rel}:{node.lineno} open(...).write(json.dumps(...))")
                elif (isinstance(fn.value, ast.Call)
                      and isinstance(fn.value.func, ast.Name)
                      and fn.value.func.id == "open"
                      and node.args and isinstance(node.args[0], ast.BinOp)
                      and json_dumps(node.args[0].left)):
                    bad.append(f"{rel}:{node.lineno} open(...).write(json.dumps(...) + newline)")
            elif isinstance(fn, ast.Attribute) and fn.attr == "write_text":
                arg = node.args[0] if node.args else None
                if json_dumps(arg) or (isinstance(arg, ast.BinOp) and json_dumps(arg.left)):
                    bad.append(f"{rel}:{node.lineno} Path.write_text(json.dumps(...))")
            elif isinstance(fn, ast.Name) and fn.id in ("atomic_write_text", "write_text",
                                                         "_atomic_write", "write_bytes"):
                if any(json_dumps(a) or (isinstance(a, ast.BinOp) and json_dumps(a.left))
                       or (isinstance(a, ast.Call) and isinstance(a.func, ast.Attribute)
                           and a.func.attr == "encode" and json_dumps(a.func.value))
                       for a in node.args):
                    bad.append(f"{rel}:{node.lineno} {fn.id}(json.dumps(...))")
    return bad


bad = scan()
if bad:
    for line in bad:
        print("BAD", line)
    sys.exit(1)
print("json write unified 0 处手写")
