#!/usr/bin/env python
"""dead_evidence_report.py — 死证据指针存量债清单（2026-12-02，R36/R37）。

    python _rigcheck/dead_evidence_report.py [--root .] [--json]

这个闸门（`docs_lint` 第 ⑤ 条）判的是「文档里写的 `reports/x.json` 还在不在盘」。
按 `docs/219` 的账/料判据，料不进库、且 219 的清理**连文件一起删了**——
所以 docs 里写死的读数指针会变成既不在库也不在本机的死链，读者按图索骥扑空。

**销账只有两条路**：
  ① 改指**活着的**等价读数（读者能点开 = 最好）；
  ② 在文档正文**自陈**「该读数已出库/已转述，结论按已转述读」
     （措辞白名单见 `docs_lint.RE_SELF_DECLARED`，`docs_lint` 的闸门认这个）。

R37 起**没有机器侧基线了**——R35 那张冻结名单豁免了机器、读者看到的还是死指针；
换成文档自陈后机器与读者读同一句话，42 条存量逐条销完，机制随即退休。
所以本清单是**常驻体检**：任何一条死链没销完都会列在这里，退出码 1。

判据来源：`docs_lint.dead_evidence`（**单一真源**，不重写一遍）。
它返回的正是「盘上没有、且文档没自陈」的指针（含兄弟裸名口径）。

跑法：
    python _rigcheck/dead_evidence_report.py            # 人读清单
    python _rigcheck/dead_evidence_report.py --json     # 机读
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import docs_lint      # noqa: E402
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
from rigcheck_util import reports_root, effective_tool_root  # noqa: E402  （docs/753 读数在工具仓）
ensure_utf8_stdio()


def _targets(root: Path) -> list[Path]:
    out = sorted((root / "docs").glob("*.md"))
    for extra in ("README.md", "AGENTS.md"):
        p = root / extra
        if p.exists():
            out.append(p)
    return out


def scan_all(root: Path) -> list[dict]:
    """全仓所有死证据指针，逐条标出自陈状态（销账全量视图）。

    「死链」= 指针指向的读数不在盘。带 `self_declared=True` 的那些
    已经在正文说清了为什么点不开（读者与机器读同一句话）。
    """
    root = Path(root).resolve()
    rows = []
    for md in _targets(root):
        text = md.read_text(encoding="utf-8", errors="ignore")
        doc_rel = md.relative_to(root).as_posix()
        for rel, declared, line_no in _walk_pointers(root, text):
            rows.append({
                "doc": doc_rel,
                "pointer": rel,
                "self_declared": declared,
                "line_no": line_no,
            })
    return rows


def scan_unsettled(root: Path) -> list[dict]:
    """扫出**未自陈**的死链（真正还欠着的账）。

    死链本体由 `docs_lint.dead_evidence` 判（**单一真源**，不重写一遍）：
    它返回的就是「盘上没有、且文档没自陈」的指针——含兄弟裸名口径。
    """
    root = Path(root).resolve()
    rows = []
    for md in _targets(root):
        text = md.read_text(encoding="utf-8", errors="ignore")
        doc_rel = md.relative_to(root).as_posix()
        for rel in docs_lint.dead_evidence(root, doc_rel, text):
            rows.append({
                "doc": doc_rel,
                "pointer": rel,
                "self_declared": False,
                "line_no": _find_line(text, rel),
            })
    return rows


def _walk_pointers(root: Path, text: str):
    """产出 (指针, 是否已自陈, 行号) —— 含 `reports/` 指针与兄弟裸名两种形态。"""
    seen = set()
    for rx in (docs_lint.RE_EVIDENCE_PTR, docs_lint.RE_EVIDENCE_CTX):
        for m in rx.finditer(text):
            rel = m.group(1).rstrip(".,;:)")
            if rel in docs_lint.EVIDENCE_EXAMPLE or rel in docs_lint.EVIDENCE_BY_NAME:
                continue
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.start())
            line = text[ls:le if le > 0 else len(text)]
            if docs_lint.RE_EVIDENCE_ARG.search(line):
                continue
            if (reports_root(effective_tool_root(root)) / rel).exists():
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield rel, docs_lint._self_declared(text, m.start(), rel), \
                text[:m.start()].count("\n") + 1
    # 兄弟裸名（同行清单里没重复写目录的裸文件名）
    for i, line in enumerate(text.splitlines(), 1):
        ptrs = [m.group(1).rstrip(".,;:)")
                for rx in (docs_lint.RE_EVIDENCE_PTR, docs_lint.RE_EVIDENCE_CTX)
                for m in rx.finditer(line)]
        if not ptrs:
            continue
        for m in docs_lint.RE_BARE_SIBLING.finditer(line):
            name = m.group(1)
            if name in docs_lint.EVIDENCE_EXAMPLE or name in docs_lint.EVIDENCE_BY_NAME:
                continue
            if name in ptrs or name in seen:
                continue
            if docs_lint._resolve_sibling(root, name, ptrs):
                continue
            seen.add(name)
            yield name, docs_lint._self_declared_line(line, name), i


def _find_line(text: str, rel: str) -> int:
    """这个指针在文中的行号（1 起；找不到返 0）。"""
    base = rel.rstrip("/").split("/")[-1]
    for i, line in enumerate(text.splitlines(), 1):
        if base in line or rel in line:
            return i
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="死证据指针存量债清单")
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    a = ap.argv_args = ap.parse_args(argv)

    rows = scan_all(Path(a.root))
    self_n = sum(1 for r in rows if r["self_declared"])
    still_n = sum(1 for r in rows if not r["self_declared"])

    if a.json:
        print(json.dumps({
            "rows": rows,
            "summary": {
                "total": len(rows),
                "self_declared": self_n,
                "not_self_declared": still_n,
            },
        }, ensure_ascii=False, indent=2))
        return 0 if still_n == 0 else 1

    print(f"死证据指针：全仓 {len(rows)} 处"
          f"（已自陈 {self_n} / 未自陈 {still_n}）")
    print()
    if not rows:
        print("✓ 没有死证据指针——全部指向盘上存在的读数")
        return 0
    cur = None
    for r in rows:
        if r["doc"] != cur:
            cur = r["doc"]
            print(f"· {cur}")
        tag = "自陈✓" if r["self_declared"] else "未自陈✗"
        print(f"    L{r['line_no']:<5} {tag}  {r['pointer']}")
    print()
    print("销账两条路：① 改指活着的等价读数 ② 正文自陈「已出库/已转述」"
          "（措辞白名单 docs_lint.RE_SELF_DECLARED）")
    return 0 if still_n == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
