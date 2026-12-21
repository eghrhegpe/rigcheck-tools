# -*- coding: utf-8 -*-
"""repo_facts.py — 一次验证任务共享的不可变仓库事实快照（RepoFactsSnapshot）。

目标不是再造一个永久缓存，而是让父进程在每轮验证开始时**只采集一次**：
仓库身份、文件清单与内容签名、AST 派生事实、测试清单、正反向依赖图、
历史资源画像与解析错误，写成一个只读 JSON；Worker 通过
`RIGCHECK_REPO_FACTS=<path>` 只读消费，不再各自扫描整棵仓库。

失效原则：快照与文件清单带内容 sha1（Python 文件必算）与 (size, mtime_ns, ctime_ns) 签名；
校验时核对元数据签名（改内容后即便恢复 mtime，ctime 也会变化），签名变了才重读重算。
无法确认有效时必须重建，不能拿旧快照冒充当前仓库。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)

from paths_hash import TOOL_REPO_ROOT, bytes_digest, text_digest  # noqa: E402
from proc_io import git_text, git_text_raw, read_json, write_json  # noqa: E402
from core.repo_facts import (  # noqa: E402
    SCHEMA, SNAPSHOT_ENV, SNAPSHOT_ID_ENV, load_snapshot, repo_facts_for_current_worker,
    snapshot_from_env, snapshot_id as _snapshot_id,
)

import ast
import os
import time
import warnings
from pathlib import Path

AST_CACHE_TAG = "repo_facts_ast_v4"
_TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".jsonl", ".yml", ".yaml", ".toml",
                  ".js", ".css", ".html", ".sh"}
_SKIP_DIRS = {".git", ".gate_cache", "__pycache__", ".pytest_cache", ".mypy_cache"}
_MAX_TEXT_BYTES = 2 * 1024 * 1024


def _module_name(rel: str) -> str:
    if rel.endswith("/__init__.py"):
        return rel[:-12].replace("/", ".")
    return rel[:-3].replace("/", ".") if rel.endswith(".py") else rel.replace("/", ".")


def _first_doc_line(node) -> str:
    d = ast.get_docstring(node) or ""
    for line in d.strip().splitlines():
        if line.strip():
            return " ".join(line.split())[:90]
    return ""


def _parse_python(src: str, rel: str) -> dict:
    """解析一个 Python 文件为紧凑 AST 事实；语法错误向上抛。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(src)
    module = _module_name(rel)
    if rel.endswith("/__init__.py"):
        pkg = module
    elif "." in module:
        pkg = module.rsplit(".", 1)[0]
    else:
        pkg = ""
    # imports：与 code_index 旧扫描完全同口径（顶层模块名 + from 别名；相对导入不计），
    # 供消费者迁移时逐项对照；module_imports：解析后的完整模块名，供依赖图使用。
    imports_top = set()
    module_imports = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imports_top.add(a.name.split(".")[0])
                module_imports.add(a.name)
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                if n.level > 1:
                    base_parts = pkg.split(".") if pkg else []
                    keep = len(base_parts) - (n.level - 1)
                    base = ".".join(base_parts[:keep]) if keep > 0 else ""
                else:
                    base = pkg
                target = (f"{base}.{n.module}" if base and n.module else (n.module or base)).strip(".")
                if target:
                    module_imports.add(target)
                for a in n.names:
                    if a.name != "*":
                        module_imports.add(f"{target}.{a.name}".strip("."))
            elif n.module:
                imports_top.add(n.module.split(".")[0])
                module_imports.add(n.module)
                for a in n.names:
                    if a.name != "*":
                        imports_top.add(a.name.split(".")[0])
    imports_top.discard("")
    module_imports.discard("")
    stem = Path(rel).stem
    defs = []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(n, ast.ClassDef) else "def"
            defs.append({"name": n.name, "kind": kind, "line": n.lineno,
                         "doc": _first_doc_line(n)})
    doc = _first_doc_line(tree)
    # 测试清单只对 tests/test_*.py 生成；信息从同一棵 AST 提取，不二次解析。
    test_info = None
    base = rel.rsplit("/", 1)[-1]
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    if parent in ("", "tests") and base.startswith("test_") and base.endswith(".py"):
        classes = []
        functions = []
        for n in tree.body:
            if isinstance(n, ast.ClassDef):
                methods = [m.name for m in n.body
                           if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and m.name.startswith("test")]
                if methods:
                    classes.append({"name": n.name, "methods": methods})
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
                functions.append(n.name)
        has_main = any(
            isinstance(n, ast.If) and "_main_" in ast.dump(n.test) and "__name__" in ast.dump(n.test)
            for n in tree.body)
        roots = ({i.split(".", 1)[0] for i in imports_top}
                 | {i.split(".", 1)[0] for i in module_imports})
        requires_blender = bool(roots & {"bpy", "bmesh", "mathutils"})
        test_info = {
            "path": rel,
            "classes": classes,
            "functions": functions,
            "has_main": has_main,
            "requires_blender": requires_blender,
            "entry": "unittest" if classes else ("script" if has_main else "functions"),
        }
    return {
        "doc": doc,
        "imports": sorted(i for i in imports_top if i != stem),
        "module_imports": sorted(module_imports),
        "defs": defs,
        "test": test_info,
    }


