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

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs.docs_lint import (scan_dead_evidence, scan_unsettled, DEAD_EVIDENCE_BASELINE,  # noqa: E402
                       walk_evidence)
scan_all = scan_dead_evidence   # 对外兼容名（原本地实现 2026-12-12 搬进 docs_lint）
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
ensure_utf8_stdio()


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
    raise SystemExit(emit_rc(main()))
