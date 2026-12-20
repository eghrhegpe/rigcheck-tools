# -*- coding: utf-8 -*-
"""uv_arch_audit.py — UV 架构治理的只读度量与棘轮检查。

把 `tools/uv/STANDARD.md` 的修改标准变成一条可执行命令：

    python3 infrastructure/lint/uv_arch_audit.py --check
    python3 infrastructure/lint/uv_arch_audit.py --json /tmp/uv_arch.json
    python3 infrastructure/lint/uv_arch_audit.py --write-baseline

口径（只扫 `tools/uv/uv_*.py`，排除 `__init__.py`；纯 stdlib AST，不 import uv 代码）：
- 规模：文件数、物理行数、>600 行文件数；
- 函数：总函数数（含嵌套/类方法）、参数数 ≥6/≥10、行数 >120/>150、顶层 main >80；
- 入口：带顶层 main 的文件数、sys.path.insert 文件数、裸 `import uv_*` 文件数；
- IO：OBJ 读取函数（load_obj/read_obj/read_obj_uv；契约 adapter 统一在 uv_obj_io.py，旧模块用 alias）
  与手写行解析器数量；
- 依赖：uv 内部 import 边数、有内部依赖的模块数、强连通分量中的环；
- 重复：归一化 AST 函数体（名字/字面量泛化，长度 ≥4 行）跨文件重复组数/冗余份数。

默认只报告；`--check` 读取 `tools/uv/architecture_baseline.json` 做棘轮：任何坏味道指标
高于基线、或出现基线允许清单之外的新 import 环，退出码 1。`--write-baseline`
用当前量刷新基线（只允许在治理评审后执行）。
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path

_IMPORT_ROOT = Path(__file__).resolve().parents[2]
if str(_IMPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(_IMPORT_ROOT))
from proc_io import write_json  # noqa: E402
from paths_hash import TOOL_REPO_ROOT, text_digest  # noqa: E402

HERE = TOOL_REPO_ROOT
DEFAULT_BASELINE = "tools/uv/architecture_baseline.json"
BASE_RATCHET_KEYS = (
    "files_gt_600", "func_args_ge_6", "func_args_ge_10", "funcs_gt_120",
    "funcs_gt_150", "main_gt_80", "obj_reader_funcs", "manual_obj_parsers",
    "sys_path_insert_files", "bare_uv_import_files", "dup_groups", "dup_excess",
)
CORE_RATCHET_KEYS = tuple("core_" + key for key in BASE_RATCHET_KEYS)
RATCHET_KEYS = BASE_RATCHET_KEYS + CORE_RATCHET_KEYS
OBJ_READER_NAMES = {"load_obj", "read_obj", "read_obj_uv"}


class _Normalize(ast.NodeTransformer):
    """把标识符和字面量泛化为占位，识别改名/换常量的 Type-2 克隆。"""

    def visit_Name(self, node):
        return ast.copy_location(ast.Name(id="N", ctx=node.ctx), node)

    def visit_Constant(self, node):
        if isinstance(node.value, (int, float, str)):
            return ast.copy_location(ast.Constant(value="C"), node)
        return node


def _norm_body(node):
    module = _Normalize().visit(ast.Module(body=node.body, type_ignores=[]))
    ast.fix_missing_locations(module)
    return ast.dump(module, include_attributes=False)


def _strongconnect(node, graph, index, low, stack, on_stack, counter, sccs):
    index[node] = low[node] = counter[0]
    counter[0] += 1
    stack.append(node)
    on_stack.add(node)
    for nxt in graph.get(node, ()):
        if nxt not in index:
            _strongconnect(nxt, graph, index, low, stack, on_stack, counter, sccs)
            low[node] = min(low[node], low[nxt])
        elif nxt in on_stack:
            low[node] = min(low[node], index[nxt])
    if low[node] == index[node]:
        comp = []
        while True:
            cur = stack.pop()
            on_stack.remove(cur)
            comp.append(cur)
            if cur == node:
                break
        if len(comp) > 1 or node in graph.get(node, ()):
            sccs.append(sorted(comp))


def _scan_functions(path, source, tree, metrics, dup_groups, prefix=""):
    def key(name):
        return prefix + name

    def walk(node):
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                n_args = len(child.args.args) + len(child.args.kwonlyargs)
                loc = child.end_lineno - child.lineno + 1
                metrics[key("funcs_total")] += 1
                if n_args >= 6:
                    metrics[key("func_args_ge_6")] += 1
                if n_args >= 10:
                    metrics[key("func_args_ge_10")] += 1
                if loc > 120:
                    metrics[key("funcs_gt_120")] += 1
                if loc > 150:
                    metrics[key("funcs_gt_150")] += 1
                if child.name == "main" and loc > 80:
                    metrics[key("main_gt_80")] += 1
                if child.name in OBJ_READER_NAMES:
                    metrics[key("obj_reader_funcs")] += 1
                segment = ast.get_source_segment(source, child) or ""
                if "open(" in segment and ('startswith("v ")' in segment or "startswith('v ')" in segment):
                    metrics[key("manual_obj_parsers")] += 1
                if loc >= 4:
                    digest = text_digest(_norm_body(child), algo="md5", short=12)
                    dup_groups[digest].append((path.name, child.name, loc))
                walk(child)
            elif isinstance(child, ast.ClassDef):
                walk(child)
    walk(tree)


def _internal_imports(path, tree, uv_dir):
    edges = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith("tools.uv."):
                edges.add(node.module.split(".")[2])
            elif node.module == "tools.uv":
                for alias in node.names:
                    if (uv_dir / (alias.name + ".py")).exists():
                        edges.add(alias.name)
    return edges


def _core_internal_imports(path, tree, core_dir):
    edges = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith("core.uv_"):
                edges.add(node.module.split(".")[1])
            elif node.module == "core":
                for alias in node.names:
                    if (core_dir / (alias.name + ".py")).exists():
                        edges.add(alias.name)
    return edges


def _cycle_groups(graph):
    index, low, stack, on_stack, cycles = {}, {}, [], set(), []
    counter = [0]
    for node in sorted(graph):
        if node not in index:
            _strongconnect(node, graph, index, low, stack, on_stack, counter, cycles)
    return sorted(cycles)


def audit_tree(root):
    """返回 (metrics, details, graph)；只做静态扫描，不执行 uv 模块。"""
    uv_dir = Path(root) / "tools" / "uv"
    files = sorted(p for p in uv_dir.glob("uv_*.py") if p.name != "__init__.py")
    metrics = defaultdict(int)
    for key in ("lines", "files_gt_600", "cli_files", "funcs_total", "func_args_ge_6",
                "func_args_ge_10", "funcs_gt_120", "funcs_gt_150", "main_gt_80",
                "obj_reader_funcs", "manual_obj_parsers", "sys_path_insert_files",
                "bare_uv_import_files", "dup_groups", "dup_excess", "uv_import_edges",
                "uv_import_modules", "import_cycles"):
        metrics[key] = 0
    metrics["files"] = len(files)
    graph = {}
    dup_groups = defaultdict(list)
    for path in files:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        lines = len(source.splitlines())
        metrics["lines"] += lines
        if lines > 600:
            metrics["files_gt_600"] += 1
        if any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body):
            metrics["cli_files"] += 1
        if "sys.path.insert" in source:
            metrics["sys_path_insert_files"] += 1
        if any(line.strip().startswith(("import uv_", "from uv_"))
               for line in source.splitlines()):
            metrics["bare_uv_import_files"] += 1
        imp = _internal_imports(path, tree, uv_dir)
        if imp:
            graph[path.stem] = imp
        _scan_functions(path, source, tree, metrics, dup_groups)

    cross_groups = [items for items in dup_groups.values()
                    if len({name for name, _fn, _loc in items}) >= 2]
    metrics["dup_groups"] = len(cross_groups)
    metrics["dup_excess"] = sum(len({name for name, _fn, _loc in items}) - 1
                                for items in cross_groups)
    metrics["uv_import_edges"] = sum(len(v) for v in graph.values())
    metrics["uv_import_modules"] = len(graph)

    cycles = _cycle_groups(graph)
    metrics["import_cycles"] = len(cycles)
    core_metrics, core_details, _core_graph = _audit_core(root)
    metrics.update(core_metrics)
    details = {
        "files": [p.name for p in files],
        "import_cycles": cycles,
        "dup_groups": [sorted(set((name, fn) for name, fn, _loc in items))
                       for items in cross_groups],
        "core_files": core_details["files"],
        "core_import_cycles": core_details["import_cycles"],
        "core_dup_groups": core_details["dup_groups"],
    }
    return dict(metrics), details, graph


def _audit_core(root):
    """扫描 core/uv_*.py，返回与 tools 同口径的 core_ 前缀度量。"""
    core_dir = Path(root) / "core"
    files = sorted(p for p in core_dir.glob("uv_*.py") if p.name != "__init__.py")
    metrics = defaultdict(int)
    for key in ("lines", "files_gt_600", "cli_files", "funcs_total", "func_args_ge_6",
                "func_args_ge_10", "funcs_gt_120", "funcs_gt_150", "main_gt_80",
                "obj_reader_funcs", "manual_obj_parsers", "sys_path_insert_files",
                "bare_uv_import_files", "dup_groups", "dup_excess", "uv_import_edges",
                "uv_import_modules", "import_cycles"):
        metrics["core_" + key] = 0
    metrics["core_files"] = len(files)
    graph = {}
    dup_groups = defaultdict(list)
    for path in files:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        lines = len(source.splitlines())
        metrics["core_lines"] += lines
        if lines > 600:
            metrics["core_files_gt_600"] += 1
        if any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body):
            metrics["core_cli_files"] += 1
        if "sys.path.insert" in source:
            metrics["core_sys_path_insert_files"] += 1
        if any(line.strip().startswith(("import uv_", "from uv_"))
               for line in source.splitlines()):
            metrics["core_bare_uv_import_files"] += 1
        imp = _core_internal_imports(path, tree, core_dir)
        if imp:
            graph[path.stem] = imp
        _scan_functions(path, source, tree, metrics, dup_groups, prefix="core_")

    cross_groups = [items for items in dup_groups.values()
                    if len({name for name, _fn, _loc in items}) >= 2]
    metrics["core_dup_groups"] = len(cross_groups)
    metrics["core_dup_excess"] = sum(len({name for name, _fn, _loc in items}) - 1
                                     for items in cross_groups)
    metrics["core_uv_import_edges"] = sum(len(v) for v in graph.values())
    metrics["core_uv_import_modules"] = len(graph)
    cycles = _cycle_groups(graph)
    metrics["core_import_cycles"] = len(cycles)
    details = {
        "files": [p.name for p in files],
        "import_cycles": cycles,
        "dup_groups": [sorted(set((name, fn) for name, fn, _loc in items))
                       for items in cross_groups],
    }
    return dict(metrics), details, graph


def _unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"重复字段: {key}")
        fields[key] = value
    return fields


def _cycle_set(value, name):
    if (not isinstance(value, list) or any(
            not isinstance(cycle, list) or not cycle
            or any(not isinstance(module, str) or not module for module in cycle)
            for cycle in value)):
        raise ValueError("%s 必须是非空模块名列表组成的列表" % name)
    return {tuple(sorted(cycle)) for cycle in value}


def _baseline_policy(baseline):
    if not isinstance(baseline, dict) or not isinstance(baseline.get("baseline"), dict):
        raise ValueError("baseline 必须是额度对象")
    version = baseline.get("version", 1)
    if type(version) is not int or version != 1:
        raise ValueError(f"不支持的 version: {version!r}")
    expected = set(RATCHET_KEYS)
    base = baseline["baseline"]
    missing, unknown = expected - base.keys(), base.keys() - expected
    if missing or unknown:
        raise ValueError(f"额度键不匹配；缺少 {sorted(missing)}，未知 {sorted(unknown)}")
    for key in RATCHET_KEYS:
        if type(base[key]) is not int or base[key] < 0:
            raise ValueError(f"{key} 的额度必须是非负整数")
    if "ratchet_keys" in baseline:
        keys = baseline["ratchet_keys"]
        if (not isinstance(keys, list) or len(keys) != len(RATCHET_KEYS)
                or any(not isinstance(key, str) for key in keys) or set(keys) != expected):
            raise ValueError("ratchet_keys 与当前门禁不同")
    allowed = _cycle_set(baseline.get("allowed_cycles", []), "allowed_cycles")
    core_allowed = _cycle_set(baseline.get("allowed_core_cycles", []), "allowed_core_cycles")
    return base, allowed, core_allowed


def check_baseline(metrics, details, baseline):
    """返回违规列表；基线不合法则拒判，而非跳过对应规则。"""
    base, allowed_cycles, allowed_core_cycles = _baseline_policy(baseline)
    violations = []
    for key in RATCHET_KEYS:
        if metrics.get(key, 0) > base[key]:
            violations.append("%s: %d > 基线 %d" % (key, metrics.get(key, 0), base[key]))
    for cycle in details.get("import_cycles", []):
        if tuple(sorted(cycle)) not in allowed_cycles:
            violations.append("新增 import 环（未登记允许清单）: %s" % " -> ".join(cycle))
    for cycle in details.get("core_import_cycles", []):
        if tuple(sorted(cycle)) not in allowed_core_cycles:
            violations.append("新增 core import 环（未登记允许清单）: %s" % " -> ".join(cycle))
    return violations


def main(argv=None):
    ap = argparse.ArgumentParser(description="UV 架构治理度量与棘轮检查")
    ap.add_argument("--root", default=str(HERE), help="工具仓根目录（默认本仓库）")
    ap.add_argument("--baseline", default=None, help="基线 JSON（默认 <root>/%s）" % DEFAULT_BASELINE)
    ap.add_argument("--json", default=None, help="输出完整度量 JSON 到文件")
    ap.add_argument("--check", action="store_true", help="按基线做棘轮检查，违规退出 1")
    ap.add_argument("--write-baseline", action="store_true", help="用当前量刷新基线")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    baseline_path = Path(args.baseline) if args.baseline else root / DEFAULT_BASELINE
    metrics, details, _graph = audit_tree(root)

    if args.write_baseline:
        baseline = {
            "version": 1,
            "description": "tools/uv/STANDARD.md 修改标准的棘轮基线；只允许通过治理评审后用 --write-baseline 刷新",
            "ratchet_keys": list(RATCHET_KEYS),
            "baseline": {k: metrics.get(k, 0) for k in RATCHET_KEYS},
            "allowed_cycles": details["import_cycles"],
            "allowed_core_cycles": details["core_import_cycles"],
        }
        write_json(baseline_path, baseline, indent=1, newline=True, allow_nan=True)
        print("uv_arch_audit: 基线已写入 %s" % baseline_path)

    if args.json:
        out = Path(args.json)
        write_json(out, {"metrics": metrics, "details": details}, indent=1, newline=True, allow_nan=True)
        print("uv_arch_audit: JSON=%s" % out)

    print("uv_arch_audit: files=%d lines=%d cli=%d funcs=%d edges=%d cycles=%d dup_groups=%d" % (
        metrics["files"], metrics["lines"], metrics["cli_files"], metrics["funcs_total"],
        metrics["uv_import_edges"], metrics["import_cycles"], metrics["dup_groups"]))
    print("uv_arch_audit: core_files=%d core_lines=%d core_cli=%d core_funcs=%d core_edges=%d core_cycles=%d core_dup_groups=%d" % (
        metrics["core_files"], metrics["core_lines"], metrics["core_cli_files"],
        metrics["core_funcs_total"], metrics["core_uv_import_edges"],
        metrics["core_import_cycles"], metrics["core_dup_groups"]))
    if args.check:
        if not baseline_path.is_file():
            print("uv_arch_audit: 缺少基线 %s（先 --write-baseline）" % baseline_path, file=sys.stderr)
            return 2
        try:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
            violations = check_baseline(metrics, details, baseline)
        except (OSError, ValueError) as err:
            print(f"uv_arch_audit: 无法使用基线 {baseline_path}: {err}", file=sys.stderr)
            return 2
        if violations:
            for item in violations:
                print("VIOLATION: " + item)
            return 1
        print("uv_arch_audit: CHECK OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
