# AI生成
"""code_index.py — 代码级反查：符号在哪（symbols）/ 谁引用了它（refs）。

动机（锐评 R44-F2/F3，2026-12-05）：`_rigcheck` 221 个顶层脚本、57,175 行、1,145 个顶层
函数，而现役三张图（`run.py --help` 子命令、`rigcheck_tools.TOOLS`、`docs/016` 索引）都停在
**文件级**；调用关系一半是字符串契约（144 个脚本只被别的脚本以字符串/注释提及），问
「这个数字在哪算的」「改这个签名会炸谁」只能全仓 grep。本模块补这两条只读通道：

    run.py symbols <正则>     # 顶层函数/类/模块命中（AST，不 import 被执行件）
    run.py refs <脚本词干>    # import 边 / 字符串提及 / run.py 登记 / docs 引用

口径（写清楚，别当完整调用图）：
  · import 边只认 AST 的 `import x` / `from x import`；`importlib`、`__import__`、
    subprocess 起 `x.py` 仍算「字符串提及」——本仓大量脚本是 path-driven，这是事实不是缺陷。
  · `refs` 的 docs 侧扫 `docs/*.md` 的裸词干出现，不做语义判断。
  · 只读：不 import 被扫模块、不写任何文件（--json 只打 stdout）。

纯 stdlib，可单跑，也被 `run.py` 以模块 import 驱动（不进 `rigcheck_tools.TOOLS` 台账）。
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import warnings
from pathlib import Path

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT, bytes_digest  # noqa: E402
HERE = TOOL_REPO_ROOT

# 工具族目录：分层后的真源位置（2026-12-12）。
# 不写死名单：族是「顶层目录 + __init__.py」这个结构事实，写死就等着下一次搬家漏掉
# （weight/ shot/ 都是后加的）。tests/archive/reports 是测试、历史与读数，不是工具族。
_SKIP_FAMILIES = {"tests", "archive", "reports", "vendor", "node_modules"}


def families(here: Path = HERE) -> list:
    return sorted(d.name for d in Path(here).iterdir()
                  if d.is_dir() and d.name not in _SKIP_FAMILIES
                  and not d.name.startswith((".", "_"))
                  and (d / "__init__.py").is_file())
from rigcheck_util import ensure_utf8_stdio, tool_repo_root, main_repo_root  # noqa: E402  直跑时 ✓/→ 撞 GBK 控制台（docs/143）
from paths import tool_logical  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ROOT = main_repo_root(HERE)

_MAX_MENTIONS = 60
_MAX_DOCS = 12


def repo_rel(p: Path, root: Path) -> str:
    """仓内相对路径（可换机）；仓外回退文件名。"""
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def source_rel(p: Path, root: Path) -> str:
    """脚本文件对外展示统一用逻辑路径 `_rigcheck/...`（worktree 检出名不同也不漂）。"""
    tool = tool_repo_root(root)
    try:
        return tool_logical(p.resolve().relative_to(tool.resolve()).as_posix())
    except ValueError:
        return repo_rel(p, root)


def _first_doc_line(node) -> str:
    d = ast.get_docstring(node) or ""
    for line in d.strip().splitlines():
        if line.strip():
            return " ".join(line.split())[:90]
    return ""


def scan_modules(here: Path = HERE, include_tests: bool = False) -> dict:
    """AST 扫全部规范脚本 → {词干: {path, doc, imports, defs}}。

    扫描面统一走 `registry.script_paths`（根级 + 族目录 + 分层），不在本模块维护
    第二套目录遍历口径；否则族/分层规则演进时这里会静默漏脚本。
    解析失败的文件跳过并在 `_parse_errors` 里留名（不静默消失）。

    消费者迁移：Worker 持有当前仓库的 RepoFactsSnapshot 时，直接消费其 AST 事实
    （不再重复 ast.parse）；无快照、snapshot_id 不符或字段不完整时回退原有扫描。
    快照模式不携带源码文本，`references` 需要时再按 path 读取。
    """
    files = _module_paths(here, include_tests)
    try:
        from infrastructure.ci import repo_facts as _rf
        snap = _rf.repo_facts_for_current_worker()
    except (ImportError, OSError, ValueError):
        snap = None
    if snap and snap.get("root"):
        try:
            same_root = Path(snap["root"]).resolve() == Path(here).resolve()
        except (OSError, ValueError):
            same_root = False
        if same_root:
            from_snap = _scan_from_snapshot(files, Path(here), snap)
            if from_snap is not None:
                return from_snap
    return _scan_module_paths(files,
                              cache_root=here if here.resolve() == Path(TOOL_REPO_ROOT).resolve() else None)


def _scan_from_snapshot(files, here: Path, snap: dict):
    """从共享快照组装与 `_scan_module_paths` 同形结果；缺任一文件事实返回 None 回退。"""
    ast_facts = snap.get("ast") or {}
    parse_errors = snap.get("parse_errors") or {}
    mods, errors = {}, []
    for p in files:
        if p.stem in mods:
            continue
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            try:
                rel = p.resolve().relative_to(here.resolve()).as_posix()
            except ValueError:
                return None
        if rel in parse_errors:
            errors.append(f"{p.name}: {parse_errors[rel]}")
            continue
        facts = ast_facts.get(rel)
        if not isinstance(facts, dict):
            return None
        mods[p.stem] = {
            "path": p,
            "doc": facts.get("doc", ""),
            "imports": list(facts.get("imports") or []),
            "defs": [dict(d) for d in (facts.get("defs") or [])],
        }
    mods["_parse_errors"] = errors
    return mods


def _module_text(m: dict) -> str:
    """模块源码文本：快照模式未携带 text 时按需读取；旧扫描模式直接返回缓存文本。"""
    if "text" in m:
        return m.get("text") or ""
    p = m.get("path")
    if not p:
        return ""
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _module_paths(here, include_tests):
    import registry
    files = list(registry.script_paths(here))
    # tests/ is not a tool inventory; use it only for an explicit test search.
    if include_tests:
        files += sorted((here / "tests").glob("test_*.py"))
    return files


def _scan_module_paths(files, cache_root=None):
    from infrastructure.ci import gate_cache as _gc
    cache_tag = "code_index_ast_v3"
    if cache_root is not None:
        _gc.facts_load(cache_tag)
    mods, errors = {}, []
    for p in files:
        if p.stem in mods:
            continue          # 根级与族级同名时以先扫到的为准（同名本身就是 dup_gate 的事）
        stem = p.stem
        rel = sig = None
        if cache_root is not None:
            try:
                rel = p.relative_to(cache_root).as_posix()
                st = p.stat()
                # 不只 (mtime_ns, size)：加 ctime_ns 后，同大小 + utime 保留 mtime 的
                # 内容替换也会变签名（写文件/改时间戳都会推进 ctime）。
                sig = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            except (ValueError, OSError):
                rel = None
        hit = _gc.facts_get(cache_tag, rel, sig) if rel is not None else None
        if hit is not None:
            if hit.get("error"):
                errors.append(f"{p.name}: {hit['error']}")
                continue
            mods[stem] = {
                "path": p,
                "doc": hit.get("doc", ""),
                "imports": list(hit.get("imports") or []),
                "defs": list(hit.get("defs") or []),
                "text": hit.get("text", ""),
            }
            continue
        try:
            raw = p.read_bytes()
        except OSError as e:
            errors.append(f"{p.name}: {e}")
            continue
        src = raw.decode("utf-8", "replace")
        try:
            # 存量脚本里有非法转义串（Path 字面量），ast.parse 会往 stderr 喷 SyntaxWarning
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(src)
        except (SyntaxError, ValueError) as e:
            errors.append(f"{p.name}: {e}")
            if rel is not None:
                _gc.facts_put(cache_tag, rel, sig, {"error": str(e), "sha1": bytes_digest(raw, "sha1")})
            continue
        imports = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    imports.add(a.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                imports.add(n.module.split(".")[0])
                for a in n.names:
                    if a.name != "*":
                        imports.add(a.name.split(".")[0])
        defs = []
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(n, ast.ClassDef) else "def"
                defs.append({"name": n.name, "kind": kind,
                             "line": n.lineno, "doc": _first_doc_line(n)})
        doc = _first_doc_line(tree)
        facts = {"doc": doc, "imports": sorted(i for i in imports if i != stem),
                 "defs": defs, "text": src, "sha1": bytes_digest(raw, "sha1")}
        if rel is not None:
            _gc.facts_put(cache_tag, rel, sig, facts)
        mods[stem] = {
            "path": p,
            "doc": doc,
            "imports": facts["imports"],
            "defs": defs,
            "text": src,
        }
    if cache_root is not None:
        _gc.facts_flush()
    mods["_parse_errors"] = errors
    return mods


def _compile(pattern: str):
    try:
        return re.compile(pattern, re.I), None
    except re.error as e:
        return re.compile(re.escape(pattern), re.I), f"正则不合法（{e}），已按字面量搜"


def search(mods: dict, pattern: str, in_doc: bool = False,
           include_tests: bool = False, limit: int = 40) -> list:
    """按名字（`in_doc=True` 时并搜 docstring）找模块/函数/类。"""
    if include_tests and not any(k.startswith("test_") for k in mods):
        paths = (p for p in _module_paths(HERE, include_tests=True) if p.stem.startswith("test_"))
        extras = _scan_module_paths(paths)
        extras.pop("_parse_errors")
        mods = {**mods, **extras}
    rx, _ = _compile(pattern)
    hits = []
    for stem, m in mods.items():
        if stem == "_parse_errors" or (not include_tests and stem.startswith("test_")):
            continue
        if rx.search(stem) or (in_doc and rx.search(m["doc"])):
            hits.append({"file": stem + ".py", "line": 1, "kind": "module",
                         "name": stem, "doc": m["doc"]})
        for d in m["defs"]:
            if rx.search(d["name"]) or (in_doc and rx.search(d["doc"])):
                hits.append({"file": stem + ".py", "line": d["line"], "kind": d["kind"],
                             "name": d["name"], "doc": d["doc"]})
    hits.sort(key=lambda x: (x["file"], x["line"]))
    return hits[:limit] if limit and limit > 0 else hits


def _run_subcommands(run_py: Path) -> set:
    """从 run.py 文本取子命令名（不执行 argparse）。"""
    try:
        text = run_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return set(re.findall(r'add_parser\(\s*"([a-z0-9-]+)"', text))


def _tools_entry() -> dict:
    """`{脚本词干: entry}` —— 走 registry（词干口径唯一；`file` 带子目录或非 .py 后缀时
    老写法 `[:-3]` 会截出 "spring_node/penetrate." 这种永远匹配不上的键）。"""
    import registry
    out = {}
    for m in registry.tools().values():
        f = m.get("file") or ""
        if f:
            out[f.rsplit("/", 1)[-1].rsplit(".", 1)[0]] = m.get("entry")
    return out


def references(target: str, mods: dict, root: Path = ROOT) -> dict:
    """反查一个脚本词干：import 边 / 字符串提及 / 入口登记 / docs 引用。"""
    stem = Path(target).stem
    mods_wo = {k: v for k, v in mods.items() if k != "_parse_errors"}
    if stem not in mods_wo:
        cands = sorted(k for k in mods_wo if stem in k)
        return {"target": target, "found": False, "candidates": cands}
    importers, mentions = [], []
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(stem)}(?![A-Za-z0-9_])")
    for other, m in mods_wo.items():
        if other == stem:
            continue
        if stem in m["imports"]:
            importers.append(other)
        # The text sample is bounded, but the AST import graph must be complete.
        if len(mentions) >= _MAX_MENTIONS:
            continue
        for no, line in enumerate(_module_text(m).splitlines(), 1):
            if pat.search(line):
                mentions.append((other, no))
                if len(mentions) >= _MAX_MENTIONS:
                    break
    tools = _tools_entry()
    entry = tools.get(stem)
    if entry is None and stem in _run_subcommands(tool_repo_root(root) / "run.py"):
        entry = stem
    # `entry="raw"` 是**通用通道**（`run.py raw <脚本>`），不是为这一件开的子命令。
    # 混在一起会让「台账件不冒充子命令」这条契约失效（12-11 test_code_index 实测红）：
    # 读者想知道的是「有没有专属入口」，raw 一律答没有，另用 via_raw 标出可跑。
    via_raw = entry == "raw"
    if via_raw:
        entry = None
    imported_by_run = stem in ((mods_wo.get("run") or {}).get("imports") or [])
    docs_all = []
    for d in sorted((root / "docs").glob("*.md")):
        try:
            if pat.search(d.read_text(encoding="utf-8", errors="replace")):
                docs_all.append(d.name)
        except OSError:
            continue
    return {
        "target": target, "found": True, "file": source_rel(mods_wo[stem]["path"], root),
        "doc": mods_wo[stem]["doc"],
        "entry": entry, "via_raw": via_raw,
        "in_tools": stem in tools,
        "imported_by_run": imported_by_run,
        "importers": sorted(importers),
        "mentions": mentions,
        "docs": docs_all[:_MAX_DOCS],
        "docs_total": len(docs_all),
    }


def _emit_symbols(args, mods) -> int:
    rx, warn = _compile(args.pattern)
    if warn:
        print(f"· {warn}")
    hits = search(mods, args.pattern, in_doc=args.doc,
                  include_tests=args.tests, limit=args.limit)
    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=1))
    elif not hits:
        print(f"没有命中「{args.pattern}」（名字；加 --doc 也搜 docstring，--tests 含 test_*）")
    else:
        print(f"命中 {len(hits)} 个符号（名字{'+docstring' if args.doc else ''}；"
              f"文件:行  类型  名字  首行 docstring）：")
        for h in hits:
            print(f"  {h['file']}:{h['line']}  {h['kind']:<7} {h['name']:<28} {h['doc']}")
    return 0 if hits else 2


def _emit_refs(args, mods) -> int:
    info = references(args.target, mods, Path(args.root))
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 0 if info.get("found") else 2
    if not info.get("found"):
        print(f"× 没有脚本叫「{args.target}」。相近：{', '.join(info['candidates'][:10]) or '无'}")
        return 2
    print(f"== {info['target']} == {info['file']}")
    if info["doc"]:
        print(f"   docstring: {info['doc']}")
    if info["in_tools"]:
        print(f"   入口: TOOLS 台账（entry={info['entry']}）")
    elif info["entry"]:
        print(f"   入口: run.py 子命令 {info['entry']}")
    elif info["imported_by_run"]:
        print("   入口: run.py 模块 import 驱动（子命令见 run.py --help；模块改名会当场 ImportError）")
    else:
        print("   入口: 无 run.py 登记（独立 CLI / 被引用 / 一次性件；用户要自己敲 python x.py）")
    if info["importers"]:
        print(f"   import 边（AST）{len(info['importers'])}: " + ", ".join(info["importers"]))
    else:
        print("   import 边（AST）: 无——按路径/字符串驱动，IDE 跳不到这里")
    if info["mentions"]:
        print(f"   字符串/注释提及 {len(info['mentions'])} 处（文件:行，封顶 {_MAX_MENTIONS}）:")
        for f, no in info["mentions"][:15]:
            print(f"     {f}.py:{no}")
        if len(info["mentions"]) > 15:
            print(f"     …… 其余 {len(info['mentions']) - 15} 处略")
    print(f"   docs 引用 {info['docs_total']} 篇"
          + ("：" + " ".join(info["docs"]) if info["docs"] else ""))
    return 0


def main(argv=None) -> int:
    ensure_utf8_stdio()  # 直跑 `python code_index.py` 时 ✓/→ 撞 GBK 控制台（docs/143）
    ap = argparse.ArgumentParser(description="代码级反查：symbols / refs（只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("symbols", help="顶层函数/类/模块名反查（AST）")
    s.add_argument("pattern")
    s.add_argument("--doc", action="store_true", help="docstring 也参与匹配")
    s.add_argument("--tests", action="store_true", help="含 test_* 脚本")
    s.add_argument("--limit", type=int, default=40, help="封顶条数，0=全部")
    s.add_argument("--json", action="store_true")
    r = sub.add_parser("refs", help="谁 import / 提到 / 登记了这个脚本，哪些 docs 引它")
    r.add_argument("target")
    r.add_argument("--root", default=str(ROOT), help="仓库根（扫 docs/ 用）")
    r.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    mods = scan_modules(HERE, include_tests=args.cmd == "symbols" and args.tests)
    for e in mods.get("_parse_errors") or []:
        print(f"· 解析失败跳过：{e}", file=sys.stderr)
    if args.cmd == "symbols":
        return _emit_symbols(args, mods)
    return _emit_refs(args, mods)


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))