def _git_identity(root: Path) -> dict:
    git_dir = root / ".git"
    if not git_dir.exists():
        return {"head": "", "branch": "", "dirty": False, "status_digest": "",
                "status": {}}
    head = git_text(root, "rev-parse", "HEAD", default="", strip=True) or ""
    branch = git_text(root, "symbolic-ref", "--short", "HEAD", default="", strip=True) or ""
    raw = git_text_raw(root, "status", "--porcelain", "-z")
    status = {}
    parts = [x for x in raw.split("\0") if x]
    i = 0
    while i < len(parts):
        ent = parts[i]
        code = ent[:2]
        path = ent[3:]
        if code and code[0] in ("R", "C"):
            i += 1
        i += 1
        if path:
            status[path.replace("\\", "/")] = code if code.strip() else "?"
    return {
        "head": head,
        "branch": branch,
        "dirty": bool(status),
        "status_digest": text_digest(raw, "sha1", short=16),
        "status": status,
    }


def _list_files(root: Path) -> list[str]:
    if (root / ".git").exists():
        raw = git_text_raw(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        if raw is not None:
            files = sorted({p for p in raw.split("\0") if p})
            if files:
                return [p.replace("\\", "/") for p in files]
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            try:
                out.append(p.relative_to(root).as_posix())
            except ValueError:
                continue
    return sorted(out)


def _hash_bytes(data: bytes) -> str:
    return bytes_digest(data, "sha1")


def _file_entry(root: Path, rel: str, status: dict):
    """只做 stat，不读内容；Python 内容 sha1 在 AST 缓存命中/重算时补齐。"""
    p = root / rel
    try:
        st = p.stat()
        if not p.is_file():
            return None
    except OSError:
        return None
    suffix = Path(rel).suffix.lower()
    entry = {
        "path": rel,
        "kind": suffix[1:] if suffix else "file",
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "ctime_ns": st.st_ctime_ns,
    }
    code = status.get(rel)
    if code:
        entry["git_status"] = code
    return entry


def _resolve_import(mod: str, index: dict) -> str | None:
    parts = mod.split(".")
    while parts:
        cand = ".".join(parts)
        if cand in index:
            return index[cand]
        parts.pop()
    return None


class SnapshotUnstableError(RuntimeError):
    """构建期间仓库持续变化，拒绝产出混合多个仓库状态的快照。"""


class _SnapshotChanged(Exception):
    pass


def _quick_identity(root: Path) -> dict:
    ident = _git_identity(root)
    ident.pop("status", None)
    return ident


def _quick_file_sigs(root: Path) -> dict:
    out = {}
    for rel in _list_files(root):
        try:
            st = (root / rel).stat()
        except OSError:
            continue
        if (root / rel).is_file():
            out[rel] = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return out


def _build_snapshot_once(root: Path, *, use_cache: bool = True) -> dict:
    identity = _git_identity(root)
    status = identity.pop("status", {})
    rel_files = _list_files(root)
    inventory = []
    for rel in rel_files:
        ent = _file_entry(root, rel, status)
        if ent is not None:
            inventory.append(ent)
    initial_identity = {k: identity.get(k) for k in ("head", "branch", "dirty", "status_digest")}
    initial_sigs = {e["path"]: (e["size"], e["mtime_ns"], e["ctime_ns"]) for e in inventory}

    from infrastructure.ci import gate_cache as gc
    if use_cache:
        gc.facts_load(AST_CACHE_TAG)
    ast_facts = {}
    parse_errors = {}
    tests = {}
    module_index = {}
    py_entries = [e for e in inventory if e["path"].endswith(".py")]
    for e in py_entries:
        module_index[_module_name(e["path"])] = e["path"]

    for e in py_entries:
        rel = e["path"]
        meta_sig = (e["size"], e["mtime_ns"], e["ctime_ns"])
        hit = gc.facts_get(AST_CACHE_TAG, rel, meta_sig) if use_cache else None
        if hit is not None:
            if hit.get("error"):
                parse_errors[rel] = str(hit["error"])
                if hit.get("sha1"):
                    e["sha1"] = hit["sha1"]
                continue
            facts = hit
            if hit.get("sha1"):
                e["sha1"] = hit["sha1"]
        else:
            try:
                raw = (root / rel).read_bytes()
                sha = _hash_bytes(raw)
                e["sha1"] = sha
                facts = _parse_python(raw.decode("utf-8", "replace"), rel)
                facts["sha1"] = sha
            except (SyntaxError, ValueError) as exc:
                parse_errors[rel] = f"{type(exc).__name__}: {exc}"
                try:
                    sha = _hash_bytes((root / rel).read_bytes())
                    e["sha1"] = sha
                except OSError:
                    sha = ""
                if use_cache:
                    gc.facts_put(AST_CACHE_TAG, rel, meta_sig,
                                 {"error": parse_errors[rel], "sha1": sha})
                continue
            except OSError as exc:
                parse_errors[rel] = f"OSError: {exc}"
                continue
            if use_cache:
                gc.facts_put(AST_CACHE_TAG, rel, meta_sig, facts)
        if "test" in facts and facts.get("test"):
            tests[rel] = facts["test"]
        ast_facts[rel] = {k: facts.get(k) for k in ("doc", "imports", "module_imports", "defs")}

    if use_cache:
        gc.facts_flush()

    # 正反向依赖图：只记录仓内可解析的 Python 模块边。
    forward, reverse = {}, {}
    for rel, facts in ast_facts.items():
        deps = set()
        for mod in facts.get("module_imports") or []:
            target = _resolve_import(mod, module_index)
            if target and target != rel:
                deps.add(target)
        if deps:
            forward[rel] = sorted(deps)
            for dep in deps:
                reverse.setdefault(dep, set()).add(rel)
    reverse = {k: sorted(v) for k, v in sorted(reverse.items())}

    # 资源画像：复用 CI 耗时权重（同一份真源），加上 AST 能判定的 bpy 需求。
    seconds, default_seconds = {}, 0.14
    wpath = root / "baselines" / "ci_regression_weights.json"
    if wpath.is_file():
        try:
            wdoc = read_json(wpath)
            if isinstance(wdoc, dict):
                seconds = wdoc.get("seconds") or {}
                default_seconds = float(wdoc.get("default_seconds") or 0.14)
        except (OSError, ValueError, TypeError):
            seconds = {}
    resource_profile = {}
    for rel, tinfo in sorted(tests.items()):
        w = float(seconds.get(rel, default_seconds) or 0.0)
        resource_profile[rel] = {
            "duration_weight": w,
            "requires_blender": bool(tinfo.get("requires_blender")),
            "resource_class": "heavy" if (tinfo.get("requires_blender") or w >= 3.0) else "light",
        }

    # 构建前后一致性：采集期间别的进程改了文件/HEAD/状态 → 本次作废，外层重试。
    post_identity = _quick_identity(root)
    if post_identity != initial_identity:
        raise _SnapshotChanged(f"仓库身份在采集期间变化：{initial_identity} -> {post_identity}")
    post_sigs = _quick_file_sigs(root)
    if post_sigs != initial_sigs:
        changed = sorted(set(post_sigs) ^ set(initial_sigs) |
                         {k for k in set(post_sigs) & set(initial_sigs) if post_sigs[k] != initial_sigs[k]})
        raise _SnapshotChanged(f"文件在采集期间变化：{changed[:8]}")

    snapshot = {
        "schema": SCHEMA,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "root": str(root),
        "identity": identity,
        "inventory": {"files": inventory, "count": len(inventory)},
        "ast": ast_facts,
        "tests": tests,
        "graph": {"forward": {k: forward[k] for k in sorted(forward)}, "reverse": reverse},
        "parse_errors": parse_errors,
        "resource_profile": resource_profile,
        "stats": {
            "files": len(inventory),
            "python_files": len(py_entries),
            "ast_facts": len(ast_facts),
            "tests": len(tests),
            "parse_errors": len(parse_errors),
            "dependency_edges": sum(len(v) for v in forward.values()),
        },
    }
    snapshot["snapshot_id"] = _snapshot_id(snapshot)
    return snapshot


def build_snapshot(root: Path | str = TOOL_REPO_ROOT, *, use_cache: bool = True,
                   max_attempts: int = 2) -> dict:
    """采集仓库事实；构建前后不一致则作废重试一次，仍不一致抛 SnapshotUnstableError。"""
    root = Path(root).resolve()
    attempts = max(1, int(max_attempts))
    last = None
    for _ in range(attempts):
        try:
            return _build_snapshot_once(root, use_cache=use_cache)
        except _SnapshotChanged as exc:
            last = exc
    raise SnapshotUnstableError(str(last))


def save_snapshot(snapshot: dict, path: Path | str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, snapshot)
    return p


def verify_snapshot(snapshot: dict, root: Path | str) -> tuple[bool, list[str]]:
    """核对快照是否仍对应当前仓库；返回 (是否有效, 原因列表)。

    校验快照结构、snapshot_id、仓库根、HEAD/branch/状态摘要、文件清单与
    (size, mtime_ns, ctime_ns) 元数据签名；不逐个重算文件内容 sha1
    （sha1 仅记录与 AST 缓存失效辅助）。任何一项无法确认都按失效处理；
    调用方在失效时应重建快照，而不是继续消费旧事实。
    """
    root = Path(root).resolve()
    reasons: list[str] = []
    if not isinstance(snapshot, dict) or snapshot.get("schema") != SCHEMA:
        return False, ["schema 不匹配或快照为空"]
    if snapshot.get("root") and Path(snapshot["root"]).resolve() != root:
        reasons.append(f"仓库根不一致：{snapshot.get('root')} -> {root}")
    expected_id = _snapshot_id(snapshot)
    if snapshot.get("snapshot_id") != expected_id:
        reasons.append("snapshot_id 与快照内容不一致（快照被篡改或半截读取）")
    cur_identity = _git_identity(root)
    cur_identity.pop("status", None)
    old_identity = dict(snapshot.get("identity") or {})
    old_identity.pop("status", None)
    for key in ("head", "branch", "dirty", "status_digest"):
        if old_identity.get(key) != cur_identity.get(key):
            reasons.append(f"repository identity 变化：{key} {old_identity.get(key)!r} -> {cur_identity.get(key)!r}")
    old_files = {f["path"]: f for f in (snapshot.get("inventory") or {}).get("files") or []}
    cur_paths = set(_list_files(root))
    for rel, ent in old_files.items():
        p = root / rel
        if not p.is_file():
            reasons.append(f"文件缺失：{rel}")
            continue
        try:
            st = p.stat()
        except OSError as exc:
            reasons.append(f"文件不可读：{rel}（{exc}）")
            continue
        changed = (st.st_size != ent.get("size")
                   or st.st_mtime_ns != ent.get("mtime_ns")
                   or (ent.get("ctime_ns") is not None and st.st_ctime_ns != ent.get("ctime_ns")))
        if changed:
            reasons.append(f"文件元数据变化：{rel}")
    for rel in sorted(cur_paths - set(old_files)):
        reasons.append(f"新增文件：{rel}")
    return (not reasons), reasons


# 这些路径属于验证基础设施 / 入口 / 配置：静态 import 图无法完整描述它们的影响，
# 改动时保守回退全量测试，宁可多跑也不能漏测。
_FULL_FALLBACK_PREFIXES = ("infrastructure/", "conftest.py", "tests/__init__.py")
_FULL_FALLBACK_FILES = {"run.py", "rigcheck_util.py", "paths_hash.py", "paths.py"}


def _norm_rel(path: str, root: str = "") -> str:
    rel = str(path).replace("\\", "/")
    if root:
        prefix = str(root).replace("\\", "/").rstrip("/") + "/"
        if rel.startswith(prefix):
            rel = rel[len(prefix):]
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


def reverse_closure(snapshot: dict, changed_paths) -> set[str]:
    """沿快照反向依赖图求受影响的仓内文件闭包（含变更文件自身）。"""
    rev = (snapshot.get("graph") or {}).get("reverse") or {}
    root = snapshot.get("root") or ""
    seen = set()
    stack = [_norm_rel(p, root) for p in changed_paths]
    while stack:
        cur = stack.pop()
        if not cur or cur in seen:
            continue
        seen.add(cur)
        for dep in rev.get(cur) or []:
            if dep not in seen:
                stack.append(dep)
    return seen


def impacted_tests(snapshot: dict, changed_paths, *, full_fallback: bool = True) -> dict:
    """由变更文件推导受影响测试；动态/入口/未知变化保守回退全量。

    返回 {changed, affected_modules, affected_tests, all_tests, coverage_confidence, reasons}。
    静态闭包命中只说明「import 图上的影响」，不等于覆盖了 subprocess/路径驱动调用；
    遇到未知文件、语法错误、非 Python 文件或验证基础设施变化时 all_tests=True。
    """
    root = snapshot.get("root") or ""
    changed = sorted({_norm_rel(p, root) for p in changed_paths if str(p).strip()})
    reasons = []
    all_tests = False
    ast_paths = set((snapshot.get("ast") or {}).keys())
    parse_errors = snapshot.get("parse_errors") or {}
    test_paths = set((snapshot.get("tests") or {}).keys())
    for rel in changed:
        if rel in parse_errors:
            reasons.append(f"{rel}: 解析错误，依赖关系不完整")
            all_tests = True
        elif rel not in ast_paths and rel not in test_paths:
            reasons.append(f"{rel}: 不在快照 AST/测试清单中（非 Python 或已删除），依赖无法解析")
            all_tests = True
        elif rel.startswith(_FULL_FALLBACK_PREFIXES) or rel in _FULL_FALLBACK_FILES:
            reasons.append(f"{rel}: 验证基础设施/入口/配置变化，静态图不足以圈定影响")
            all_tests = True
    closure = reverse_closure(snapshot, changed)
    affected_tests = sorted(t for t in test_paths if t in closure)
    if not all_tests and changed and not affected_tests:
        reasons.append("静态反向依赖闭包未命中任何测试；可能经 subprocess/路径字符串调用，保守回退全量")
        all_tests = full_fallback
    if all_tests:
        return {
            "changed": changed,
            "affected_modules": sorted(m for m in closure if m in ast_paths),
            "affected_tests": sorted(test_paths),
            "all_tests": True,
            "coverage_confidence": "full-fallback",
            "reasons": reasons,
        }
    return {
        "changed": changed,
        "affected_modules": sorted(m for m in closure if m in ast_paths),
        "affected_tests": affected_tests,
        "all_tests": False,
        "coverage_confidence": "static-closure",
        "reasons": reasons,
    }


def build_and_write(root: Path | str = TOOL_REPO_ROOT, path: Path | str | None = None) -> tuple[dict, Path]:
    snap = build_snapshot(root)
    if path is None:
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="rigcheck_repo_facts_", suffix=".json")
        os.close(fd)
        path = tmp
    return snap, save_snapshot(snap, path)