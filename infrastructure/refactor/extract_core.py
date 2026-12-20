#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_core.py — tier A 机械重构：把顶层纯函数下沉到 core 并保留重导出。

只做「纯顶层函数搬迁」这一类安全动作：
  · 选择源文件里的顶层 `def`/`async def`；
  · 收集函数实际引用的顶层 import，只把用到的 alias 写进目标 core 模块；
  · 源文件移除函数并插入 `from core.<mod> import ...` 重导出；
  · 目标模块已存在时追加函数并复用已有 import；
  · 拒绝未选中的模块常量/helper、来源 `tools.*` 依赖、`global` 改写和动态作用域访问。

参数收口、状态类拆分、旧位置参数兼容层清理不属于本工具，仍需人工处理。

用法：
  python3 infrastructure/refactor/extract_core.py \
      --source tools/uv/uv_foo.py --dest core/uv_foo_geom.py \
      --symbols foo _bar [--root .] [--write]

默认 dry-run，不写文件；加 `--write` 才原子落盘。
"""
from __future__ import annotations

import argparse
import ast
import builtins
import dataclasses
import os
import sys
import symtable
import uuid
from pathlib import Path

_SPECIAL_GLOBALS = frozenset({
    "__name__", "__file__", "__doc__", "__package__", "__spec__",
    "__loader__", "__builtins__", "__annotations__", "__cached__",
})
_DYNAMIC_SCOPE_CALLS = frozenset({"globals", "locals", "vars", "eval", "exec", "__import__"})
_ANNOTATION_SCOPE_CALLS = _DYNAMIC_SCOPE_CALLS


class RefactorError(ValueError):
    """输入不满足 tier A 约束时抛出；由 CLI 转成非零退出码。"""


@dataclasses.dataclass
class MovePlan:
    root: Path
    source: Path
    dest: Path
    symbols: list[str]
    source_text: str
    source_new: str
    dest_text: str
    changed_files: list[Path]
    dest_created: bool


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _resolve_inside(root: Path, value: str, label: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    root = root.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise RefactorError(f"{label} 必须位于仓库根目录内: {value}") from exc
    return path


def _module_name(path: Path, root: Path) -> str:
    rel = path.relative_to(root)
    if rel.suffix != ".py":
        raise RefactorError(f"目标模块必须是 .py 文件: {rel.as_posix()}")
    parts = list(rel.with_suffix("").parts)
    if not parts or any(not part.isidentifier() for part in parts):
        raise RefactorError(f"目标模块路径不是合法 Python 包路径: {rel.as_posix()}")
    return ".".join(parts)


def _bound_alias_name(node: ast.AST, alias: ast.alias) -> str:
    if alias.asname:
        return alias.asname
    if isinstance(node, ast.Import):
        return alias.name.split(".")[0]
    return alias.name


def _import_signature(node: ast.AST, alias: ast.alias):
    if isinstance(node, ast.Import):
        return ("import", 0, "", alias.name, alias.asname)
    return ("from", getattr(node, "level", 0), node.module or "", alias.name, alias.asname)


def _render_import_subset(node: ast.AST, aliases: list[ast.alias]) -> str:
    rendered = [a.name + (" as " + a.asname if a.asname else "") for a in aliases]
    if isinstance(node, ast.Import):
        return "import " + ", ".join(rendered)
    prefix = "." * getattr(node, "level", 0) + (node.module or "")
    return "from " + prefix + " import " + ", ".join(rendered)


def _stmt_span(node: ast.AST) -> tuple[int, int]:
    start = node.lineno
    for dec in getattr(node, "decorator_list", []):
        start = min(start, dec.lineno)
    return start, node.end_lineno


def _function_nodes(tree: ast.Module) -> dict[str, ast.AST]:
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
    return out


def _module_bindings(tree: ast.Module):
    """返回 (defs, constants, imports)。

    imports: bound_name -> (node, alias)。
    """
    defs = {}
    constants = set()
    imports = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if any(a.name == "*" for a in node.names):
                raise RefactorError("源/目标模块存在 star import，无法静态判定绑定，拒绝自动拆分")
            for alias in node.names:
                if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                    continue
                imports[_bound_alias_name(node, alias)] = (node, alias)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            constants.add(node.target.id)
    return defs, constants, imports


def _signature_required_names(node: ast.AST, future_annotations: bool) -> set[str]:
    names = set()
    parts = list(getattr(node, "decorator_list", []))
    args = node.args
    parts.extend(args.defaults)
    parts.extend(x for x in args.kw_defaults if x is not None)
    if not future_annotations:
        parts.extend(x.annotation for x in list(args.posonlyargs) + list(args.args)
                     + list(args.kwonlyargs) if x.annotation is not None)
        if args.vararg is not None and args.vararg.annotation is not None:
            parts.append(args.vararg.annotation)
        if args.kwarg is not None and args.kwarg.annotation is not None:
            parts.append(args.kwarg.annotation)
        if node.returns is not None:
            parts.append(node.returns)
    for part in parts:
        for sub in ast.walk(part):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                names.add(sub.id)
    return names


def _function_globals(source_text: str, filename: str, symbol: str):
    """返回 (global refs, globally assigned names)。"""
    table = symtable.symtable(source_text, filename, "exec")
    target = None
    for child in table.get_children():
        if child.get_name() == symbol and child.get_type() == "function":
            target = child
            break
    if target is None:
        raise RefactorError(f"无法分析函数全局引用: {symbol}")
    refs = set()
    assigned = set()
    stack = [target]
    while stack:
        current = stack.pop()
        for sym in current.get_symbols():
            name = sym.get_name()
            if sym.is_referenced() and sym.is_global():
                refs.add(name)
            if sym.is_assigned() and sym.is_global():
                assigned.add(name)
        stack.extend(current.get_children())
    return refs, assigned


def _dynamic_scope_calls(node: ast.AST) -> set[str]:
    hits = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
            if sub.func.id in _DYNAMIC_SCOPE_CALLS:
                hits.add(sub.func.id)
    return hits


def _remove_spans(text: str, spans: list[tuple[int, int]]) -> str:
    lines = text.splitlines(keepends=True)
    for start, end in sorted(spans, reverse=True):
        del lines[start - 1:end]
    result = "".join(lines)
    # 只在删除后的连接处可能出现 >2 个空行；统一压到 PEP8 顶层两空行。
    while "\n\n\n\n" in result:
        result = result.replace("\n\n\n\n", "\n\n\n")
    return result


def _last_import_end(tree: ast.Module) -> int:
    last = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = max(last, node.end_lineno)
    return last


def _docstring_end(tree: ast.Module) -> int:
    if tree.body:
        first = tree.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                and isinstance(first.value.value, str):
            return first.end_lineno
    return 0


def _insert_after_line(text: str, line_no: int, block_lines: list[str],
                       *, blank_before_if_no_import: bool = False) -> str:
    lines = text.splitlines(keepends=True)
    insert_at = min(max(line_no, 0), len(lines))
    additions = []
    if blank_before_if_no_import and insert_at > 0:
        prev = lines[insert_at - 1] if insert_at <= len(lines) else ""
        if prev.strip():
            additions.append("\n")
    additions.extend(block_lines)
    nxt = lines[insert_at] if insert_at < len(lines) else ""
    if nxt and nxt.strip():
        if additions and not additions[-1].endswith("\n"):
            additions[-1] += "\n"
        if additions and additions[-1].strip():
            additions.append("\n")
    if additions and not additions[-1].endswith("\n"):
        additions[-1] += "\n"
    return "".join(lines[:insert_at] + additions + lines[insert_at:])


def _future_imports(tree: ast.Module) -> list[str]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            out.append(_render_import_subset(node, list(node.names)))
    return out


def _render_sort_names(names: list[str], prefix_len: int) -> str:
    one_line = ", ".join(names)
    if prefix_len + len(one_line) <= 88:
        return one_line
    body = "".join("    " + name + ",\n" for name in names)
    return "(\n" + body + ")"


def _build_dest_import_lines(import_lines: list[str]) -> list[str]:
    return [line + "\n" for line in import_lines]


def _plan_move(root: Path, source_arg: str, dest_arg: str, symbols: list[str]) -> MovePlan:
    root = root.resolve()
    source = _resolve_inside(root, source_arg, "--source")
    dest = _resolve_inside(root, dest_arg, "--dest")
    if not source.is_file():
        raise RefactorError(f"源文件不存在: {source_arg}")
    if source == dest:
        raise RefactorError("源文件与目标文件不能相同")
    dest_rel = dest.relative_to(root)
    if len(dest_rel.parts) < 2 or dest_rel.parts[0] != "core":
        raise RefactorError("tier A 目标必须位于 core/ 目录下（例如 core/uv_x_geom.py）")
    if dest.name == "__init__.py":
        raise RefactorError("目标模块不能是 __init__.py")
    if not symbols:
        raise RefactorError("至少指定一个 --symbols")
    if len(set(symbols)) != len(symbols):
        raise RefactorError("--symbols 不允许重复")

    module_name = _module_name(dest, root)
    source_text = source.read_text(encoding="utf-8")
    try:
        source_tree = ast.parse(source_text, filename=str(source))
        dest_tree = ast.parse(dest.read_text(encoding="utf-8"), filename=str(dest)) if dest.exists() else None
    except SyntaxError as exc:
        raise RefactorError(f"解析失败: {exc}") from exc

    source_defs = _function_nodes(source_tree)
    missing = [name for name in symbols if name not in source_defs]
    if missing:
        raise RefactorError("仅支持搬移顶层函数，以下名称不存在或不是顶层函数: "
                            + ", ".join(missing))
    selected = [name for name in source_defs if name in set(symbols)]
    selected_set = set(selected)

    source_all_defs, source_consts, source_imports = _module_bindings(source_tree)
    if dest_tree is not None:
        dest_defs, dest_consts, dest_imports = _module_bindings(dest_tree)
        dest_bindings = set(dest_defs) | dest_consts | set(dest_imports)
    else:
        dest_defs, dest_consts, dest_imports = {}, set(), {}
        dest_bindings = set()
    collisions = sorted(set(selected) & dest_bindings)
    if collisions:
        raise RefactorError("目标模块已存在同名绑定: " + ", ".join(collisions))

    future_annotations = any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__"
        and any(a.name == "annotations" for a in n.names)
        for n in source_tree.body)
    allowed_builtins = set(dir(builtins)) | _SPECIAL_GLOBALS
    needed_imports: dict[str, tuple[ast.AST, ast.alias]] = {}
    for name in selected:
        node = source_defs[name]
        dynamic = _dynamic_scope_calls(node)
        if dynamic:
            raise RefactorError(f"{name} 使用动态作用域调用，无法自动验证搬迁后语义: "
                                + ", ".join(sorted(dynamic)))
        refs, assigned = _function_globals(source_text, str(source), name)
        refs.update(_signature_required_names(node, future_annotations))
        for bad in sorted(assigned):
            raise RefactorError(f"{name} 会改写全局变量 {bad}，不属于 tier A 纯函数")
        for ref in sorted(refs):
            if ref in selected_set or ref in allowed_builtins or ref in dest_bindings:
                continue
            if ref in source_imports:
                imp_node, alias = source_imports[ref]
                mod = getattr(imp_node, "module", "") or ""
                level = getattr(imp_node, "level", 0)
                if isinstance(imp_node, ast.Import) or level == 0:
                    tops = [alias.name] if isinstance(imp_node, ast.Import) else [mod]
                    if any(t == "tools" or t.startswith("tools.") for t in tops):
                        raise RefactorError(
                            f"{name} 依赖工具层 import {ref}，下沉 core 会形成反向依赖")
                needed_imports[ref] = (imp_node, alias)
                continue
            if ref in source_all_defs or ref in source_consts:
                raise RefactorError(
                    f"{name} 依赖未搬迁的模块级符号 {ref}；请一起加入 --symbols 或手工拆为 tier B")
            raise RefactorError(f"{name} 引用了无法解析的全局名 {ref}")

    # 按源文件 import 顺序汇总，每个语句只保留真正用到的 alias。
    by_stmt = []
    for imp_node, alias in needed_imports.values():
        for entry in by_stmt:
            if entry[0] is imp_node:
                entry[1].append(alias)
                break
        else:
            by_stmt.append([imp_node, [alias]])
    rendered_imports = [_render_import_subset(node, aliases) for node, aliases in by_stmt]

    # 目标模块已有同名 import 时核对来源；未绑定的 alias 按源语句补 import。
    missing_by_stmt = []
    for imp_node, aliases in by_stmt:
        missing_aliases = []
        for alias in aliases:
            bound = _bound_alias_name(imp_node, alias)
            src_sig = _import_signature(imp_node, alias)
            if bound in dest_bindings:
                if bound not in dest_imports:
                    raise RefactorError(f"目标模块已存在同名非 import 绑定: {bound}")
                d_node, d_alias = dest_imports[bound]
                if _import_signature(d_node, d_alias) != src_sig:
                    raise RefactorError(f"目标模块已有不同来源的 import 绑定: {bound}")
                continue
            if bound in dest_consts or bound in dest_defs:
                raise RefactorError(f"目标模块已存在同名绑定: {bound}")
            missing_aliases.append(alias)
        if missing_aliases:
            missing_by_stmt.append(_render_import_subset(imp_node, missing_aliases))
    new_dest_imports = missing_by_stmt

    # 源文件移除函数并插入重导出 import。
    lines = source_text.splitlines(keepends=True)
    spans = [_stmt_span(source_defs[name]) for name in selected]
    body_text = _remove_spans(source_text, spans)
    body_tree = ast.parse(body_text, filename=str(source))
    last_import = _last_import_end(body_tree)
    insert_line = last_import or _docstring_end(body_tree)
    source_new = _make_reexport_text(
        body_text, source_text, body_tree, last_import, module_name, selected)
    del insert_line

    # 目标模块内容：新文件写入 header/future/import/functions；已有文件追加。
    function_blocks = []
    for name in selected:
        start, end = _stmt_span(source_defs[name])
        function_blocks.append("".join(lines[start - 1:end]).rstrip("\n"))

    dest_created = dest_tree is None
    futures = _future_imports(source_tree)
    if dest_tree is None:
        rel_src = _rel(source, root)
        header = (
            "# -*- coding: utf-8 -*-\n"
            f'"""核心纯函数模块（由 {rel_src} 机械下沉）。\n\n'
            "由 infrastructure/refactor/extract_core.py 生成；策略、状态与兼容层不放在这里。\n"
            '"""'
        )
        sections = [header]
        if futures:
            sections.append("\n".join(futures))
        if rendered_imports:
            sections.append("\n".join(rendered_imports))
        sections.extend(function_blocks)
        dest_new = "\n\n".join(s.rstrip("\n") for s in sections) + "\n"
    else:
        dest_text = dest.read_text(encoding="utf-8")
        existing_futures = _future_imports(dest_tree)
        missing_futures = [f for f in futures if f not in existing_futures]
        if missing_futures:
            raise RefactorError(
                "目标模块缺少来源的 future import（请手工对齐或改用新目标文件）: "
                + ", ".join(missing_futures))
        if new_dest_imports:
            dest_last_import = _last_import_end(dest_tree)
            insert_at = dest_last_import or _docstring_end(dest_tree)
            dest_text = _insert_after_line(
                dest_text, insert_at,
                [line + "\n" for line in new_dest_imports],
                blank_before_if_no_import=(dest_last_import == 0),
            )
        dest_text = dest_text.rstrip("\n")
        additions = "\n\n".join(function_blocks)
        dest_new = dest_text + "\n\n\n" + additions + "\n" if dest_text else additions + "\n"

    changed = [source, dest]
    return MovePlan(root=root, source=source, dest=dest, symbols=selected,
                    source_text=source_text, source_new=source_new,
                    dest_text=dest_new, changed_files=changed,
                    dest_created=dest_created)


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}.{uuid.uuid4().hex}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _make_reexport_text(body_text: str, source_text: str, body_tree: ast.Module,
                         last_import: int, module_name: str,
                         symbols: list[str]) -> str:
    insert_line = last_import or _docstring_end(body_tree)
    prefix = f"from {module_name} import "
    names_text = _render_sort_names(symbols, len(prefix))
    import_line = prefix + names_text + "\n"
    if "sys.path.insert" in source_text:
        import_line = import_line.rstrip("\n") + "  # noqa: E402\n"
    return _insert_after_line(
        body_text, insert_line, [import_line],
        blank_before_if_no_import=(last_import == 0),
    )


