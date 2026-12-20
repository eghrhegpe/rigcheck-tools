# -*- coding: utf-8 -*-
"""architecture_census.py — 仓库各组「规则层」测绘 / 体检 / 可执行治理。

与 path_architecture.py 互补：那边量**路径解析与依赖边**，这里量**分组所有权 + 规则层**：
每个组有哪些脚本、有没有测试/门禁/基线/标准、这些规则接在哪个运行入口、是否只是
散落脚本（unwired）。三个阶段对应三个子命令：

    map      测绘：各组文件清单、规则层现状、运行入口、组间定位重叠
    audit    体检：缺规则层、规则未接线、同名组分裂、大组无标准、声明空目录
    check    治理：按 architecture_census_baseline.json 做增量 ratchet，新债 rc=1

标准文档：同目录 ARCHITECTURE_CENSUS_STANDARD.md。
输出默认落在 reports_root()/architecture/；均为仓内相对口径，不写本机绝对路径。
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
import json
import re
from collections import defaultdict
from pathlib import Path

from proc_io import atomic_write_text, write_json, run_capture, git_argv  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from paths_hash import reports_root  # noqa: E402

HERE = TOOL_REPO_ROOT
DEFAULT_BASELINE = Path(__file__).resolve().parent / "architecture_census_baseline.json"
SCHEMA_MAP = "architecture-census-map/v1"
SCHEMA_AUDIT = "architecture-census-audit/v1"
SCHEMA_BASELINE = "architecture-census-baseline/v1"

RULE_WORD = re.compile(
    r"(^|_)(gate|check|lint|audit|census|contract|standard|policy|validate|verify|guard)(_|$)",
    re.I,
)
STANDARD_DOC = re.compile(r"(STANDARD|README|CONTRACT|ARCHITECTURE).*\.md$", re.I)
WIRING_FILES = (
    "hooks/pre-commit",
    "hooks/pre-push",
    "toollint.py",
    "run.py",
    "infrastructure/ci/testrun.py",
    "infrastructure/ci/smoke_start.py",
)


def _manifest(root: Path) -> dict:
    p = Path(root) / "architecture.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _layers(root: Path) -> dict:
    layers = _manifest(root).get("layers", {})
    return layers if isinstance(layers, dict) else {}


def _declared_kind(root: Path, kind: str) -> dict:
    """architecture.json 中显式声明的共享库组 / 辅助组（值必须是带 purpose 的对象）。"""
    data = _manifest(root).get(kind, {})
    return data if isinstance(data, dict) else {}


def _group_of(rel: str, layers: dict, libraries: dict | None = None,
              auxiliary: dict | None = None) -> tuple[str, str, str]:
    """返回 (组名, 类型, 归属层)。组 = 分层子目录 / 分层自身 / 顶层族目录 / 库组 / 辅助组 / 根级。"""
    parts = rel.split("/")
    if len(parts) == 1:
        return "(root)", "root", ""
    top = parts[0]
    if top in layers:
        if len(parts) >= 3:
            return f"{top}/{parts[1]}", "layer-subgroup", top
        return top, "layer", top
    if libraries and top in libraries:
        return top, "library", ""
    if auxiliary and top in auxiliary:
        return top, "auxiliary", ""
    return top, "family", ""


SKIP_TOP = {"tests", "archive", "reports", "legacy", "fixtures", "testdata",
            ".git", ".work", "__pycache__", "node_modules", "vendor", "fixtures"}


def _canonical_scripts(root: Path) -> list[str]:
    root = Path(root).resolve()
    try:
        import registry
        paths = registry.script_paths(root)
    except Exception:  # noqa: BLE001
        paths = []
    out = []
    for p in paths:
        try:
            out.append(Path(p).resolve().relative_to(root).as_posix())
        except ValueError:
            continue
    return sorted(set(out))


def _all_py(root: Path) -> list[str]:
    """仓内产品 .py（git tracked 优先，回退 rglob）；排除测试/归档/读数等非架构组。"""
    root = Path(root).resolve()
    rels = []
    try:
        cp = run_capture(git_argv(str(root), "ls-files", "-z", "--", "*.py"), text=False)
        if cp.returncode == 0:
            rels = [x.decode("utf-8", "replace") for x in cp.stdout.split(b"\0") if x]
    except Exception:  # noqa: BLE001
        rels = []
    if not rels:
        rels = [p.relative_to(root).as_posix() for p in root.rglob("*.py")]
    out = []
    for rel in rels:
        parts = rel.split("/")
        if parts[-1] == "__init__.py":
            continue
        if parts[0] in SKIP_TOP or any(x in {".git", ".work", "__pycache__"} for x in parts[:-1]):
            continue
        out.append(rel)
    return sorted(set(out))


def _rule_scripts(files: list[str]) -> list[str]:
    return [f for f in files if RULE_WORD.search(Path(f).stem)]


def _entry_kind(src: str) -> str:
    has_main = "__main__" in src
    has_arg = "argparse" in src
    if has_arg and has_main:
        return "cli"
    if has_main:
        return "script"
    if has_arg:
        return "module-cli"
    return "module"


def _wiring_corpus(root: Path) -> dict[str, str]:
    out = {}
    for rel in WIRING_FILES:
        p = Path(root) / rel
        if p.is_file():
            try:
                out[rel] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    return out


def _registered_tool_files(root: Path, canonical: set[str] | None = None) -> dict[str, str]:
    """从 TOOLS 台账读取「文件 → 台账文件」：被 run.py raw 分发的脚本算已接线。

    静态解析 `rigcheck_tools.py` 与 `ledger_appended.py` 的 dict 字面量，不 import 业务模块；
    `TOOLS["cmd"] = {"file": "x.py", ...}` 是唯一台账形态，AST 足够稳定。
    """
    out: dict[str, str] = {}
    for rel in ("rigcheck_tools.py", "infrastructure/registry/ledger_appended.py"):
        p = Path(root) / rel
        if not p.is_file():
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for k, v in zip(node.keys, node.values):
                if not (isinstance(k, ast.Constant) and k.value == "file"):
                    continue
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    target = v.value
                    if "/" not in target and canonical:
                        stem = target[:-3] if target.endswith(".py") else target
                        hits = [c for c in canonical if Path(c).stem == stem]
                        if len(hits) == 1:
                            target = hits[0]
                    out.setdefault(target, rel)
    return out


def _imported_module_importers(root: Path, files: list[str]) -> dict[str, set[str]]:
    """canonical 脚本之间的真实 import 边（只认 AST import，不认注释/字符串提及）。"""
    importers: dict[str, set[str]] = defaultdict(set)
    for rel in files:
        p = Path(root) / rel
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    importers[alias.name].add(rel)
            elif isinstance(node, ast.ImportFrom) and node.module:
                importers[node.module].add(rel)
                for alias in node.names:
                    if alias.name != "*":
                        importers[f"{node.module}.{alias.name}"].add(rel)
    return importers


def _walk_suffixes(root: Path, suffixes: tuple) -> list[str]:
    """仓内指定后缀文件（git ls-files 优先；回退 os.walk 并剪掉测试/归档等目录）。"""
    root = Path(root).resolve()
    rels = []
    try:
        cp = run_capture(git_argv(str(root), "ls-files", "-z"), text=False)
        if cp.returncode == 0 and cp.stdout:
            rels = [x.decode("utf-8", "replace") for x in cp.stdout.split(b"\0") if x]
    except Exception:  # noqa: BLE001
        rels = []
    if not rels:
        for dirpath, dirnames, filenames in _os.walk(root):
            if Path(dirpath) == root:
                dirnames[:] = [d for d in dirnames
                               if d not in SKIP_TOP and not d.startswith(".")]
            else:
                dirnames[:] = [d for d in dirnames
                               if d not in {".git", ".work", "__pycache__", "node_modules", "vendor"}]
            for fn in filenames:
                rels.append((Path(dirpath) / fn).relative_to(root).as_posix())
    out = []
    for rel in rels:
        if rel.split("/")[0] in SKIP_TOP:
            continue
        if rel.endswith(suffixes):
            out.append(rel)
    return sorted(set(out))


def _baseline_files(root: Path) -> list[str]:
    return [r for r in _walk_suffixes(root, (".py", ".json"))
            if "baseline" in Path(r).stem.lower()]


def _standard_docs(root: Path) -> list[str]:
    return [r for r in _walk_suffixes(root, (".md",))
            if STANDARD_DOC.search(Path(r).name)]


def _global_rules() -> list[dict]:
    try:
        from infrastructure.lint import rule_contract
        return [{"name": k, "tier": v[1], "dep": v[3]}
                for k, v in rule_contract.RULES.items()]
    except Exception:  # noqa: BLE001
        return []


def _group_test_name_tokens(group: str) -> set[str]:
    if group == "(root)":
        return set()
    tokens = {group.lower(), group.replace("/", "_").lower(), group.split("/")[-1].lower()}
    return {token for token in tokens if len(token) >= 2}


def _filename_test_tokens(stem: str, wanted: set[str]):
    """Index exact tokens between start/end or underscore boundaries."""
    stem = stem.lower()
    separators = [i for i, ch in enumerate(stem) if ch == "_"]
    ends = [*separators, len(stem)]
    if stem.endswith("\n"):
        ends.append(len(stem) - 1)  # Preserve the old regex's `$` boundary.
    for start in (0, *(i + 1 for i in separators)):
        for end in ends:
            if end - start >= 2:
                token = stem[start:end]
                if token in wanted:
                    yield token


def build_map(root: Path) -> dict:
    root = Path(root).resolve()
    layers = _layers(root)
    libraries = _declared_kind(root, "libraries")
    auxiliary = _declared_kind(root, "auxiliary")
    canonical = set(_canonical_scripts(root))
    registered_tools = _registered_tool_files(root, canonical)
    imported_by = _imported_module_importers(root, sorted(canonical))
    scripts = _all_py(root)
    grouped = defaultdict(list)
    meta = {}
    for rel in scripts:
        g, kind, layer = _group_of(rel, layers, libraries, auxiliary)
        grouped[g].append(rel)
        meta[g] = (kind, layer)

    test_files = sorted(p.relative_to(root).as_posix()
                        for p in (root / "tests").glob("test_*.py"))
    baselines = _baseline_files(root)
    standards = _standard_docs(root)
    rules = _global_rules()
    wiring = _wiring_corpus(root)
    wiring_idents = {wrel: set(re.findall(r"[A-Za-z_]\w*", wtext))
                     for wrel, wtext in wiring.items()}
    src_cache = {}
    import_re = re.compile(r"(?m)^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))")
    path_re = re.compile(r"[A-Za-z0-9_][\w./-]*/")
    group_name_tokens = {name: _group_test_name_tokens(name) for name in grouped}
    wanted_tokens = set().union(*group_name_tokens.values())
    name_token_tests = defaultdict(set)
    import_token_tests = defaultdict(set)
    path_prefix_tests = defaultdict(set)
    quoted_to_tests = defaultdict(set)
    ident_to_tests = defaultdict(set)
    for t in test_files:
        try:
            body = (root / t).read_text(encoding="utf-8", errors="replace")
        except OSError:
            body = ""
        quoted = set(re.findall(r"['\"]([A-Za-z0-9_.-]+\.py)['\"]", body))
        toks = set()
        for m in import_re.finditer(body):
            mod = m.group(1) or m.group(2) or ""
            for tok in re.findall(r"[\w.]+", mod):
                parts = tok.split(".")
                for i in range(1, len(parts) + 1):
                    toks.add(".".join(parts[:i]))
        for tok in toks:
            import_token_tests[tok].add(t)
        for tok in quoted:
            quoted_to_tests[tok].add(t)
        for ident in set(re.findall(r"[A-Za-z_]\w*", body)):
            ident_to_tests[ident].add(t)
        for pp in path_re.findall(body):
            pp = pp.rstrip("/")
            parts = pp.split("/")
            for i in range(1, len(parts) + 1):
                path_prefix_tests["/".join(parts[:i]) + "/"].add(t)
        for token in _filename_test_tokens(Path(t).stem, wanted_tokens):
            name_token_tests[token].add(t)

    def src(rel: str) -> str:
        if rel not in src_cache:
            try:
                src_cache[rel] = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                src_cache[rel] = ""
        return src_cache[rel]

    groups = {}
    for name in sorted(grouped):
        files = sorted(grouped[name])
        kind, layer = meta[name]
        token = name.split("/")[-1]
        matched_tests = set()
        group_dots = set()
        group_stems = {Path(f).stem for f in files}
        group_basenames = {Path(f).name for f in files}
        if name != "(root)":
            group_dots.add(name.replace("/", "."))
            if "/" not in name and kind in ("family", "library", "auxiliary"):
                group_dots.add(name)
            for key in group_name_tokens[name]:
                matched_tests |= name_token_tests.get(key, set())
        # 源码导入/路径/引号文件名：只认真正指向该组包或模块的测试
        for gd in group_dots:
            matched_tests |= import_token_tests.get(gd, set())
        for gs in group_stems:
            matched_tests |= import_token_tests.get(gs, set())
        if "/" in name:
            matched_tests |= path_prefix_tests.get(name + "/", set())
        for bn in group_basenames:
            matched_tests |= quoted_to_tests.get(bn, set())
        tests = sorted(matched_tests)

        gates = []
        for f in _rule_scripts(files):
            body = src(f)
            wired = []
            stem = Path(f).stem
            for wrel, wtext in wiring.items():
                if stem in wiring_idents.get(wrel, ()) or f in wtext:
                    wired.append(wrel)
            hit_tests = sorted(ident_to_tests.get(stem, ()))
            if hit_tests:
                wired.append(hit_tests[0])
            if f in registered_tools:
                wired.append(registered_tools[f])
            mod_path = f[:-3].replace("/", ".")
            runtime_users = sorted(u for u in imported_by.get(mod_path, ()) if u != f)
            if runtime_users:
                wired.append(runtime_users[0])
            gates.append({
                "path": f,
                "entry": _entry_kind(body),
                "wired_to": sorted(set(wired)),
            })

        tok_re = re.compile(rf"(^|_){re.escape(token.lower())}(_|$)")
        if name == "(root)":
            gbaselines = []
        else:
            prefix = name + "/" if kind in ("layer", "layer-subgroup", "family", "library", "auxiliary") else ""
            gbaselines = [b for b in baselines
                          if (prefix and b.startswith(prefix))
                          or ("baseline" in Path(b).stem.lower()
                              and tok_re.search(Path(b).stem.lower()))]
            gbaselines = sorted(set(gbaselines))
        if name == "(root)":
            gstandards = [d for d in standards
                          if "/" not in d and Path(d).stem.lower() in ("root_standard", "root_architecture")]
        else:
            gstandards = [d for d in standards
                          if d.startswith(name + "/")
                          or re.search(rf"(^|_){re.escape(token.lower())}(_|$|\.)",
                                       Path(d).stem.lower())]
        grules = []
        for r in rules:
            dep = r["dep"]
            if name == "(root)":
                if "根级" in dep:
                    grules.append(r)
                continue
            if name + "/" in dep or dep.startswith(name):
                grules.append(r)
            elif "/" not in name and tok_re.search(dep.lower().replace("/", "_")):
                grules.append(r)

        has_rule = bool(tests or gates or gbaselines or grules)
        commands = []
        if tests:
            commands.append("python3 -m unittest discover -s tests -p 'test_*.py'")
        for g in gates:
            if g["entry"] in ("cli", "script", "module-cli"):
                commands.append(f"python3 {g['path']} --help" if "arg" in g["entry"] else f"python3 {g['path']}")
        for r in grules:
            commands.append(f"python3 toollint.py --tier {r['tier']}  # {r['name']}")
        wired_flags = []
        if tests:
            wired_flags.append("tests/unittest")
        if any(g["wired_to"] for g in gates):
            wired_flags.append("gate-wired")
        if grules:
            wired_flags.append("toollint-contract")
        groups[name] = {
            "group": name,
            "kind": kind,
            "layer": layer,
            "files_count": len(files),
            "canonical_count": sum(1 for f in files if f in canonical),
            "noncanonical_files": [f for f in files if f not in canonical],
            "files": files,
            "rule_layer": {
                "exists": has_rule,
                "tests": tests,
                "gates": gates,
                "baselines": gbaselines,
                "standards": gstandards,
                "global_rules": grules,
            },
            "runtime": {
                "commands": commands,
                "wired": wired_flags,
            },
        }

    # 声明但为空的层子目录
    empty_declared = []
    for lname, spec in sorted(layers.items()):
        subs = spec.get("subdirs", []) if isinstance(spec, dict) else []
        for sub in subs if isinstance(subs, list) else []:
            gname = f"{lname}/{sub}"
            if gname not in groups:
                empty_declared.append(gname)

    summary = {
        "groups": len(groups),
        "groups_with_rules": sum(1 for g in groups.values() if g["rule_layer"]["exists"]),
        "groups_without_rules": sum(1 for g in groups.values() if not g["rule_layer"]["exists"]),
        "scripts": len(scripts),
        "canonical_scripts": len(canonical),
        "noncanonical_scripts": sum(1 for f in scripts if f not in canonical),
        "tests_indexed": len(test_files),
        "baselines_indexed": len(baselines),
        "standards_indexed": len(standards),
    }
    return {
        "schema": SCHEMA_MAP,
        "summary": summary,
        "groups": groups,
        "empty_declared_subdirs": sorted(empty_declared),
    }


def audit_map(mp: dict) -> dict:
    groups = mp.get("groups", {})
    missing = []
    unwired = []
    no_standard = []
    duplicate_groups = []
    layer_root_files = []
    for name, g in sorted(groups.items()):
        rl = g["rule_layer"]
        if g["files_count"] and not rl["exists"]:
            missing.append(name)
        for gate in rl["gates"]:
            if not gate["wired_to"]:
                unwired.append(gate["path"])
        if g["files_count"] >= 10 and not rl["standards"]:
            no_standard.append(name)
        if g["kind"] == "layer" and g["files_count"]:
            layer_root_files.append(name)
    # 同名组分裂：tools/uv 与 uv、tools/rig 与 rig 等
    by_token = defaultdict(list)
    for name, g in groups.items():
        if name == "(root)":
            continue
        tok = name.split("/")[-1]
        if g["kind"] in ("family", "layer-subgroup"):
            by_token[tok].append(name)
    for tok, names in sorted(by_token.items()):
        if len(names) > 1:
            duplicate_groups.append({"token": tok, "groups": sorted(names)})

    findings = {
        "missing_rule_layer": sorted(missing),
        "unwired_rule_scripts": sorted(unwired),
        "duplicate_group_names": duplicate_groups,
        "large_groups_without_standard": sorted(no_standard),
        "layer_root_files": sorted(layer_root_files),
        "noncanonical_groups": sorted(
            name for name, g in groups.items()
            if g["files_count"] and g["canonical_count"] == 0 and name != "(root)"
            and g.get("kind") not in ("library", "auxiliary")
        ),
        "empty_declared_subdirs": mp.get("empty_declared_subdirs", []),
    }
    summary = {
        "missing_rule_layer": len(missing),
        "unwired_rule_scripts": len(unwired),
        "duplicate_group_names": len(duplicate_groups),
        "large_groups_without_standard": len(no_standard),
        "layer_root_files": len(layer_root_files),
        "noncanonical_groups": sum(1 for n, g in groups.items()
                                    if g["files_count"] and g["canonical_count"] == 0 and n != "(root)"
                                    and g.get("kind") not in ("library", "auxiliary")),
        "empty_declared_subdirs": len(mp.get("empty_declared_subdirs", [])),
    }
    return {"schema": SCHEMA_AUDIT, "summary": summary, "findings": findings}


def render_map_md(mp: dict) -> str:
    lines = ["# 架构测绘（architecture_census map）", "",
             f"- 组数：{mp['summary']['groups']}（有规则层 {mp['summary']['groups_with_rules']} / "
             f"无规则层 {mp['summary']['groups_without_rules']}）",
             f"- 规范脚本：{mp['summary']['scripts']}；测试索引：{mp['summary']['tests_indexed']}",
             "", "| 组 | 类型 | 文件 | 规则层 | 测试 | 门禁脚本 | 基线 | 全局规则 | 标准 | 运行接线 |",
             "|---|---|---:|---|---:|---:|---:|---:|---:|---|"]
    for name, g in sorted(mp["groups"].items()):
        rl = g["rule_layer"]
        lines.append(
            f"| `{name}` | {g['kind']} | {g['files_count']} | "
            f"{'YES' if rl['exists'] else 'NO'} | {len(rl['tests'])} | "
            f"{len(rl['gates'])} | {len(rl['baselines'])} | "
            f"{len(rl['global_rules'])} | {len(rl['standards'])} | "
            f"{', '.join(g['runtime']['wired']) or '-'} |"
        )
    return "\n".join(lines) + "\n"


def render_audit_md(aud: dict) -> str:
    f = aud["findings"]
    lines = ["# 架构体检（architecture_census audit）", "", "## 汇总", ""]
    for k, v in aud["summary"].items():
        lines.append(f"- {k}: {v}")
    lines += ["", "## 缺规则层的组", "",
              ", ".join(f"`{x}`" for x in f["missing_rule_layer"]) or "（无）", "",
              "## 未接线的规则脚本", "",
              ", ".join(f"`{x}`" for x in f["unwired_rule_scripts"]) or "（无）", "",
              "## 同名组分裂（独立性/定位问题）", ""]
    for d in f["duplicate_group_names"]:
        lines.append(f"- `{d['token']}`: " + " ↔ ".join(f"`{x}`" for x in d["groups"]))
    if not f["duplicate_group_names"]:
        lines.append("（无）")
    lines += ["", "## 大组无标准文档", "",
              ", ".join(f"`{x}`" for x in f["large_groups_without_standard"]) or "（无）", "",
              "## 非规范脚本口径的组（独立性/纳管问题）", "",
              ", ".join(f"`{x}`" for x in f.get("noncanonical_groups", [])) or "（无）", "",
              "## 声明但为空的分层子目录", "",
              ", ".join(f"`{x}`" for x in f["empty_declared_subdirs"]) or "（无）"]
    return "\n".join(lines) + "\n"


def write_baseline(path: Path, aud: dict) -> dict:
    f = aud["findings"]
    data = {
        "schema": SCHEMA_BASELINE,
        "missing_rule_layer": f["missing_rule_layer"],
        "unwired_rule_scripts": f["unwired_rule_scripts"],
        "duplicate_group_names": f["duplicate_group_names"],
        "large_groups_without_standard": f["large_groups_without_standard"],
        "noncanonical_groups": f.get("noncanonical_groups", []),
        "layer_root_files": f.get("layer_root_files", []),
        "empty_declared_subdirs": f.get("empty_declared_subdirs", []),
    }
    write_json(path, data, indent=1, newline=True, allow_nan=True)
    return data


def _load_baseline(path: Path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check_audit(aud: dict, baseline: dict) -> dict:
    f = aud["findings"]
    checks = {
        "missing_rule_layer": (set(f["missing_rule_layer"]), set(baseline.get("missing_rule_layer", []))),
        "unwired_rule_scripts": (set(f["unwired_rule_scripts"]), set(baseline.get("unwired_rule_scripts", []))),
        "large_groups_without_standard": (set(f["large_groups_without_standard"]),
                                          set(baseline.get("large_groups_without_standard", []))),
        "noncanonical_groups": (set(f.get("noncanonical_groups", [])),
                                set(baseline.get("noncanonical_groups", []))),
        "layer_root_files": (set(f.get("layer_root_files", [])),
                             set(baseline.get("layer_root_files", []))),
        "empty_declared_subdirs": (set(f.get("empty_declared_subdirs", [])),
                                   set(baseline.get("empty_declared_subdirs", []))),
    }
    violations, stale = [], []
    for key, (cur, base) in checks.items():
        for item in sorted(cur - base):
            violations.append({"kind": key, "item": item})
        for item in sorted(base - cur):
            stale.append({"kind": key, "item": item})
    # 已知同名组只豁免基线成员；同一 token 新增路径仍是新债。
    cur_dup = {d["token"]: set(d["groups"]) for d in f["duplicate_group_names"]}
    base_dup = {d["token"]: set(d["groups"]) for d in baseline.get("duplicate_group_names", [])}
    for token in sorted(cur_dup.keys() | base_dup.keys()):
        cur = cur_dup.get(token, set())
        base = base_dup.get(token, set())
        added = sorted(cur - base)
        if added:
            violations.append({"kind": "duplicate_group_names",
                               "item": token, "groups": added})
        if base - cur:
            stale.append({"kind": "duplicate_group_names", "item": token})
    return {
        "ok": not violations,
        "violations": violations,
        "stale": stale,
        "current": aud["summary"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="仓库分组架构测绘 / 体检 / 增量治理")
    ap.add_argument("cmd", choices=["map", "audit", "check", "baseline"])
    ap.add_argument("--root", default=str(HERE))
    ap.add_argument("--out")
    ap.add_argument("--md")
    ap.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    arch_dir = reports_root() / "architecture"

    if a.cmd == "map":
        mp = build_map(root)
        out = Path(a.out) if a.out else arch_dir / "group_architecture_map.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, mp, indent=1, newline=True)
        if a.md:
            md_path = Path(a.md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(md_path, render_map_md(mp))
        if not a.quiet:
            s = mp["summary"]
            print(f"arch map: groups={s['groups']} with_rules={s['groups_with_rules']} "
                  f"without_rules={s['groups_without_rules']} scripts={s['scripts']} -> {out}")
        return 0

    if a.cmd == "audit":
        mp = build_map(root)
        aud = audit_map(mp)
        out = Path(a.out) if a.out else arch_dir / "group_architecture_audit.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, aud, indent=1, newline=True)
        if a.md:
            md_path = Path(a.md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(md_path, render_audit_md(aud))
        if not a.quiet:
            print(f"arch audit: missing_rule_layer={aud['summary']['missing_rule_layer']} "
                  f"unwired={aud['summary']['unwired_rule_scripts']} "
                  f"dup_groups={aud['summary']['duplicate_group_names']} -> {out}")
        return 0

    if a.cmd == "check":
        mp = build_map(root)
        aud = audit_map(mp)
        res = check_audit(aud, _load_baseline(Path(a.baseline)))
        if not a.quiet:
            print(f"arch check: violations={len(res['violations'])} stale={len(res['stale'])}")
            for v in res["violations"][:20]:
                print(f"  NEW {v['kind']}: {v['item']}")
                for group in v.get("groups", ()):
                    print(f"    + {group}")
        return 0 if res["ok"] else 1

    if a.cmd == "baseline":
        if Path(a.out or DEFAULT_BASELINE).resolve() == DEFAULT_BASELINE.resolve() \
                and DEFAULT_BASELINE.exists() and not a.force:
            print("refuse: refreshing the default baseline requires --force")
            return 2
        mp = build_map(root)
        aud = audit_map(mp)
        data = write_baseline(Path(a.out or DEFAULT_BASELINE), aud)
        print(f"arch baseline: {len(data)} sections -> {a.out or DEFAULT_BASELINE}")
        return 0
    return 2


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(main())
