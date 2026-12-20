# -*- coding: utf-8 -*-
"""test_json_write_unified.py — 活跃代码里不再手写 json.dump/open().write/write_text(json.dumps)

为什么要有：读侧已统一到 proc_io.read_json/read_jsonl，写侧也必须走
proc_io.write_json（UTF-8 + 原子替换 + 统一缩进/尾换行），否则 open(...).write
既不关闭句柄也不原子，并发读者会读到半截 JSON。本测试做 AST 静态巡检，
允许清单只保留 JSONL 测试夹具（claim_ledger）与冻结探针本体。
"""
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_PREFIXES = ("tests/", "reports/", "archive/")
EXCLUDE_FILES = {"infrastructure/lint/json_atomic_baseline.py", "tools/gate/gate_mutation_probe.py", "claim_ledger.py"}


_CATALOG = None


def _catalog():
    """一次性读源码；三个巡检函数各 rglob 一遍在慢盘上要 24s，共享目录解读一次约 7s。"""
    global _CATALOG
    if _CATALOG is None:
        rows = []
        skip = {"tests", "reports", "archive", ".git", "__pycache__"}
        for d, dirs, names in os.walk(ROOT):
            dirs[:] = [x for x in dirs if x not in skip]
            for name in names:
                if not name.endswith(".py"):
                    continue
                path = Path(d, name)
                rel = path.relative_to(ROOT).as_posix()
                try:
                    src = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                rows.append((path, rel, src))
        _CATALOG = rows
    return _CATALOG


def json_dumps(call):
    return (isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in ("json", "_json")
            and call.func.attr == "dumps")


def scan():
    bad = []
    for path, rel, src in _catalog():
        if rel.startswith(EXCLUDE_PREFIXES) or rel in EXCLUDE_FILES:
            continue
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


# ── 原子写唯一出口：除白名单外，活跃代码不许自己造 tmp + os.replace / tmp.replace()
ATOMIC_ALLOW = {
    "proc_io.py",                 # 唯一实现（_atomic_output / write_json / atomic_write_text）
    "infrastructure/registry/fsmemo.py",                  # 内存文件系统 monkeypatch 本体
    "run.py",                     # shutil.copy2 二进制产物安装（保留权限/元数据）
    "genintake.py",               # blender/FBX 转换器自己写出的 tmp 再接管
    "tools/glb/glb_to_obj.py",          # 外部导出器写 tmp，这里只做替换
    "mesh/mesh_hygiene.py",       # bpy save_as_mainfile 写 tmp，非 Python 写盘
    "hooks/bypass_log.py",        # mkstemp 占名额后 claim-rename，防并发抢名
}
ATOMIC_EXCLUDE_FILES = {"tools/gate/gate_mutation_probe.py"}


def _report_moves(rel, tree):
    # 只认分诊时移动已存在的原报告，不把整文件的临时件替换放行。
    if rel != "infrastructure/lint/baseline_prune.py":
        return set()
    return {call for fn in tree.body
            if isinstance(fn, ast.FunctionDef) and fn.name == "triage_reports_root"
            for call in ast.walk(fn) if isinstance(call, ast.Call)
            and ast.unparse(call) == "_os.replace(src, tgt)"}


def scan_atomic_replace():
    bad = []
    for path, rel, src in _catalog():
        if (rel.startswith(EXCLUDE_PREFIXES) or rel in EXCLUDE_FILES
                or rel in ATOMIC_ALLOW or rel in ATOMIC_EXCLUDE_FILES
                or path.name.startswith("probe")):
            continue
        parts = set(rel.split("/")[:-1])
        if parts & {"probes", "probe", "__pycache__", ".gate_cache"}:
            continue
        if "replace" not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        report_moves = _report_moves(rel, tree)
        for node in ast.walk(tree):
            if node in report_moves or not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            fn = node.func
            recv = fn.value
            if (fn.attr == "replace" and isinstance(recv, ast.Name)
                    and recv.id in ("os", "_os")):
                bad.append(f"{rel}:{node.lineno} os.replace(...) 自造原子替换（用 proc_io.write_json / atomic_write_text / atomic_write_bytes）")
            elif (fn.attr == "replace" and isinstance(recv, ast.Name)
                    and "tmp" in recv.id.lower()):
                bad.append(f"{rel}:{node.lineno} {recv.id}.replace(...) 自造临时件替换")
    return bad


# ── json.dump 直写：活跃代码一律走 proc_io.write_json（唯一原子 JSON 落盘）
JSON_DUMP_SKIP_DIRS = {"tests", "reports", "archive", "probes", "probe", "legacy", "papers",
                       "b1probe", "__pycache__", ".gate_cache", "node_modules"}
JSON_DUMP_ALLOW = {
    "proc_io.py",            # write_json 唯一实现内部
    "pose/pose_pair_delta.py",  # open("x") 独占创建语义：目标已存在必须报错，write_json 走 replace 会覆盖
}


def scan_json_dump_calls():
    bad = []
    for path, rel, src in _catalog():
        if (rel in JSON_DUMP_ALLOW or rel in EXCLUDE_FILES
                or set(rel.split("/")[:-1]) & JSON_DUMP_SKIP_DIRS):
            continue
        if ".dump(" not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        aliases = {"json"}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name == "json":
                        aliases.add(a.asname or "json")
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "dump" and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in aliases):
                bad.append(f"{rel}:{node.lineno} json.dump(...) 直写盘（用 proc_io.write_json）")
    return bad


# 负控：搬迁豁免不随函数、临时文件形状或旧路径泛化。
_fixture = ast.parse("def triage_reports_root():\n"
                     "    _os.replace(src, tgt)\n"
                     "    _os.replace(tmp, tgt)\n"
                     "def unrelated():\n"
                     "    _os.replace(src, tgt)\n")
assert {n.lineno for n in _report_moves("infrastructure/lint/baseline_prune.py", _fixture)} == {2}
assert not _report_moves("toollint.py", _fixture)


bad = scan()
bad += scan_atomic_replace()
bad += scan_json_dump_calls()
if bad:
    for line in bad:
        print("BAD", line)
    sys.exit(1)
print("json write unified 0 处手写；原子替换 0 处自造；json.dump 直写 0 处")
