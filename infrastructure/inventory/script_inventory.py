# -*- coding: utf-8 -*-
"""script_inventory.py — 脚本治理三源对账（盘上文件 / rigcheck_tools 台账 / docs/016 索引），只读。

为什么有它（2026-12-09）：治理分析实测四本账对不上——
盘上 647 个 .py（414 生产）、registry 137、docs/016 只写 395、工具仓 HEAD 646。
toollint 一次报 246 没进 016、250 未覆盖、53 个新根级脚本。差集每天都在滚，
但没有一个「一条命令看清三源差在哪」的口径，人只能读十几条规则的输出拼图。

本工具不改任何东西：只读三源、分类、出 JSON/Markdown，给收口和归档提供清单。
判词口径：
- test          = 文件名 test_ 前缀（不计入生产脚本）
- registered    = 在 `rigcheck_tools.TOOLS` 里
- has_entry     = 台账 entry 非空（run.py 有子命令）
- indexed       = docs/016 表格里被点名（`x.py`）
- referenced_by = 被其它根级 .py 以文件名/import 提到（保守：名字词边界命中）
- unlisted        = 未注册 + 未索引 + 无任何其它脚本引用（未收编，不等于死件；2026-12-09 实测 38 件全是近三天活跃件）
- dormant       = 已注册但无 entry、无引用（台账里躺着的内部件）

用法：
    python _rigcheck/script_inventory.py [--json OUT] [--md OUT] [--top 30]
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT

from proc_io import read_json, run_capture, write_json, git_argv  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  主仓根唯一来源
import rigcheck_tools  # noqa: E402

DOCS_016 = next((p for p in (REPO_ROOT / "docs" / "016-tool_index_2026-11-29.md",
                            HERE / "docs" / "016-tool_index_2026-11-29.md") if p.exists()),
                REPO_ROOT / "docs" / "016-tool_index_2026-11-29.md")


def parse_args():
    ap = argparse.ArgumentParser(prog="script_inventory.py")
    ap.add_argument("--tree-json", type=Path, help="独立输出全树静态导入图，含行数、工具与测试引用。动态调用未计入，不能据此删文件")
    ap.add_argument("--json", default=None, help="写 JSON 读数")
    ap.add_argument("--md", default=None, help="写 Markdown 摘要")
    ap.add_argument("--top", type=int, default=30, help="清单每类展示条数")
    ap.add_argument("--docs", default=str(DOCS_016), help="工具索引文档路径")
    ap.add_argument("--baseline", default=str(HERE / "unlisted_baseline.json"),
                    help="孤儿基线文件（只存词干，只拦新增）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--write-catalog", action="store_true", help="按暂存区路径生成工具仓目录")
    g.add_argument("--check-catalog", action="store_true", help="校验工具目录，不读主仓")
    g.add_argument("--check-committed-catalog", action="store_true", help="同时从 HEAD 读取工具目录与脚本")
    g.add_argument("--check-staged-catalog", action="store_true", help="同时从暂存区读取工具目录与脚本")
    g.add_argument("--write-baseline", action="store_true", help="把当前孤儿写成基线")
    g.add_argument("--check-baseline", action="store_true", help="对比基线：新增未收编 => rc=1（2 只表示没判成）")
    ap.add_argument("--quiet", action="store_true", help="只在有新增未收编时出声（给 pre-commit 用）")
    return ap.parse_args()


def index_names_any(md_text):
    """全文任意反引号 `x.py`（toollint 规则 18 的同口径：正文顺带提到也算被覆盖）。"""
    return {m[:-3] for m in re.findall(r"`([A-Za-z0-9_.\-]+\.py)`", md_text)}


def index_names(md_text):
    """从 docs/016 的表格行里抽 `x.py`（只认行首表格单元格，正文顺带提到不算收录）。"""
    out = set()
    for line in md_text.splitlines():
        m = re.match(r"^\|\s*`([A-Za-z0-9_.\-]+\.py)`", line)
        if m:
            out.add(m.group(1)[:-3])
    return out


def refs_of(files, texts):
    """每个文件被哪些其它根级脚本提到（名字词边界；自己不算）。

    一次性 alternation 正则扫全库：647 个 stem 逐一对 647 份全文做 re.search 是 40 万次，
    实测要几十秒；合并成一条正则只扫 647 次。
    """
    refs = {f: [] for f in files}
    stems = sorted((f[:-3] for f in files), key=len, reverse=True)
    pat = re.compile(r"\b(" + "|".join(re.escape(s) for s in stems) + r")\b")
    for owner, text in texts.items():
        for hit in set(pat.findall(text)):
            target = hit + ".py"
            if target in refs and target != owner:
                refs[target].append(owner)
    return refs


def classify(files, registry, indexed, refs):
    rows = {}
    for f in files:
        stem = f[:-3]
        test = f.startswith("test_")
        reg = registry.get(stem)
        row = {
            "file": f,
            "test": test,
            "registered": reg is not None,
            "has_entry": bool(reg and reg.get("entry")),
            "indexed": stem in indexed,
            "referenced_by": refs.get(f, []),
        }
        if test:
            row["status"] = "test"
        elif row["has_entry"]:
            row["status"] = "entry"
        elif row["referenced_by"]:
            row["status"] = "referenced"
        elif row["registered"]:
            row["status"] = "dormant"
        elif row["indexed"]:
            row["status"] = "indexed_only"
        else:
            row["status"] = "unlisted"
        rows[stem] = row
    return rows


def summarize(rows, registry, indexed, any_indexed):
    prod = {k: v for k, v in rows.items() if not v["test"]}
    by_status = {}
    for v in prod.values():
        by_status[v["status"]] = by_status.get(v["status"], 0) + 1
    all_stems = set(rows)
    gaps = {
        "uncovered_any_all": sorted(all_stems - any_indexed),
        "not_in_registry": sorted(k for k, v in prod.items() if not v["registered"]),
        "not_in_docs": sorted(k for k, v in prod.items() if not v["indexed"]),
        "unlisted": sorted(k for k, v in prod.items() if v["status"] == "unlisted"),
        "dormant": sorted(k for k, v in prod.items() if v["status"] == "dormant"),
    }
    return {
        "disk_total": len(rows),
        "disk_production": len(prod),
        "tests": len(rows) - len(prod),
        "registry": len(registry),
        "registry_entry": sum(1 for m in registry.values() if m.get("entry")),
        "docs_indexed": len(indexed),
        "docs_any": len(any_indexed),
        "uncovered_any_all": len(gaps["uncovered_any_all"]),
        "status_counts": dict(sorted(by_status.items())),
        "gaps": {k: {"count": len(v), "sample": v} for k, v in gaps.items()},
    }


def baseline_delta(current, baseline):
    """只罚增量：新增孤儿与已消解孤儿。基线里多余的名字不算错（可能已归档）。"""
    cur, base = set(current), set(baseline)
    return {"new": sorted(cur - base), "resolved": sorted(base - cur)}


def families(rows):
    fam = {}
    for k, v in rows.items():
        if v["test"]:
            continue
        m = re.match(r"([a-z]+)", k)
        key = m.group(1) if m else "?"
        fam[key] = fam.get(key, 0) + 1
    return dict(sorted(fam.items(), key=lambda x: -x[1]))


def to_md(summary, fam, top):
    lines = [
        "# 脚本三源对账（script_inventory）",
        "",
        "| 口径 | 数量 |",
        "|---|---|",
        f"| 盘上 .py | {summary['disk_total']} |",
        f"| 生产脚本（非 test） | {summary['disk_production']} |",
        f"| test_* | {summary['tests']} |",
        f"| registry 条目 | {summary['registry']}（有 run.py 子命令 {summary['registry_entry']}） |",
        f"| docs/016 表格收录（严格） | {summary['docs_indexed']} |",
        f"| docs/016 任意提及（toollint 口径） | {summary['docs_any']} |",
        f"| 未被 016 任意提及（全部脚本） | {summary['uncovered_any_all']} |",
        "",
        "| 状态 | 数量 |",
        "|---|---|",
    ]
    for k, v in summary["status_counts"].items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 差集", ""]
    for key in ("not_in_docs", "not_in_registry", "unlisted", "dormant"):
        g = summary["gaps"][key]
        lines.append(f"- **{key}**：{g['count']}　" + "、".join(g["sample"][:top]))
    lines += ["", "## 文件族（生产脚本，前 15）", "", "| 族 | 数量 |", "|---|---|"]
    for k, v in list(fam.items())[:15]:
        lines.append(f"| {k} | {v} |")
    return "\n".join(lines) + "\n"


def tree_inventory(root, files, tools):
    """Static import graph. Preserve paths, never guess ambiguous short names."""
    import ast
    from collections import defaultdict
    from registry import script_file
    from infrastructure.docs.docgen import _cap_of

    modules = {}
    short = defaultdict(set)
    rows = {}
    for rel in sorted(files):
        p = Path(rel)
        module = ".".join(p.with_suffix("").parts)
        modules[module.removesuffix(".__init__")] = rel
        short[p.stem].add(rel)
        rows[rel] = dict(test="tests" in p.parts or p.name.startswith("test_"),
                         tools=[], imports=[], imported_by=[], test_imports=[], lines=0)
    for name, meta in sorted(tools.items()):
        file = meta["file"]
        if file.endswith(".py"):
            rel = script_file(root, file).relative_to(root).as_posix()
            if rel in rows:
                rows[rel]["tools"].append(name)
    for rel, row in rows.items():
        source = (root / rel).read_text(encoding="utf-8-sig")
        row["lines"] = len(source.splitlines())
        row["domain"] = "测试" if row["test"] else _cap_of(Path(rel).stem)
        row["package"] = Path(rel).parent.as_posix()
        row["domain_source"] = "test" if row["test"] else "index"
        if row["domain"] == "其他":
            package = Path(rel).parts[0] if "/" in rel else None
            row["domain"] = package or "其他"
            row["domain_source"] = "package" if package else "unknown"
        row["runners"] = sorted({rigcheck_tools.runner_kind(tools[k]) for k in row["tools"]})
        row["entries"] = sorted({tools[k]["entry"] for k in row["tools"] if tools[k].get("entry")})
        names = set()
        for node in ast.walk(ast.parse(source, filename=rel)):
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                prefix = []
                if node.level:
                    prefix = list(Path(rel).parts[:-node.level])
                if node.module:
                    prefix.append(node.module)
                names.add(".".join(prefix))
                names.update(".".join(prefix + [a.name]) for a in node.names)
        targets = set()
        for name in names:
            if name in modules:
                targets.add(modules[name])
            elif len(short.get(name, ())) == 1:
                targets.update(short[name])
        targets.discard(rel)
        row["imports"] = sorted(targets)
        for target in targets:
            rows[target]["test_imports" if row["test"] else "imported_by"].append(rel)
    return rows


def write_tree(out):
    """Include new source files but exclude ignored dependencies and nested repos."""
    raw = run_capture(
        git_argv(None, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py"),
        cwd=HERE, check=True, text=False).stdout
    files = [os.fsdecode(f) for f in raw.split(b"\0") if f and (HERE / os.fsdecode(f)).is_file()]
    rows = tree_inventory(HERE, files, rigcheck_tools.TOOLS)
    prod = [r for r in rows.values() if not r["test"]]
    summary = dict(files=len(rows), production=len(prod), lines=sum(r["lines"] for r in prod),
                   registered=sum(bool(r["tools"]) for r in prod))
    from collections import Counter
    summary["domains"] = dict(sorted(Counter(r["domain"] for r in prod).items()))
    summary["domain_lines"] = {key: sum(r["lines"] for r in prod if r["domain"] == key)
                               for key in summary["domains"]}
    write_json(out, dict(summary=summary, rows=rows), indent=1)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def _source_files(root: Path) -> list[Path]:
    """规范脚本路径（根级 + 族目录 + 分层）；旧 `HERE.glob("*.py")` 分类后只剩根级 10 件。"""
    try:
        import registry
        return sorted(p for p in registry.script_paths(root) if p.is_file())
    except Exception:  # noqa: BLE001
        return sorted(Path(root).glob("*.py"))


def main():
    args = parse_args()
    if args.write_catalog or args.check_catalog or args.check_staged_catalog or args.check_committed_catalog:
        import registry
        if args.write_catalog:
            import subprocess
            from core import gate_rc
            try:
                count = registry.write_catalog(HERE)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                return gate_rc.refuse(str(e))
            print(f"INVENTORY|catalog_written={count}")
            return 0
        info = registry.check_catalog(HERE, staged=args.check_staged_catalog,
                                      committed=args.check_committed_catalog)
        print("INVENTORY|catalog=" + json.dumps(info, ensure_ascii=False))
        return 2 if info["error"] else int(info["noncanonical"])
    if args.tree_json:
        return write_tree(args.tree_json)
    srcs = _source_files(HERE)
    files = sorted(p.name for p in srcs)
    texts = {p.name: p.read_text(encoding="utf-8", errors="ignore") for p in srcs}
    doc_text = Path(args.docs).read_text(encoding="utf-8", errors="ignore")
    indexed = index_names(doc_text)
    any_indexed = index_names_any(doc_text)
    refs = refs_of(files, texts)
    rows = classify(files, rigcheck_tools.TOOLS, indexed, refs)
    summary = summarize(rows, rigcheck_tools.TOOLS, indexed, any_indexed)
    fam = families(rows)
    s = summary
    if not args.quiet:
        print("INVENTORY|disk=%d|prod=%d|test=%d|registry=%d|entry=%d|docs_table=%d|docs_any=%d|uncovered_any=%d|not_docs=%d|not_reg=%d|unlisted=%d|dormant=%d" % (
            s["disk_total"], s["disk_production"], s["tests"], s["registry"], s["registry_entry"],
            s["docs_indexed"], s["docs_any"], s["uncovered_any_all"],
            s["gaps"]["not_in_docs"]["count"], s["gaps"]["not_in_registry"]["count"],
            s["gaps"]["unlisted"]["count"], s["gaps"]["dormant"]["count"]))
    rc = 0
    payload = {"summary": summary, "families": fam, "rows": rows}
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(args.json), payload, indent=1)
        print("JSON|%s" % args.json)
    unlisted = s["gaps"]["unlisted"]["sample"]
    if args.write_baseline:
        write_json(Path(args.baseline), {"unlisted": unlisted}, indent=1)
        if not args.quiet:
            print("BASELINE_WRITE|%d|%s" % (len(unlisted), args.baseline))
    elif args.check_baseline:
        base = read_json(Path(args.baseline))["unlisted"]
        delta = baseline_delta(unlisted, base)
        if delta["new"] or not args.quiet:
            print("BASELINE|new=%d|resolved=%d|new_names=%s" % (
                len(delta["new"]), len(delta["resolved"]), ",".join(delta["new"]) or "-"))
        if delta["new"]:
            rc = 1      # 有违规（门禁层）= rc 1；rc 2 只留给「没判成」（gate_rc.GATE_REFUSED）
    if args.md:
        Path(args.md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.md).write_text(to_md(summary, fam, args.top), encoding="utf-8")
        print("MD|%s" % args.md)
    return rc


if __name__ == "__main__":
    import os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
    from core import gate_rc
    sys.exit(gate_rc.run_guarded(main))
