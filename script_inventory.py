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
- orphan_candidate = 未注册 + 未索引 + 无任何其它脚本引用（归档候选，不是叫你现在删）
- dormant       = 已注册但无 entry、无引用（台账里躺着的内部件）

用法：
    python _rigcheck/script_inventory.py [--json OUT] [--md OUT] [--top 30]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import rigcheck_tools  # noqa: E402

DOCS_016 = HERE.parent / "docs" / "016-tool_index_2026-11-29.md"


def parse_args():
    ap = argparse.ArgumentParser(prog="script_inventory.py")
    ap.add_argument("--json", default=None, help="写 JSON 读数")
    ap.add_argument("--md", default=None, help="写 Markdown 摘要")
    ap.add_argument("--top", type=int, default=30, help="清单每类展示条数")
    ap.add_argument("--docs", default=str(DOCS_016), help="工具索引文档路径")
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
            row["status"] = "orphan_candidate"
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
        "orphan_candidates": sorted(k for k, v in prod.items() if v["status"] == "orphan_candidate"),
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
    for key in ("not_in_docs", "not_in_registry", "orphan_candidates", "dormant"):
        g = summary["gaps"][key]
        lines.append(f"- **{key}**：{g['count']}　" + "、".join(g["sample"][:top]))
    lines += ["", "## 文件族（生产脚本，前 15）", "", "| 族 | 数量 |", "|---|---|"]
    for k, v in list(fam.items())[:15]:
        lines.append(f"| {k} | {v} |")
    return "\n".join(lines) + "\n"


def main():
    args = parse_args()
    files = sorted(p.name for p in HERE.glob("*.py"))
    texts = {f: (HERE / f).read_text(encoding="utf-8", errors="ignore") for f in files}
    doc_text = Path(args.docs).read_text(encoding="utf-8", errors="ignore")
    indexed = index_names(doc_text)
    any_indexed = index_names_any(doc_text)
    refs = refs_of(files, texts)
    rows = classify(files, rigcheck_tools.TOOLS, indexed, refs)
    summary = summarize(rows, rigcheck_tools.TOOLS, indexed, any_indexed)
    fam = families(rows)
    s = summary
    print("INVENTORY|disk=%d|prod=%d|test=%d|registry=%d|entry=%d|docs_table=%d|docs_any=%d|uncovered_any=%d|not_docs=%d|not_reg=%d|orphan=%d|dormant=%d" % (
        s["disk_total"], s["disk_production"], s["tests"], s["registry"], s["registry_entry"],
        s["docs_indexed"], s["docs_any"], s["uncovered_any_all"],
        s["gaps"]["not_in_docs"]["count"], s["gaps"]["not_in_registry"]["count"],
        s["gaps"]["orphan_candidates"]["count"], s["gaps"]["dormant"]["count"]))
    payload = {"summary": summary, "families": fam, "rows": rows}
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("JSON|%s" % args.json)
    if args.md:
        Path(args.md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.md).write_text(to_md(summary, fam, args.top), encoding="utf-8")
        print("MD|%s" % args.md)


if __name__ == "__main__":
    main()
