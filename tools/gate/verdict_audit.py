"""tools/gate/verdict_audit.py — 首屏判定 `_verdict()` 的出口体检：哪条 return 真的会被走到

为什么存在：整个仓库最后只有 `status_scan._verdict()` 一个函数，把一堆 check 压成一个
人读的标签（PASS / SPLIT_BLOCKED / S3_PASS…）。它里面十来个 `return` 就是「判决书」的
全部出口。两个问题没人回答过：

  1) **出口可达性** —— 每条 `return` 在真实输入形状下有没有可能被走到？走不到的出口
     等于文档里写着、实际不存在的判据（docs/738 在形变闸门上见过同一类：8/8 全红）。
  2) **同标签多来路** —— 同一个标签能不能由多条互不相干的出口产生？能的话读的人
     分不出「为什么被拦」，「BLOCKED」这样的词就成了没有因果的噪声。

两条证据都不改代码：
  · 真读数：`reports/status.json` 的每条 asset × 盘上 `asset.json`（checks 在里面），
    直接调生产 `_verdict`，用 `sys.settrace` 记下命中了哪个 return 行——不复制判定逻辑；
  · 形状网格：status × pointer × split.verdict × deform 四维穷举（320 格），
    在**输入形状层面**看每个出口有没有反例。它不是判定逻辑的副本，是输入域。

    python _rigcheck/run.py raw verdict_audit -- --write

只读：不开 Blender、不改任何资产、不重算读数。体检件只报不红（同 discrim_power）。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import itertools
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = TOOL_REPO_ROOT

sys.path.insert(0, str(HERE))
from infrastructure.registry import status_scan as ss  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, REPO_ROOT  # noqa: E402  （✓/✗ 撞 GBK 控制台，docs/143）
ROOT = REPO_ROOT
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import reports_root, dist_path  # noqa: E402  报告根/成品区唯一事实源

REPORTS = reports_root()

ensure_utf8_stdio()

# 穷举用的输入域（只描述「输入长什么样」，不描述「怎么判」）
STATUSES = (None, "BLOCKED", "PASS", "PASS_WITH_LIMITS")
POINTERS = (None, 3, 4, 5)
SPLITS = (None,
          {"verdict": "SPLIT_FAIL"},
          {"verdict": "MONOLITH"},
          {"verdict": "PARTIAL"},
          {"verdict": "SPLIT_NA_TIER"},
          {"verdict": "PASS"})
DATAS = (None,
         {"checks": {"deform_probe": {"poses_run": 0}}},                          # 没测
         {"checks": {"deform_probe": {"poses_run": 100, "failed_poses": 0}}},     # 测了全绿
         {"checks": {"deform_probe": {"poses_run": 100, "failed_poses": 3}}})     # 超线


def sites(src: str | None = None) -> list[dict]:
    """`_verdict` 的所有出口：[(行号, 这条出口能返回的标签们)]，按行号排。"""
    src = src or (HERE / "infrastructure/registry/status_scan.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_verdict")
    out = []
    def _labels(node) -> tuple:
        # 只认「这条出口能返回什么」：裸常量或三元两支；别把 sp.get("verdict") 的键名
        # 当成标签（首版就把字符串 "verdict" 收进了标签表）。
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return (node.value,)
        if isinstance(node, ast.IfExp):
            return tuple(sorted(set(_labels(node.body)) | set(_labels(node.orelse))))
        return ()

    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and _labels(node.value):
            out.append({"line": node.lineno, "labels": _labels(node.value)})
    return sorted(out, key=lambda s: s["line"])


def probe(rec: dict, data, return_lines: set) -> tuple[str, set]:
    """调生产 `_verdict`，用 trace 记下这次走的是哪个 return 行（不复制判定逻辑）。"""
    hit: set = set()
    code = ss._verdict.__code__

    def tr(frame, event, arg):
        if frame.f_code is code and event == "line" and frame.f_lineno in return_lines:
            hit.add(frame.f_lineno)
        return tr

    sys.settrace(tr)
    try:
        verdict = ss._verdict(rec, data)
    finally:
        sys.settrace(None)
    return verdict, hit


def grid(return_lines: set) -> tuple[dict, dict]:
    """四维穷举：每个出口被哪一格走到、每个标签由哪些出口产生。"""
    reach: dict = defaultdict(list)
    by_label: dict = defaultdict(set)
    for status, ptr, split, data in itertools.product(STATUSES, POINTERS, SPLITS, DATAS):
        rec = {"status": status, "pointer": ptr, "split": split}
        verdict, hit = probe(rec, data, return_lines)
        for ln in hit:
            reach[ln].append((status, ptr, (split or {}).get("verdict"), bool(data)))
        by_label[verdict].add(frozenset(hit))
    return dict(reach), dict(by_label)


def corpus(root: Path = REPORTS) -> list[tuple[str, dict, object]]:
    """真读数：status.json 的每条 asset + 盘上 asset.json（checks 在后者里）。"""
    st = root / "status.json"
    if not st.is_file():
        return []
    doc = read_json(st)
    out = []
    for rec in doc.get("assets") or []:
        name = rec.get("dir", "")
        # asset.json 落在交付树（rigcheck-dist/），status.json 的 dir_path 指的却是
        # 中间件树（rigcheck-assets/）——两棵树同名不同物，首版只认前者，12 条全落空。
        for aj in (ROOT / (rec.get("dir_path") or "") / "asset.json",
                   dist_path(f"{name}/asset.json", root=ROOT)):
            if aj.is_file():
                data = read_json(aj)
                break
        else:
            data = None
        out.append((rec.get("dir", "?"), rec, data))
    return out


def audit(root: Path = REPORTS) -> dict:
    sites_ = sites()
    lines = {s["line"] for s in sites_}
    reach, by_label = grid(lines)

    rows = []
    corpus_hits: Counter = Counter()
    corpus_by_label: dict = defaultdict(Counter)
    for name, rec, data in corpus(root):
        verdict, hit = probe(rec, data, lines)
        for ln in hit:
            corpus_hits[ln] += 1
            corpus_by_label[ln][verdict] += 1

    for s in sites_:
        ln = s["line"]
        rows.append({
            "line": ln,
            "labels": list(s["labels"]),
            "corpus_hits": corpus_hits.get(ln, 0),
            "corpus_verdicts": dict(corpus_by_label.get(ln, {})),
            "grid_witness": len(reach.get(ln, [])),
            "example": (lambda w: {"status": w[0], "pointer": w[1],
                                   "split": w[2], "has_data": w[3]})(reach[ln][0])
            if reach.get(ln) else None,
            "dead": corpus_hits.get(ln, 0) == 0 and not reach.get(ln),
        })

    multi = {lab: sorted(x for s in ways for x in s) for lab, ways in by_label.items()
             if len(ways) > 1}
    return {
        "sites": rows,
        "labels": {s["line"]: list(s["labels"]) for s in sites_},
        "label_ways": {lab: len(ways) for lab, ways in by_label.items()},
        "multi_way_labels": multi,
        "corpus_n": len(corpus(root)),
        "grid_n": len(STATUSES) * len(POINTERS) * len(SPLITS) * len(DATAS),
    }


def render(res: dict) -> str:
    rows = res["sites"]
    dead = [r for r in rows if r["dead"]]
    lines = [f"首屏判定出口体检：{len(rows)} 个 return × "
             f"真读数 {res['corpus_n']} 条 × 形状网格 {res['grid_n']} 格", ""]
    hdr = f"{'行':<6}{'标签':<26}{'真读数':<7}{'网格反例':<9}判定"
    lines += [hdr, "-" * 78]
    for r in rows:
        lab = "/".join(r["labels"])[:24]
        mark = "✗ 死出口" if r["dead"] else ("✓ 真读数" if r["corpus_hits"] else "· 仅网格")
        lines.append(f"{r['line']:<6}{lab:<26}{r['corpus_hits']:<7}{r['grid_witness']:<9}{mark}")
    lines.append("")
    if dead:
        lines.append(f"× {len(dead)} 条出口在真读数与形状网格下都走不到："
                     + ", ".join(f"L{r['line']}" for r in dead))
    else:
        lines.append("✓ 每条出口都有反例（形状网格层面），无死出口")
    real = [r for r in rows if r["corpus_hits"]]
    if real:
        lines.append("真读数命中明细：" + "；".join(
            f"L{r['line']} " + "×".join(f"{k}{v}" for k, v in r["corpus_verdicts"].items())
            for r in real))
    never = [r for r in rows if not r["corpus_hits"] and not r["dead"]]
    if never:
        lines.append(f"· {len(never)} 条出口只在网格里有反例、真读数没走到："
                     + ", ".join(f"L{r['line']}({'/'.join(r['labels'])})" for r in never))
    if res["multi_way_labels"]:
        lines.append("")
        lines.append("同一标签多条来路（读的人分不出原因）：")
        for lab, ls in sorted(res["multi_way_labels"].items()):
            lines.append(f"  {lab:<22} ← L" + " / L".join(str(x) for x in ls))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="首屏判定出口体检（只读 reports/ + status_scan 源码）")
    ap.add_argument("--root", default=str(REPORTS), help="读数根（默认 _rigcheck/reports）")
    ap.add_argument("--write", action="store_true", help="写 checks/verdict_sites.json")
    a = ap.parse_args(argv)

    root = Path(a.root)
    res = audit(root)
    print(render(res))
    if a.write:
        out = root / "checks" / "verdict_sites.json"
        write_json(out, res, indent=1)
        print(f"\n  → {out}")
    return 0        # 体检件只报不红


if __name__ == "__main__":
    sys.exit(main())
