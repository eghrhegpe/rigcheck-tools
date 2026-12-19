# -*- coding: utf-8 -*-
"""agent_cli.py — AI 接入层的命令行镜像：不用 MCP 客户端也能用同一套查询。

    python _rigcheck/agent/agent_cli.py search 截面 高亮 --limit 5
    python _rigcheck/agent/agent_cli.py docs 身高 0.9% --limit 5
    python _rigcheck/agent/agent_cli.py pairs <evidence.csv> --part 4 --min-w 13 --limit 5 --json
    python _rigcheck/agent/agent_cli.py evidence [--json]
    python _rigcheck/agent/agent_cli.py specs

与 tools/rig/mcp_serve.py 共用 agent/agent_api.py（同一份实现，不另写判据）。
退出码：0 成功且有结果 / 1 查询失败或 ok=False（错误文案打到 stdout）/ 2 用法错。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TOOLS_DIR = _HERE.parent            # _rigcheck
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from agent import agent_api as API  # noqa: E402


def _print_search(res: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    print("命中 %d 条，显示 %d 条（offset=%d%s）：" % (
        res.get("total", 0), res.get("shown", 0), res.get("offset", 0),
        "，还有更多" if res.get("truncated") else ""))
    for h in res.get("hits", []):
        print("%-24s [%s · %s]  %s" % (h["name"], h["file"], h["runner"], h["purpose"]))
    for d in res.get("docs", []):
        print("  [文档] %s — %s" % (d["path"], d["title"]))


def _print_docs(res: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    print("命中 %d 篇，显示 %d 篇（offset=%d，scope=%s%s）：" % (
        res.get("total", 0), res.get("shown", 0), res.get("offset", 0), res.get("scope", "active"),
        "，同义词扩展 " + "/".join(res.get("expanded", [])) if res.get("expanded") else ""))
    for h in res.get("hits", []):
        tag = "归档" if h.get("archived") else (h.get("doc_id") or "文档")
        print("  [%s] %s — %s  (score %.2f, %d 行)" % (
            tag, h["path"], h["title"], h.get("score", 0.0), h.get("lines", 0)))
        if h.get("claim"):
            print("      主张：%s" % h["claim"])
        sn = h.get("snippet") or {}
        if sn:
            print("      L%s: %s" % (sn.get("line", "?"), sn.get("text", "")))


def _print_pairs(res: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    print("命中 %d 对（part=%s，w>%g mm）：max %.3f / P50 %.3f / P95 %.3f" % (
        res.get("matched_pairs", 0), res.get("part_filter"), res.get("min_w_mm_strict", 0.0),
        res.get("w_max_mm", 0.0), res.get("w_p50_mm", 0.0), res.get("w_p95_mm", 0.0)))
    for r in res.get("top", []):
        print("  #%d × #%d  face %d × %d  true_w %.3f mm（old %.3f）" % (
            r["part_a"], r["part_b"], r["face_a"], r["face_b"], r["true_w_mm"], r["old_mm"]))


def _print_evidence(res: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    print("evidence 目录 %d 个：" % res.get("count", 0))
    for e in res.get("entries", []):
        c = e["counts"]
        print("  %s  (csv %d / json %d / png %d / md %d)" % (e["dir"], c["csv"], c["json"], c["png"], c["md"]))


def _print_specs(as_json: bool) -> None:
    rows = [{"name": s["name"], "annotations": s["annotations"]} for s in API.tool_specs()]
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for r in rows:
        a = r["annotations"]
        print("%-28s readOnly=%s destructive=%s  %s" % (
            r["name"], a.get("readOnlyHint"), a.get("destructiveHint"), a.get("title", "")))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent_cli.py", description="AI 接入层 CLI（与 MCP 同实现）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="按关键词检索工具台账（TOOLS）+ 文档标题（-词 排除，中文扩同义词）")
    s.add_argument("keyword", nargs="+")
    s.add_argument("--family", default=None, help="只查某个一级子目录族（如 skirt / uv / agent）")
    s.add_argument("--exclude", action="append", default=None,
                   help="排除词（可多次）；也可把 -词 写在同一引号串里：search \"穿模 -层叠\"")
    s.add_argument("--limit", type=int, default=15)
    s.add_argument("--offset", type=int, default=0)
    s.add_argument("--json", action="store_true")

    d = sub.add_parser("docs", help="检索项目文档正文（根入口 + docs/ + .agents/skills；返回行号+摘录+一句话/主张）")
    d.add_argument("keyword", nargs="+")
    d.add_argument("--scope", choices=("active", "all", "archive"), default="active",
                   help="active（默认，不含 _archive/）/ all（含归档）/ archive（只看归档）")
    d.add_argument("--limit", type=int, default=8)
    d.add_argument("--offset", type=int, default=0)
    d.add_argument("--json", action="store_true")

    p = sub.add_parser("pairs", help="查 clearance 真深度 evidence 表（按件/阈值过滤 + 分位）")
    p.add_argument("csv_path")
    p.add_argument("--part", type=int, default=None)
    p.add_argument("--min-w", type=float, default=0.0)
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true")

    e = sub.add_parser("evidence", help="列 rigcheck-assets 下 evidence 目录索引")
    e.add_argument("--json", action="store_true")

    sp = sub.add_parser("specs", help="列 MCP 工具名与注解（不启服务）")
    sp.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "search":
        q = " ".join(a.keyword) + "".join(" -" + x for x in (a.exclude or []))
        res = API.tools_search(q, limit=a.limit, offset=a.offset, family=a.family)
        if res.get("ok"):
            _print_search(res, a.json)
        else:
            print(res.get("error", "查询失败"))
        return 0 if res.get("ok") else 1
    if a.cmd == "docs":
        res = API.docs_search(" ".join(a.keyword), limit=a.limit, offset=a.offset, scope=a.scope)
        if res.get("ok"):
            _print_docs(res, a.json)
        else:
            print(res.get("error", "查询失败"))
        return 0 if res.get("ok") else 1
    if a.cmd == "pairs":
        res = API.clearance_pairs(a.csv_path, part=a.part, min_w_mm=a.min_w, limit=a.limit, offset=a.offset)
        if res.get("ok"):
            _print_pairs(res, a.json)
        else:
            print(res.get("error", "查询失败"))
        return 0 if res.get("ok") else 1
    if a.cmd == "evidence":
        _print_evidence(API.evidence_index(), a.json)
        return 0
    if a.cmd == "specs":
        _print_specs(a.json)
        return 0
    print("未知子命令 %r" % a.cmd)
    return 2


if __name__ == "__main__":
    import os as _os
    _sys_path = _os.path.dirname(_os.path.abspath(__file__))
    if _sys_path not in sys.path:
        sys.path.insert(0, _sys_path)
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    raise SystemExit(main())
