# -*- coding: utf-8 -*-
"""path_architecture.py — 路径架构测绘 / 体检 / 治理（只读扫描，不改源码）。

三个阶段对应三个入口：

    map      测绘：生成真实路径依赖文件（模块导入 + 路径 API + 根环境变量 +
             原始路径拼接 + 布局路径字面量）
    audit    体检：列出重复路径字面量、重复拼接签名、原始拼接站点、绕过解析层的
             根环境变量访问
    check    治理：按 `path_architecture_baseline.json` 做增量闸门；存量债务冻结，
             新增违规 rc=1。`baseline` 子命令在确需重建基线时显式刷新。

标准文档：同目录 `PATH_ARCHITECTURE_STANDARD.md`。
输出默认落在 `reports_root()/architecture/`（测绘 JSON、体检 JSON/MD），均为可复现的
仓库相对口径，不写入本机绝对路径。

用法：
    python3 infrastructure/inventory/path_architecture.py map
    python3 infrastructure/inventory/path_architecture.py audit --md reports/architecture/path_audit.md
    python3 infrastructure/inventory/path_architecture.py check
    python3 infrastructure/inventory/path_architecture.py baseline --out infrastructure/inventory/path_architecture_baseline.json
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import re
import warnings
from collections import Counter, defaultdict
from pathlib import Path

from proc_io import atomic_write_text, read_json, write_json  # noqa: E402
from paths_hash import (  # noqa: E402
    DIST_MARK,
    INVAR_MARK,
    LEGACY_TOOL_DIRNAME,
    LOGICAL_REPORTS_PREFIX_SLASH,
    LOGICAL_TOOL_PREFIX,
    MAIN_REPO_NAME,
    REPORTS_DIRNAME,
    TOOL_REPO_ROOT,
    VOLUME_ASSETS,
    VOLUME_BINDING,
    VOLUME_DIST,
    VOLUME_OPEN,
    Roots,
    get_roots,
)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

HERE = TOOL_REPO_ROOT
DEFAULT_BASELINE = Path(__file__).resolve().parent / "path_architecture_baseline.json"

SCHEMA_MAP = "path-architecture-map/v1"
SCHEMA_AUDIT = "path-architecture-audit/v1"
SCHEMA_BASELINE = "path-architecture-baseline/v1"

SKIP_DIRS = {"tests", "archive", "reports", ".git", "__pycache__", ".work",
             "node_modules", "vendor", "fixtures", "testdata"}
LAYOUT_SEGMENTS = {
    LOGICAL_TOOL_PREFIX, LEGACY_TOOL_DIRNAME, VOLUME_ASSETS, VOLUME_DIST,
    VOLUME_BINDING, VOLUME_OPEN, MAIN_REPO_NAME, REPORTS_DIRNAME,
}
ROOT_ENV_VARS = {
    "RIGCHECK_TOOL_ROOT", "RIGCHECK_MAIN_ROOT", "RIGCHECK_REPORTS_ROOT",
    "RIGCHECK_DIST", "RIGCHECK_BINDING", "RIGCHECK_ASSETS", "RIGCHECK_ASSET_ROOT",
}
# 允许承载根实现/路径门面的模块；其余模块的新增原始拼接进入增量闸门。
APPROVED_PATH_FILES = {f"{LOGICAL_TOOL_PREFIX}/paths_hash.py",
                       f"{LOGICAL_TOOL_PREFIX}/paths.py"}

PATH_HASH_SYMBOLS = {
    "REPO_ROOT", "TOOL_REPO_ROOT", "ENV_TOOL_ROOT", "ENV_MAIN_ROOT",
    "ENV_REPORTS_ROOT", "ENV_DIST", "ENV_BINDING", "ENV_ASSETS",
    "ENV_ASSET_ROOT_LEGACY", "INVAR_MARK", "DIST_MARK",
    "main_repo_root", "tool_repo_root", "is_tool_repo_root", "is_tree_root",
    "Roots", "get_roots", "repo_rel", "resolve", "reports_root",
    "effective_tool_root", "auto_bind_root", "binding_env_root", "asset_dir_candidates",
    "ledger_path", "dist_path", "asset_path", "default_asset_root",
    "is_reports_under", "same_asset_file",
    "REPORTS_DIRNAME", "ASSETS_DIRNAME", "DIST_DIRNAME", "BINDING_DIRNAME",
    "VOLUME_ASSETS", "VOLUME_DIST", "VOLUME_BINDING", "VOLUME_OPEN",
    "MAIN_REPO_NAME", "LEGACY_TOOL_DIRNAME", "LOGICAL_TOOL_PREFIX",
    "LOGICAL_TOOL_PREFIX_SLASH", "LOGICAL_REPORTS_PREFIX", "LOGICAL_REPORTS_PREFIX_SLASH",
    "LEGACY_VISUAL_PROOF_REL", "REPORTS_SHOTS_REL", "SHOTS_SPEC_REL",
    "REPORT_BACKUP_MANIFEST_REL", "REPORT_CRITERIA_AUDIT_REL",
}
PATH_FACADE_SYMBOLS = {
    "REPORTS", "SHOTS", "FIXTURES_SHOTS", "FIXTURES_VRT", "ANALYSIS", "LEGACY",
    "asset_root", "fixture_root", "analysis_root", "legacy_root",
    "vrt_fixture_root", "compat_visual_proof_root", "compat_vrt_root",
    "baseline_compat_path", "uv_weld_reference_dir", "uv_weld_reference_manifest",
    "classify", "TOOL_URL_PREFIX", "REPORTS_URL_PREFIX", "tool_url", "reports_url",
    "tool_logical", "reports_logical", "volume_root",
}
PATH_API_OWNERS = {}
PATH_API_OWNERS.update({s: "paths_hash" for s in PATH_HASH_SYMBOLS})
PATH_API_OWNERS.update({s: "paths" for s in PATH_FACADE_SYMBOLS})
PATH_SOURCE_MODULES = ("paths_hash", "rigcheck_util", "paths")
SKIP_LITERAL_KEYWORDS = {"help", "description", "epilog", "usage", "prog",
                         "choices", "metavar"}


def _module_id(rel: str) -> str:
    return f"{LOGICAL_TOOL_PREFIX}/{rel}"


def _snapshot(here, roots=None) -> Roots:
    if roots is not None:
        return roots
    here = Path(here).resolve()
    if here == Path(TOOL_REPO_ROOT).resolve():
        return get_roots()
    return Roots(tool_root=here, main_root=here.parent, reports_root=here / LOGICAL_TOOL_PREFIX)


def _walk_py_files(root: Path, *, only_init: bool = False):
    """Walk only scanned trees once, pruning skip dirs before descending (.git etc.)."""
    root = Path(root)
    for dirpath, dirnames, filenames in _os.walk(root):
        base = Path(dirpath)
        rel_parts = base.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            if only_init and name != "__init__.py":
                continue
            yield base / name


def _iter_scripts(root: Path) -> list[Path]:
    """registry 收编脚本 ∪ 盘上非跳过目录的 Python 脚本（未收编不等于不存在）。"""
    root = Path(root).resolve()
    paths = []
    try:
        import registry
        paths = [Path(p).resolve() for p in registry.script_paths(root)]
    except Exception:  # noqa: BLE001
        paths = []
    for p in _walk_py_files(root):
        if p.name == "__init__.py":
            continue
        if p.is_file():
            paths.append(p.resolve())
    paths = [p for p in paths if p.suffix == ".py" and p.name != "__init__.py" and p.is_file()]
    uniq = {p: p.relative_to(root).as_posix() for p in paths if p.is_relative_to(root)}
    return [p for p, _ in sorted(uniq.items(), key=lambda kv: kv[1])]


def _snapshot_py_rels(root: Path) -> list[str] | None:
    """从当前 Worker 的 RepoFacts 快照取 Python 文件清单；不可用/根不符返回 None。"""
    from core.repo_facts import repo_facts_for_current_worker
    snap = repo_facts_for_current_worker()
    if not isinstance(snap, dict) or not snap.get("root"):
        return None
    try:
        snap_root = Path(snap["root"]).resolve()
    except (OSError, ValueError):
        return None
    if snap_root != Path(root).resolve():
        return None
    inv = snap.get("inventory")
    entries = inv.get("files") if isinstance(inv, dict) else None
    if not isinstance(entries, list):
        return None
    rels = []
    for ent in entries:
        rel = ent.get("path") if isinstance(ent, dict) else None
        if not isinstance(rel, str) or not rel.endswith(".py"):
            continue
        parts = Path(rel).parts
        if any(part in SKIP_DIRS for part in parts):
            continue
        rels.append(rel)
    return sorted(set(rels))


def _iter_scripts_from_rels(root: Path, rels: list[str]) -> list[Path]:
    """与 `_iter_scripts` 同口径：快照 inventory 的非跳过 Python 脚本 ∪ registry 收编脚本。"""
    root = Path(root).resolve()
    paths = []
    for rel in rels:
        if Path(rel).name == "__init__.py":
            continue
        p = (root / rel).resolve()
        if p.is_file() and p.is_relative_to(root):
            paths.append(p)
    try:
        import registry
        paths.extend(Path(p).resolve() for p in registry.script_paths(root))
    except (ImportError, OSError, ValueError):
        return []
    paths = [p for p in paths if p.suffix == ".py" and p.name != "__init__.py" and p.is_file()]
    uniq = {p: p.relative_to(root).as_posix() for p in paths if p.is_relative_to(root)}
    return [p for p, _ in sorted(uniq.items(), key=lambda kv: kv[1])]


def _package_index(root: Path, snapshot_rels: list[str] | None = None) -> dict:
    out = {}
    if snapshot_rels is not None:
        files = [(root / rel) for rel in snapshot_rels if Path(rel).name == "__init__.py"]
    else:
        files = _walk_py_files(root, only_init=True)
    for p in files:
        rel = p.relative_to(root)
        pkg = rel.parent.as_posix().replace("/", ".")
        if pkg:
            out[pkg] = _module_id(rel.as_posix())
    return out


def _build_index(scripts: list[Path], root: Path, snapshot_rels: list[str] | None = None):
    dotted, stems = {}, defaultdict(list)
    for p in scripts:
        rel = p.relative_to(root).as_posix()
        dotted[rel[:-3].replace("/", ".")] = _module_id(rel)
        stems[p.stem].append(_module_id(rel))
    return dotted, _package_index(root, snapshot_rels), stems


def _resolve_module(dotted_name, dotted, packages, stems):
    if not dotted_name:
        return None
    target = dotted.get(dotted_name) or packages.get(dotted_name)
    if target:
        return target
    top = dotted_name.split(".")[0]
    target = packages.get(top) or dotted.get(top)
    if target:
        return target
    cands = stems.get(top) or []
    return cands[0] if len(cands) == 1 else None


def _collect_imports(nodes, rel, dotted, packages, stems, self_id):
    out = []
    pkg_parts = rel.split("/")[:-1]
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = _resolve_module(alias.name, dotted, packages, stems)
                if target and target != self_id:
                    out.append({"target": target, "line": node.lineno, "kind": "import",
                                "symbols": [alias.name.rsplit(".", 1)[-1]]})
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                up = node.level - 1
                base_parts = pkg_parts[:max(0, len(pkg_parts) - up)]
                base = ".".join([p for p in base_parts if p] + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            syms = []
            for alias in node.names:
                if alias.name == "*":
                    syms.append("*")
                    continue
                syms.append(alias.name)
                target = _resolve_module(f"{base}.{alias.name}" if base else alias.name,
                                         dotted, packages, stems)
                if target and target != self_id:
                    out.append({"target": target, "line": node.lineno, "kind": "from",
                                "symbols": [alias.name]})
            target = _resolve_module(base, dotted, packages, stems)
            if target and target != self_id:
                out.append({"target": target, "line": node.lineno, "kind": "from",
                            "symbols": sorted(set(syms))})
    # 去重（同一行同一目标合并 symbols）
    merged = {}
    for row in out:
        key = (row["target"], row["line"], row["kind"])
        merged.setdefault(key, set()).update(row["symbols"])
    return [{"target": t, "line": line, "kind": kind, "symbols": sorted(syms)}
            for (t, line, kind), syms in sorted(merged.items(),
                                                key=lambda kv: (kv[0][1], kv[0][0], kv[0][2]))]


def _collect_path_apis(nodes):
    apis, mods = [], set()
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in PATH_SOURCE_MODULES:
            mods.add(node.module)
            for alias in node.names:
                owner = PATH_API_OWNERS.get(alias.name)
                if owner:
                    apis.append({"symbol": alias.name, "owner": owner, "via": node.module,
                                 "line": node.lineno, "kind": "import"})
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in PATH_SOURCE_MODULES:
                    mods.add(alias.name)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            mod = node.value.id
            if mod in PATH_SOURCE_MODULES and node.attr in PATH_API_OWNERS:
                mods.add(mod)
                apis.append({"symbol": node.attr, "owner": PATH_API_OWNERS[node.attr],
                             "via": mod, "line": node.lineno, "kind": "attribute"})
    seen, out = set(), []
    for row in sorted(apis, key=lambda r: (r["line"], r["symbol"], r["via"], r["kind"])):
        key = (row["line"], row["symbol"], row["via"], row["kind"])
        if key not in seen:
            seen.add(key)
            out.append(row)
    return sorted(mods), out


def _is_environ_expr(node) -> bool:
    if isinstance(node, ast.Name) and node.id == "environ":
        return True
    if isinstance(node, ast.Attribute) and node.attr == "environ":
        return isinstance(node.value, ast.Name) and node.value.id in ("os", "posix", "nt")
    return False


def _collect_env_vars(nodes):
    found = []

    def add(name, line):
        if name and (name.startswith("RIGCHECK_") or name in ROOT_ENV_VARS):
            found.append({"name": name, "line": line, "root_contract": name in ROOT_ENV_VARS})

    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            fn = node.func
            if fn.attr in ("get", "pop", "setdefault") and _is_environ_expr(fn.value):
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    add(node.args[0].value, node.lineno)
            elif fn.attr == "getenv":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    add(node.args[0].value, node.lineno)
        elif isinstance(node, ast.Subscript) and _is_environ_expr(node.value):
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                add(node.slice.value, node.lineno)
    seen, out = set(), []
    for row in sorted(found, key=lambda r: (r["line"], r["name"])):
        key = (row["line"], row["name"])
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def _docstring_nodes(nodes):
    out = set()
    for node in nodes:
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    out.add(body[0].value)
    return out


def _parent_map(nodes):
    out = {}
    for node in nodes:
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def _markers(value: str) -> list[str]:
    norm = value.replace("\\", "/")
    return sorted({seg for seg in norm.split("/") if seg in LAYOUT_SEGMENTS})


_STRONG_LAYOUT_ROOTS = {
    LOGICAL_TOOL_PREFIX, VOLUME_ASSETS, VOLUME_DIST, VOLUME_BINDING,
    VOLUME_OPEN, MAIN_REPO_NAME,
}
_REGEX_FUNCS = {"sub", "subn", "compile", "match", "search", "fullmatch",
                "findall", "finditer", "split"}


def _is_path_literal_value(value: str) -> bool:
    if not value or len(value) > 200 or "://" in value:
        return False
    if any(ch.isspace() for ch in value):
        return False
    if not _markers(value):
        return False
    if "/" in value or "\\" in value:
        return True
    return value.strip("/\\") in _STRONG_LAYOUT_ROOTS


def _inside_regex_call(node, parents) -> bool:
    cur = node
    for _ in range(5):
        par = parents.get(cur)
        if par is None:
            return False
        if isinstance(par, ast.Call) and isinstance(par.func, ast.Attribute):
            if par.func.attr in _REGEX_FUNCS and isinstance(par.func.value, ast.Name) \
                    and par.func.value.id == "re":
                return True
        cur = par
    return False


def _fstring_path_like(parts: list[str]) -> bool:
    text = "".join(parts)
    if not text:
        return False
    if any(ch.isspace() for ch in text):
        return False
    return not any(tok in text for tok in ("：", "→", "`", "**", "，", "。"))


def _make_sanitizer(roots: Roots):
    """Build one scan’s path aliases, preserving sequential replacement order."""
    pairs = {}
    for label, path in (("<TOOL>", roots.tool_root), ("<MAIN>", roots.main_root),
                        ("<REPORTS>", roots.reports_root), ("<DIST>", roots.dist_root),
                        ("<ASSETS>", roots.assets_root)):
        if path is None:
            continue
        for raw in (str(path), Path(path).as_posix()):
            if raw and len(raw) > 1:
                pairs[raw] = label
                pairs[raw.replace("\\", "/")] = label
    def ordered(table):
        return tuple(sorted(table.items(), key=lambda kv: len(kv[0]), reverse=True))

    plain = ordered(pairs)
    source_pairs = pairs.copy()
    for raw, label in pairs.items():
        # The enclosing literal chooses its quote, not the path by itself.
        escaped = raw.replace("\\", "\\\\")
        for alias in (repr(raw)[1:-1], escaped,
                      escaped.replace("'", "\\'"), escaped.replace('"', '\\"')):
            source_pairs.setdefault(alias, label)
    rendered = ordered(source_pairs)
    fstring_pairs = source_pairs.copy()
    for raw, label in source_pairs.items():
        fstring_pairs.setdefault(raw.replace("{", "{{").replace("}", "}}"), label)
    formatted = ordered(fstring_pairs) if len(fstring_pairs) != len(source_pairs) else rendered

    def sanitize(text: str, *, source: bool = False, fstring: bool = False) -> str:
        table = formatted if fstring else rendered if source else plain
        for raw, label in table:
            text = text.replace(raw, label)
        return text

    return sanitize


def _flatten_binop(node, op_type):
    if isinstance(node, ast.BinOp) and isinstance(node.op, op_type):
        return _flatten_binop(node.left, op_type) + [node.right]
    return [node]


def _const_strs(nodes):
    out = []
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


def _join_like_nodes(nodes, parents):
    """把原始路径拼接归到最外层节点，避免同一表达式被拆成多条。"""
    out = []
    for node in nodes:
        parent = parents.get(node)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            if isinstance(parent, ast.BinOp) and isinstance(parent.op, type(node.op)):
                continue
            out.append(node)
        elif isinstance(node, ast.Call):
            out.append(node)
        elif isinstance(node, ast.JoinedStr):
            out.append(node)
    return out


def _is_bootstrap_stmt(stmt, src: str) -> bool:
    seg = ast.get_source_segment(src, stmt) or ""
    return "sys.path" in seg or ".path.insert" in seg or ".path.append" in seg


def _expr_file_level(node, levels):
    """若表达式是单纯从 __file__ 向上推导目录，返回层数（脚本目录=1，工具仓根=脚本深度），否则 None。"""
    if isinstance(node, ast.Call):
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else "")
        if name in ("str", "Path", "PurePath", "abspath", "realpath", "resolve") \
                and len(node.args) == 1 and not node.keywords:
            return _expr_file_level(node.args[0], levels)
        if name == "dirname" and len(node.args) == 1:
            inner = _expr_file_level(node.args[0], levels)
            return None if inner is None else inner + 1
        if isinstance(func, ast.Attribute) and func.attr in ("resolve", "absolute") \
                and not node.args and not node.keywords:
            return _expr_file_level(func.value, levels)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        inner = _expr_file_level(node.value, levels)
        return None if inner is None else inner + 1
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) \
            and node.value.attr == "parents":
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
            inner = _expr_file_level(node.value.value, levels)
            return None if inner is None else inner + node.slice.value + 1
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return 0
        return levels.get(node.id)
    return None


def _collect_manual_root_derivations(tree, nodes, parents, rel: str, src: str):
    """找出业务语义里手工从 __file__ / 脚本目录向上推工具仓根或主仓根的站点。

    允许纯 sys.path 引导（bootstrap-only）；只拦模块级根变量被业务读取、或在运行语句里
    直接内联根推导。根级脚本（depth=1）自身目录就是工具仓根，不在此规则内。
    """
    depth = len(Path(rel).with_suffix("").parts)
    if depth < 2:
        return []

    def enclosing_stmt(node):
        cur = node
        while cur in parents:
            cur = parents[cur]
            if isinstance(cur, ast.stmt):
                return cur
        return None

    levels = {"__file__": 0}
    root_vars = {}
    module_assigns = {}  # stmt -> [target names]
    for stmt in tree.body:
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            continue
        value = stmt.value
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        lv = _expr_file_level(value, levels)
        if lv is not None:
            for name in names:
                levels[name] = lv
                if lv >= depth:
                    root_vars[name] = lv
            module_assigns[stmt] = names

    # 模块级赋值语句中直接出现的 root 表达式（含条件表达式）；只认从 __file__/脚本目录本身推导，
    # 不把「引用已登记 root 变量的普通业务赋值」卷进来。
    base_levels = {k: v for k, v in levels.items() if v < depth}
    for stmt in tree.body:
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign)) or stmt in module_assigns:
            continue
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if names and any(_expr_file_level(n, base_levels) is not None
                         and _expr_file_level(n, base_levels) >= depth
                         for n in ast.walk(stmt.value)):
            module_assigns[stmt] = names
            for name in names:
                root_vars[name] = depth  # 表达式含条件分支，按最坏情况记

    semantic = []
    # 1) 模块级根变量被业务语句读取（传递经过另一个模块级根赋值也算）
    edges = defaultdict(set)
    direct = {}
    for node in nodes:
        if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
            continue
        if node.id not in root_vars:
            continue
        stmt = enclosing_stmt(node)
        if stmt is None or _is_bootstrap_stmt(stmt, src):
            continue
        if stmt in module_assigns:
            for target in module_assigns[stmt]:
                if target != node.id:
                    edges[target].add(node.id)
            continue
        direct.setdefault(node.id, []).append((node.lineno, stmt))
    contaminated = set(direct)
    changed = True
    while changed:
        changed = False
        for target, deps in edges.items():
            if target not in contaminated and deps & contaminated:
                contaminated.add(target)
                changed = True
    seen = set()
    for src_var in sorted(contaminated):
        lv = root_vars[src_var]
        for line, stmt in direct.get(src_var, []):
            key = (line, "manual-root-assignment", src_var, ast.unparse(stmt))
            if key in seen:
                continue
            seen.add(key)
            semantic.append({
                "line": line,
                "kind": "manual-root-assignment",
                "name": src_var,
                "level": lv,
                "depth": depth,
                "expr": ast.unparse(stmt).replace("\n", " ")[:160],
            })

    # 2) 运行语句里直接内联 __file__ 根推导（不在模块级根变量赋值里）
    for node in nodes:
        if not isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
            continue
        lv = _expr_file_level(node, levels)
        if lv is None or lv < depth:
            continue
        stmt = enclosing_stmt(node)
        if stmt is None or _is_bootstrap_stmt(stmt, src) or stmt in module_assigns:
            continue
        key = (node.lineno, "manual-root-inline", ast.unparse(node), ast.unparse(stmt))
        if key in seen:
            continue
        seen.add(key)
        semantic.append({
            "line": node.lineno,
            "kind": "manual-root-inline",
            "name": "",
            "level": lv,
            "depth": depth,
            "expr": ast.unparse(stmt).replace("\n", " ")[:160],
        })
    semantic.sort(key=lambda r: (r["line"], r["kind"], r["name"], r["expr"]))
    return semantic


def _collect_path_syntax(nodes, parents, sanitize):
    docs = _docstring_nodes(nodes)
    literals, joins = [], []  # type: list[dict], list[dict]

    def add_join(node, kind, hits, signature):
        expr = ast.unparse(node)
        joins.append({"line": node.lineno, "kind": kind, "expr": sanitize(expr),
                      "literals": hits, "signature": signature, "source_expr": expr})

    # 1) 布局路径字面量（跳过 docstring / help 文本 / f-string 片段）
    for node in nodes:
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if node in docs:
            continue
        par = parents.get(node)
        if isinstance(par, ast.keyword) and par.arg in SKIP_LITERAL_KEYWORDS:
            continue
        if isinstance(par, ast.JoinedStr) or _inside_regex_call(node, parents):
            continue
        value = sanitize(node.value)
        if _is_path_literal_value(value):
            literals.append({"line": node.lineno, "value": value,
                             "markers": _markers(value)})

    # 2) 原始路径拼接：/、+、os.path.join/joinpath、Path(...)、f-string
    for node in _join_like_nodes(nodes, parents):
        if _inside_regex_call(node, parents):
            continue
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            operands = _flatten_binop(node, type(node.op))
            strings = _const_strs(operands)
            hits = sorted({s for s in strings if _markers(s)})
            if not hits:
                continue
            kind = "path_join_div" if isinstance(node.op, ast.Div) else "path_concat_add"
            sep = " / " if kind == "path_join_div" else " + "
            parts = []
            for operand in operands:
                if isinstance(operand, ast.Constant) and isinstance(operand.value, str):
                    parts.append(repr(sanitize(operand.value)))
                else:
                    parts.append("<expr>")
            sig = sep.join(parts)
            add_join(node, kind, hits, sig)
        elif isinstance(node, ast.Call):
            func = node.func
            fname = func.id if isinstance(func, ast.Name) else (
                func.attr if isinstance(func, ast.Attribute) else "")
            if fname in ("Path", "PurePath", "PosixPath", "WindowsPath"):
                strings = _const_strs(node.args)
                hits = sorted({s for s in strings if _markers(s)})
                if not hits:
                    continue
                sig = "<Path>(" + ", ".join(
                    repr(sanitize(a.value)) if isinstance(a, ast.Constant) and isinstance(a.value, str)
                    else "<expr>" for a in node.args) + ")"
                add_join(node, "path_join_ctor", hits, sig)
            elif fname == "joinpath":
                strings = _const_strs(node.args)
                hits = sorted({s for s in strings if _markers(s)})
                if not hits:
                    continue
                sig = ".joinpath(" + ", ".join(
                    repr(sanitize(a.value)) if isinstance(a, ast.Constant) and isinstance(a.value, str)
                    else "<expr>" for a in node.args) + ")"
                add_join(node, "path_joinpath", hits, sig)
            elif fname == "join":
                recv = ast.unparse(func.value) if isinstance(func, ast.Attribute) else ""
                if recv not in ("os.path", "posixpath", "ntpath", "path"):
                    continue
                strings = _const_strs(node.args)
                hits = sorted({s for s in strings if _markers(s)})
                if not hits:
                    continue
                sig = "os.path.join(" + ", ".join(
                    repr(sanitize(a.value)) if isinstance(a, ast.Constant) and isinstance(a.value, str)
                    else "<expr>" for a in node.args) + ")"
                add_join(node, "os.path.join", hits, sig)
        elif isinstance(node, ast.JoinedStr):
            strings = [n.value for n in ast.walk(node)
                       if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            hits = sorted({s for s in strings if _markers(s)})
            if not hits:
                continue
            sig_parts = []
            for val in node.values:
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    sig_parts.append(sanitize(val.value))
                else:
                    sig_parts.append("{}")
            if not _fstring_path_like(sig_parts):
                continue
            add_join(node, "path_join_fstring", hits, "".join(sig_parts))

    literals.sort(key=lambda r: (r["line"], r["value"]))
    # 同一行同一签名只保留一条（f-string 内部常量不会进入 here）
    seen, uniq_joins = set(), []
    for row in sorted(joins, key=lambda r: (r["line"], r["kind"], r["signature"])):
        key = (row["line"], row["kind"], row["signature"], row["expr"])
        if key not in seen:
            seen.add(key)
            # Redact display evidence only after applying the existing signature and dedup.
            row["expr"] = sanitize(row.pop("source_expr"), source=True,
                                   fstring=row["kind"] == "path_join_fstring")
            row["literals"] = [sanitize(hit) for hit in row["literals"]]
            uniq_joins.append(row)
    return literals, uniq_joins


def _root_contract(roots: Roots) -> dict:
    def portable(p):
        if p is None:
            return ""
        s = roots.rel(p)
        if _os.path.isabs(s) or re.match(r"^[A-Za-z]:/", s):
            return f"<external>/{Path(p).name}"
        return s

    return {
        "resolver": f"{LOGICAL_TOOL_PREFIX}/paths_hash.py",
        "logical": {
            "tool": portable(roots.tool_root),
            "main": portable(roots.main_root),
            "reports": portable(roots.reports_root),
            "dist": portable(roots.dist_root),
            "assets": portable(roots.assets_root),
        },
        "env_overrides": sorted(ROOT_ENV_VARS),
        "markers": {"invar": INVAR_MARK, "dist": DIST_MARK},
    }


def _family(rel: str) -> str:
    return rel.split("/", 1)[0] if "/" in rel else "root"


def build_map(here=HERE, roots=None) -> dict:
    root = Path(here).resolve()
    snap = _snapshot(root, roots)
    sanitize = _make_sanitizer(snap)
    snapshot_rels = _snapshot_py_rels(root)
    if snapshot_rels is not None:
        scripts = _iter_scripts_from_rels(root, snapshot_rels)
        inventory_source = "snapshot"
    else:
        scripts = _iter_scripts(root)
        inventory_source = "walk"
    dotted, packages, stems = _build_index(scripts, root, snapshot_rels)
    modules = {}
    parse_errors = []
    for p in scripts:
        rel = p.relative_to(root).as_posix()
        mod_id = _module_id(rel)
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(src)
        except (SyntaxError, ValueError) as exc:
            parse_errors.append({"file": mod_id, "error": str(exc)})
            continue
        # Each rule keeps its own filter, but shares the module's BFS order and ancestry.
        nodes = tuple(ast.walk(tree))
        parents = _parent_map(nodes)
        imports = _collect_imports(nodes, rel, dotted, packages, stems, mod_id)
        path_mods, path_apis = _collect_path_apis(nodes)
        env_vars = _collect_env_vars(nodes)
        literals, joins = _collect_path_syntax(nodes, parents, sanitize)
        root_derivations = _collect_manual_root_derivations(tree, nodes, parents, rel, src)
        modules[mod_id] = {
            "family": _family(rel),
            "imports": imports,
            "path_modules": path_mods,
            "path_apis": path_apis,
            "env_vars": env_vars,
            "raw_joins": joins,
            "path_literals": literals,
            "manual_root_derivations": root_derivations,
        }

    edges = set()
    for mod_id, m in modules.items():
        for imp in m["imports"]:
            edges.add((mod_id, imp["target"], "import"))
        owners = defaultdict(set)
        for api in m["path_apis"]:
            owner = api["owner"]
            owners[owner].add(api["symbol"])
        for owner, syms in owners.items():
            target = f"{LOGICAL_TOOL_PREFIX}/{owner}.py"
            if target != mod_id:
                edges.add((mod_id, target, "path_api"))
        for ev in m["env_vars"]:
            edges.add((mod_id, f"env:{ev['name']}", "env"))
    edge_rows = [{"from": src, "to": dst, "kind": kind}
                 for src, dst, kind in sorted(edges)]
    api_uses = sum(len(m["path_apis"]) for m in modules.values())
    raw_join_count = sum(len(m["raw_joins"]) for m in modules.values())
    env_root_uses = sum(1 for m in modules.values()
                        for ev in m["env_vars"] if ev["root_contract"])
    lit_count = sum(len(m["path_literals"]) for m in modules.values())
    root_deriv_count = sum(len(m.get("manual_root_derivations") or []) for m in modules.values())
    summary = {
        "inventory_source": inventory_source,
        "scripts": len(scripts),
        "parsed": len(modules),
        "parse_errors": len(parse_errors),
        "path_api_consumer_modules": sum(1 for m in modules.values() if m["path_apis"]),
        "path_api_uses": api_uses,
        "root_env_uses": env_root_uses,
        "raw_join_sites": raw_join_count,
        "path_literal_sites": lit_count,
        "manual_root_derivation_sites": root_deriv_count,
        "edges": dict(sorted(Counter(e["kind"] for e in edge_rows).items())),
    }
    return {
        "schema": SCHEMA_MAP,
        "root_contract": _root_contract(snap),
        "summary": summary,
        "parse_errors": parse_errors,
        "modules": {k: modules[k] for k in sorted(modules)},
        "edges": edge_rows,
    }


def _add_occurrence(groups, key, item):
    groups[key].append(item)


def audit_map(mp: dict) -> dict:
    modules = mp.get("modules") or {}
    raw_sites, lit_groups, sig_groups, env_sites, root_sites = [], defaultdict(list), defaultdict(list), [], []
    for mod_id, m in sorted(modules.items()):
        approved = mod_id in APPROVED_PATH_FILES
        uses_api = bool(m.get("path_apis"))
        for rd in m.get("manual_root_derivations") or []:
            root_sites.append({"file": mod_id, **rd})
        for lit in m.get("path_literals", []):
            _add_occurrence(lit_groups, lit["value"],
                            {"file": mod_id, "line": lit["line"], "approved": approved})
        for site in m.get("raw_joins", []):
            row = {"file": mod_id, **site, "approved": approved, "uses_path_api": uses_api}
            raw_sites.append(row)
            _add_occurrence(sig_groups, site["signature"],
                            {"file": mod_id, "line": site["line"], "approved": approved,
                             "expr": site["expr"]})
        for ev in m.get("env_vars", []):
            if ev.get("root_contract"):
                env_sites.append({"file": mod_id, **ev, "approved": approved})

    duplicate_paths = []
    for value, occ in sorted(lit_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        files = sorted({o["file"] for o in occ})
        if len(files) >= 2:
            duplicate_paths.append({
                "value": value,
                "count": len(occ),
                "file_count": len(files),
                "files": files,
                "occurrences": sorted(occ, key=lambda o: (o["file"], o["line"])),
            })

    duplicate_joins = []
    for sig, occ in sorted(sig_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        files = sorted({o["file"] for o in occ})
        if len(files) >= 2:
            duplicate_joins.append({
                "signature": sig,
                "count": len(occ),
                "file_count": len(files),
                "files": files,
                "occurrences": sorted(occ, key=lambda o: (o["file"], o["line"])),
            })

    findings = []
    for site in raw_sites:
        findings.append({
            "rule": "raw-path-concat",
            "file": site["file"],
            "line": site["line"],
            "signature": site["signature"],
            "expr": site["expr"],
            "kind": site["kind"],
            "approved": site["approved"],
            "uses_path_api": site["uses_path_api"],
        })
    for group in duplicate_paths:
        for occ in group["occurrences"]:
            findings.append({
                "rule": "duplicate-path-literal",
                "file": occ["file"],
                "line": occ["line"],
                "signature": group["value"],
                "approved": occ["approved"],
            })
    for ev in env_sites:
        findings.append({
            "rule": "direct-root-env",
            "file": ev["file"],
            "line": ev["line"],
            "signature": ev["name"],
            "approved": ev["approved"],
        })
    for rd in root_sites:
        findings.append({
            "rule": "manual-root-derivation",
            "file": rd["file"],
            "line": rd["line"],
            "signature": f"{rd.get('kind', '')}:{rd.get('name', '')}:{rd.get('expr', '')}",
            "expr": rd.get("expr", ""),
            "approved": rd["file"] in APPROVED_PATH_FILES,
        })
    findings.sort(key=lambda r: (r["file"], r["line"], r["rule"], r["signature"]))

    def count_rule(rule):
        return sum(1 for f in findings if f["rule"] == rule)

    actionable = [f for f in findings if not f.get("approved")]
    summary = {
        "modules": len(modules),
        "findings": len(findings),
        "actionable": len(actionable),
        "by_rule": {
            "raw-path-concat": count_rule("raw-path-concat"),
            "duplicate-path-literal": count_rule("duplicate-path-literal"),
            "direct-root-env": count_rule("direct-root-env"),
            "manual-root-derivation": count_rule("manual-root-derivation"),
        },
        "actionable_by_rule": {
            "raw-path-concat": sum(1 for f in actionable if f["rule"] == "raw-path-concat"),
            "duplicate-path-literal": sum(1 for f in actionable if f["rule"] == "duplicate-path-literal"),
            "direct-root-env": sum(1 for f in actionable if f["rule"] == "direct-root-env"),
            "manual-root-derivation": sum(1 for f in actionable if f["rule"] == "manual-root-derivation"),
        },
        "duplicate_path_literal_groups": len(duplicate_paths),
        "duplicate_concat_signature_groups": len(duplicate_joins),
        "approved_raw_sites": sum(1 for s in raw_sites if s["approved"]),
        "raw_sites_without_path_api": sum(1 for s in raw_sites
                                          if not s["approved"] and not s["uses_path_api"]),
    }
    return {
        "schema": SCHEMA_AUDIT,
        "source_schema": mp.get("schema", ""),
        "root_contract": mp.get("root_contract", {}),
        "summary": summary,
        "duplicate_paths": duplicate_paths,
        "concatenated_paths": {
            "by_signature": duplicate_joins,
            "sites": raw_sites,
            "direct_root_env": env_sites,
        },
        "findings": findings,
    }


def finding_key(f: dict) -> str:
    return f"{f['file']}::{f['rule']}::{f['signature']}"


def baseline_counts(aud: dict) -> dict:
    counts = Counter(finding_key(f) for f in aud.get("findings", []) if not f.get("approved"))
    return dict(sorted(counts.items()))


def make_baseline(aud: dict) -> dict:
    counts = baseline_counts(aud)
    return {
        "schema": SCHEMA_BASELINE,
        "note": "存量路径债务冻结基线；只允许减少，不允许靠刷新基线吞掉新增违规。",
        "total": sum(counts.values()),
        "counts": counts,
    }


def check_audit(aud: dict, baseline: dict | None) -> dict:
    base_counts = (baseline or {}).get("counts") or {}
    current = Counter(finding_key(f) for f in aud.get("findings", []) if not f.get("approved"))
    violations, stale = [], []
    for key, n in sorted(current.items()):
        allowed = int(base_counts.get(key, 0))
        if n > allowed:
            violations.append({"key": key, "baseline": allowed,
                               "current": n, "added": n - allowed})
    for key, allowed in sorted(base_counts.items()):
        now = int(current.get(key, 0))
        if now < int(allowed):
            stale.append({"key": key, "baseline": int(allowed), "current": now})
    return {
        "schema": "path-architecture-check/v1",
        "ok": not violations,
        "current_total": sum(current.values()),
        "baseline_total": sum(int(v) for v in base_counts.values()),
        "violations": violations,
        "stale": stale,
        "actionable_summary": (aud.get("summary") or {}).get("actionable_by_rule", {}),
    }


def write_baseline(path, aud: dict) -> dict:
    data = make_baseline(aud)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, data, indent=1, newline=True, sort_keys=True)
    return data


def _md_cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_audit_md(aud: dict, map_summary: dict | None = None) -> str:
    s = aud.get("summary", {})
    lines = [
        "# 路径架构体检（path_architecture audit）",
        "",
        "> 由 `python3 infrastructure/inventory/path_architecture.py audit` 生成；"
        "完整机读结果见同目录 JSON。",
        "",
        "## 总览",
        "",
        "| 指标 | 数值 |",
        "| --- | ---: |",
        f"| 扫描模块 | {s.get('modules', 0)} |",
        f"| 原始路径拼接 | {(s.get('by_rule') or {}).get('raw-path-concat', 0)} |",
        f"| 重复路径字面量命中 | {(s.get('by_rule') or {}).get('duplicate-path-literal', 0)} |",
        f"| 绕过解析层的根环境变量访问 | {(s.get('by_rule') or {}).get('direct-root-env', 0)} |",
        f"| 可执行违规（非批准文件） | {s.get('actionable', 0)} |",
        f"| 重复路径字面量组 | {s.get('duplicate_path_literal_groups', 0)} |",
        f"| 重复拼接签名组 | {s.get('duplicate_concat_signature_groups', 0)} |",
        f"| 已批准解析层的拼接站点 | {s.get('approved_raw_sites', 0)} |",
        f"| 未走路径 API 且非批准的拼接 | {s.get('raw_sites_without_path_api', 0)} |",
        "",
    ]
    rc = aud.get("root_contract", {})
    if rc.get("logical"):
        lines += ["## 根契约快照", ""]
        for key in ("tool", "main", "reports", "dist", "assets"):
            lines.append(f"- `{key}`：`{_md_cell(rc['logical'].get(key, ''))}`")
        lines += ["", f"- 环境变量覆盖：`{'`, `'.join(rc.get('env_overrides', []))}`", ""]

    lines += ["## 重复路径字面量（跨文件）", ""]
    groups = aud.get("duplicate_paths", [])[:50]
    if groups:
        lines += ["| 路径字面量 | 出现次数 | 文件数 | 文件 |",
                  "| --- | ---: | ---: | --- |"]
        for g in groups:
            files = "、".join(f"`{_md_cell(f)}`" for f in g["files"][:8])
            if len(g["files"]) > 8:
                files += f" 等 {len(g['files'])} 个"
            lines.append(f"| `{_md_cell(g['value'])}` | {g['count']} | {g['file_count']} | {files} |")
        if len(aud.get("duplicate_paths", [])) > 50:
            lines += ["", f"仅展示前 50 组；共 {len(aud['duplicate_paths'])} 组，见 JSON。"]
    else:
        lines.append("无跨文件重复布局字面量。")
    lines.append("")

    lines += ["## 重复拼接签名（跨文件）", ""]
    dup_join = (aud.get("concatenated_paths") or {}).get("by_signature", [])[:30]
    if dup_join:
        lines += ["| 拼接签名 | 次数 | 文件数 | 文件 |", "| --- | ---: | ---: | --- |"]
        for g in dup_join:
            files = "、".join(f"`{_md_cell(f)}`" for f in g["files"][:6])
            lines.append(f"| `{_md_cell(g['signature'])}` | {g['count']} | {g['file_count']} | {files} |")
    else:
        lines.append("无跨文件重复拼接签名。")
    lines.append("")

    actionable_joins = [x for x in (aud.get("concatenated_paths") or {}).get("sites", [])
                        if not x.get("approved")]
    actionable_joins.sort(key=lambda x: (not x.get("uses_path_api"), x["file"], x["line"]))
    lines += ["## 原始拼接站点（非批准文件，按优先级排序）", ""]
    if actionable_joins:
        lines += ["| 文件 | 行 | 方式 | 表达式 | 签名 | 已用路径 API |",
                  "| --- | ---: | --- | --- | --- | --- |"]
        for site in actionable_joins[:60]:
            lines.append(
                f"| `{_md_cell(site['file'])}` | {site['line']} | `{site['kind']}` | "
                f"`{_md_cell(site['expr'])}` | `{_md_cell(site['signature'])}` | "
                f"{'是' if site.get('uses_path_api') else '否'} |")
        if len(actionable_joins) > 60:
            lines += ["", f"仅展示前 60 条；共 {len(actionable_joins)} 条，见 JSON。"]
    else:
        lines.append("无。")
    lines.append("")

    env_sites = [x for x in (aud.get("concatenated_paths") or {}).get("direct_root_env", [])
                 if not x.get("approved")]
    lines += ["## 绕过解析层的根环境变量访问", ""]
    if env_sites:
        lines += ["| 文件 | 行 | 环境变量 |", "| --- | ---: | --- |"]
        for ev in env_sites[:40]:
            lines.append(f"| `{_md_cell(ev['file'])}` | {ev['line']} | `{ev['name']}` |")
    else:
        lines.append("无。")
    lines += [
        "",
        "## 修改标准",
        "",
        "见同目录 `PATH_ARCHITECTURE_STANDARD.md`；执行 `path_architecture.py check` 做增量闸门。",
        "",
    ]
    return "\n".join(lines)


def _load_or_build_map(root: Path, map_path=None) -> dict:
    if map_path:
        return read_json(Path(map_path))
    return build_map(root)


def _report_incomplete_scan(mp: dict) -> bool:
    errors = mp.get("parse_errors") or []
    if not errors:
        return False
    first = errors[0]
    print(f"path architecture: incomplete scan ({len(errors)} parse errors): "
          f"{first['file']}: {first['error']}", file=_sys.stderr)
    return True


def _default_reports_arch(root: Path) -> Path:
    snap = _snapshot(root)
    return snap.reports_root / "architecture"


def _load_baseline(path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {"schema": SCHEMA_BASELINE, "counts": {}, "total": 0}
    try:
        data = read_json(p)
    except (OSError, ValueError):
        return {"schema": SCHEMA_BASELINE, "counts": {}, "total": 0}
    return data if isinstance(data, dict) else {"schema": SCHEMA_BASELINE, "counts": {}, "total": 0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="path_architecture.py",
                                 description="路径架构测绘 / 体检 / 可执行治理")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=str(HERE), help="仓库根（默认本工具仓）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_map = sub.add_parser("map", parents=[common], help="生成真实路径依赖文件")
    p_map.add_argument("--out", default=None, help="默认 reports/architecture/path_dependencies.json")

    p_audit = sub.add_parser("audit", parents=[common], help="找出重复路径与原始拼接")
    p_audit.add_argument("--map", dest="map_in", default=None)
    p_audit.add_argument("--out", default=None, help="默认 reports/architecture/path_audit.json")
    p_audit.add_argument("--md", default=None, help="可选：输出 Markdown 摘要")

    p_check = sub.add_parser("check", parents=[common], help="按基线执行增量闸门")
    p_check.add_argument("--map", dest="map_in", default=None)
    p_check.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    p_check.add_argument("--quiet", action="store_true")

    p_base = sub.add_parser("baseline", parents=[common], help="显式刷新冻结基线")
    p_base.add_argument("--map", dest="map_in", default=None)
    p_base.add_argument("--out", default=str(DEFAULT_BASELINE))
    p_base.add_argument("--force", action="store_true",
                        help="确认是债务减少/迁移后的受控基线刷新")

    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    arch_dir = _default_reports_arch(root)

    if a.cmd == "map":
        mp = build_map(root)
        out = Path(a.out) if a.out else arch_dir / "path_dependencies.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, mp, indent=1, newline=True)
        print(f"path map: {mp['summary']['parsed']} modules / "
              f"{mp['summary']['path_api_consumer_modules']} path-api consumers -> {out}")
        return 0

    if a.cmd == "audit":
        mp = _load_or_build_map(root, a.map_in)
        aud = audit_map(mp)
        out = Path(a.out) if a.out else arch_dir / "path_audit.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, aud, indent=1, newline=True)
        if a.md:
            md_path = Path(a.md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(md_path, render_audit_md(aud, mp.get("summary")))
        s = aud["summary"]
        print(f"path audit: raw={s['by_rule']['raw-path-concat']} "
              f"dup-literal={s['by_rule']['duplicate-path-literal']} "
              f"root-env={s['by_rule']['direct-root-env']} "
              f"actionable={s['actionable']} -> {out}")
        return 0

    if a.cmd == "check":
        mp = _load_or_build_map(root, a.map_in)
        if _report_incomplete_scan(mp):
            return 2
        aud = audit_map(mp)
        base = _load_baseline(a.baseline)
        res = check_audit(aud, base)
        if not a.quiet:
            print(f"path check: current={res['current_total']} baseline={res['baseline_total']} "
                  f"violations={len(res['violations'])} stale={len(res['stale'])}")
            for v in res["violations"][:20]:
                print(f"  NEW {v['key']} (baseline={v['baseline']}, current={v['current']})")
            if len(res["violations"]) > 20:
                print(f"  ... +{len(res['violations']) - 20} more")
        return 0 if res["ok"] else 1

    if a.cmd == "baseline":
        if Path(a.out).resolve() == DEFAULT_BASELINE.resolve() and Path(a.out).exists() and not a.force:
            print("refuse: refreshing the default baseline requires --force")
            return 2
        mp = _load_or_build_map(root, a.map_in)
        if _report_incomplete_scan(mp):
            return 2
        aud = audit_map(mp)
        data = write_baseline(a.out, aud)
        print(f"path baseline: {data['total']} frozen entries -> {a.out}")
        return 0

    return 2


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(main())