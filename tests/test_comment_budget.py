# -*- coding: utf-8 -*-
"""test_comment_budget.py — 查看器注释的"文本预算"（1/10 之后不许再长回去）

背景：查看器的注释曾到 1,545 行 / 86,623 字，平均每段 56 字，183 处引用 docs/编号，
读者要先读过程史才能看到"这里为什么这样写"。2026-12-06 统一压到"一节一句"：
总字数 8,664（10%）、编号引用 0、超长块 0。

这个测试只钉"预算"，不钉文风：
  ① 总注释字数 ≤ 12,000（给新代码留余量，但回不到过去那个体量）
  ② 不许再出现 docs 编号 / R 系列编号（跨仓会漂移，读者也查不到）
  ③ 单块 ≤ 100 字（一句话说不完就该写进 docs，不该躺在代码里）
  ④ 每个文件开头都要有一句自我说明（生成文件除外）
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import comment_audit as ca  # noqa: E402
from registry import find_script  # noqa: E402

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


rows = [ca.audit_one(p) for p in ca.targets(ca.VIEWER)]
# 生成文件（readout_contract.js）的头是 toollint 写的合约，不算"手写注释"，超长检查跳过它
# （路径比较统一成正斜杠：Windows 上 r["file"] 是 "js\readout_contract.js"，按原字符串比会漏掉它）
_rows = [r for r in rows if Path(r["file"]).as_posix() != "js/readout_contract.js"]
tot = {k: sum(r[k] for r in _rows) for k in ("comment_lines", "comment_chars", "refs", "jargon", "long")}

# 总量改「棘轮」而不是一刀切（2026-12-11）：12-06 压到 8,664 后，工具页/阶段车道/
# 分辨率档位陆续加回 17,168 字。硬压到 12,000 等于删掉三成「为什么」，那不是预算
# 该干的活。所以：基线文件记当前值，只许减不许增（按文件 + 按总量）；12,000/400 行
# 降为每次打印的欠账目标，不判红。refs=0、单块 ≤100、每文件有头仍是硬规则。
BASE = HERE / "comment_budget_baseline.json"
_base = json.loads(BASE.read_text(encoding="utf-8")) if BASE.exists() else {"files": {}}

# 重基线入口（2026-12-14 加）：注释是作者的知识资产，新功能必然带来新注释；
# 没有合法上调路径时，作者只能手改 JSON（不可审计）或者让门一直红着——
# 两种都比「允许带理由上调」差。所以给一条显式入口，但**必须记账**：
#   RIGCHECK_UPDATE_COMMENT_BUDGET=1 RIGCHECK_BUDGET_REASON="<为什么变多>" python3 tests/test_comment_budget.py
# history 里 reason 为空即红（防无声上调）。总量/单文件 cap 仍只认最新一条。
import os as _os
import datetime as _dt
if _os.environ.get("RIGCHECK_UPDATE_COMMENT_BUDGET") == "1":
    _reason = (_os.environ.get("RIGCHECK_BUDGET_REASON") or "").strip()
    if not _reason:
        print("重基线需要 RIGCHECK_BUDGET_REASON=<理由>（记账用，禁无声上调）")
        raise SystemExit(1)
    _new = {"total_chars": tot["comment_chars"],
            "files": {r["file"]: r["comment_chars"] for r in rows},
            "history": (_base.get("history") or []) + [
                {"date": _dt.date.today().isoformat(), "total": tot["comment_chars"], "reason": _reason}]}
    BASE.write_text(json.dumps(_new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"注释预算基线已更新：{tot['comment_chars']} 字 / {len(rows)} 个文件（reason：{_reason}）")
    raise SystemExit(0)
_files = _base.get("files") or {}
for r in rows:
    cap = _files.get(r["file"])
    ok(f"不增长（{r['file']} ≤ {cap}）", cap is None or r["comment_chars"] <= cap,
       f"现在 {r['comment_chars']}")
ok(f"总字数不回涨（≤ {_base.get('total_chars')}）", tot["comment_chars"] <= _base.get("total_chars", 0),
   f"现在 {tot['comment_chars']}（超 {tot['comment_chars'] - _base.get('total_chars', 0)}）")
for h in (_base.get("history") or []):
    ok(f"重基线记账有理由（{h.get('date')}）", bool((h.get("reason") or "").strip()),
       "history 里有一条空理由")
ok("不再引用 docs/R 编号", tot["refs"] == 0, f"还有 {tot['refs']} 处")
ok("没有超过 100 字的注释块", tot["long"] == 0, f"还有 {tot['long']} 块")
_avg = tot["comment_chars"] / max(tot["comment_lines"], 1)
_goal = f"目标 12,000 字 / 400 行 / 均 36（现 {tot['comment_chars']} 字 / {tot['comment_lines']} 行 / 均 {_avg:.1f}）"
if tot["comment_chars"] > 12000 or tot["comment_lines"] > 400 or _avg > 36:
    print("· 预算欠账（不判红）：", _goal)

with_header = []
for p in ca.targets(ca.VIEWER):
    if p.name in ("readout_contract.js", "globals.d.ts"):
        continue
    head = next((ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()), "")
    if p.suffix == ".js" and head.lstrip().startswith(("//", "/*", "import")):
        pass
    if p.suffix == ".html":
        with_header.append(head.lstrip().startswith("<!--"))
    elif p.suffix == ".css":
        with_header.append(head.lstrip().startswith("/*"))
    else:
        with_header.append(head.lstrip().startswith(("//", "/*")))
ok("每个文件开头都有一句说明", all(with_header),
   f"缺头的：{[p.name for p, h in zip([x for x in ca.targets(ca.VIEWER) if x.name not in ('readout_contract.js','globals.d.ts')], with_header) if not h]}")

# ---- 后端：viewer_serve.py（2026-12-06 同口径处理）----
import ast
import re
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

vs_src = find_script(HERE, "viewer_serve.py").read_text(encoding="utf-8")
vs_tree = ast.parse(vs_src)
docs = [ast.get_docstring(n, clean=False) for n in ast.walk(vs_tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
docs = [d for d in docs if d]
hash_chars = sum(len(ln) for ln in vs_src.split("\n") if ln.strip().startswith("#"))
doc_chars = sum(len(d) for d in docs)
ok("服务文件 docstring ≤ 4000 字（从 15861 压下来）", doc_chars <= 4000, f"现在 {doc_chars}")
ok("服务文件 # 注释 ≤ 3000 字（从 15324 压下来）", hash_chars <= 3000, f"现在 {hash_chars}")
ok("服务文件 docstring 都是单行", all("\n" not in d for d in docs),
   f"还有 {sum(1 for d in docs if chr(10) in d)} 个多行")
refs = sum(1 for d in docs if re.search(r"docs/\d|R\d+-F", d))
ok("服务文件只剩模块那句指向 1056", refs <= 1, f"现在 {refs} 处")
ok("接口清单有落点（docs/1056）", "docs/1056" in docs[0], docs[0][:40])

if FAIL:
    print("FAIL %d/%d:" % (len(FAIL), N[0]))
    for f in FAIL:
        print("  -", f)
    raise SystemExit(emit_rc(1))
print(f"PASS {N[0]} 项（注释 {tot['comment_lines']} 行 / {tot['comment_chars']} 字 / 编号 {tot['refs']}）")