def apply_plan(plan: MovePlan) -> None:
    _write_text_atomic(plan.source, plan.source_new)
    _write_text_atomic(plan.dest, plan.dest_text)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="把顶层纯函数机械下沉到 core 并保留重导出")
    p.add_argument("--root", default=".", help="仓库根目录，默认当前目录")
    p.add_argument("--source", required=True, help="源文件（仓库相对路径或绝对路径）")
    p.add_argument("--dest", required=True, help="目标 core 模块路径（必须在 core/ 下）")
    p.add_argument("--symbols", nargs="+", required=True, help="要搬移的顶层函数名")
    p.add_argument("--write", action="store_true", help="原子写入；默认只做 dry-run")
    return p


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        plan = _plan_move(Path(args.root), args.source, args.dest, list(args.symbols))
    except RefactorError as exc:
        print(f"extract_core: error: {exc}", file=sys.stderr)
        return 1
    mode = "write" if args.write else "dry-run"
    print(f"[{mode}] {_rel(plan.source, plan.root)} -> {_rel(plan.dest, plan.root)}")
    print("symbols: " + ", ".join(plan.symbols))
    if not args.write:
        print("(未写入；加 --write 执行)")
        return 0
    apply_plan(plan)
    for path in plan.changed_files:
        print("wrote: " + _rel(path, plan.root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
