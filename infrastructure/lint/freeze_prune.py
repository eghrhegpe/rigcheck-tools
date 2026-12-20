# -*- coding: utf-8 -*-
"""freeze_prune.py — 三份「存量冻结名单」的体检与裁剪（D12，2026-12-09）。

名单的设计本来是对的：新增违规硬红、存量冻结不罚（docs/218 §二「冻结即止损」）。
但它们都写成「只减不增」，而**减**这一步一直没人做：条目对应的违规修好了、件归档了，
名单里那一行还留着。名单越长越松——豁免面在悄悄扩大，而红只对「名单外」生效。
2026-12-09 实测：
  · readout_fp_baseline：89 条，缺项 16（已补指纹或已删）
  · reports_root_baseline：111 条，缺项 95（大半已归档，名单几乎是废的）
  · scripts_root_baseline：缺项 0（这条线一直在维护，是反例）

本脚本只做两件事：
  `--check`  报「总数 / 还在起作用 / 缺项」+ 失真判词（缺项率 > 50% 黄、> 80% 红）
  `--prune`  把缺项条目从 baseline 源码里**逐行删掉**（默认 dry-run；`--write` 才落盘）

为什么逐行删而不是重写整个列表：三份文件里条目之间夹着「这条为什么在这」的注释，
重写列表会把它们全丢掉。只删 AST 定位到的元素行，注释与分组原样保留。

安全闸：`--prune --write` 之后必须跑一次 `toollint` 并满足「新增数不变 + 缺项归零」，
否则说明删掉了仍在起作用的豁免——那一步不在本脚本里自动做，也别省。
"""
from __future__ import annotations
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import ast
import json
import sys
from pathlib import Path

_HERE = TOOL_REPO_ROOT
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from proc_io import write_json  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  主仓根唯一来源
HERE = _HERE
ROOT = REPO_ROOT


def _module(name: str):
    import importlib
    sys.path.insert(0, str(HERE))
    if (HERE / "infrastructure" / "ci" / f"{name}.py").exists():
        return importlib.import_module(f"infrastructure.ci.{name}")
    return importlib.import_module(name)


def _check_readout():
    import toollint
    new, gone, unattributed = toollint.check_readout_fingerprints(HERE)
    total = len(_module("readout.readout_fp_baseline").FROZEN_FILES)
    return total, total - len(gone), gone


def _check_reports_root():
    import toollint
    new, gone = toollint.check_reports_root_growth(ROOT)
    total = len(_module("reports_root_baseline").FROZEN)
    return total, total - len(gone), gone


def _check_scripts():
    import toollint
    sinc = toollint.check_scripts_increment(ROOT, HERE)
    gone = sinc.get("dropped") or []
    total = len(_module("scripts_root_baseline").FROZEN)
    return total, total - len(gone), gone


# (键, baseline 文件名, 变量名, 取缺项的函数)
LISTS = [
    ("readout", "readout/readout_fp_baseline.py", "FROZEN_FILES", _check_readout),
    ("reports_root", "infrastructure/ci/reports_root_baseline.py", "FROZEN", _check_reports_root),
    ("scripts", "infrastructure/ci/scripts_root_baseline.py", "FROZEN", _check_scripts),
]


def item_lines(path: Path, var: str, drop) -> list:
    """名单里这些值的**元素行号**（1-based）。一行一项；一行多项或含括号行一律跳过并报。"""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    node = None
    nodes = []
    for st in tree.body:
        if isinstance(st, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == var for t in st.targets):
                nodes.append(st.value)
        elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name) and st.target.id == var:
            nodes.append(st.value)        # `FROZEN_FILES += [...]`：增量块同样要删
    if not nodes:
        return []
    out, skipped = [], []
    for node in nodes:
        if isinstance(node, ast.Call):     # frozenset([...])
            node = node.args[0] if node.args else None
        if not isinstance(node, (ast.List, ast.Tuple)):
            continue
        for elt in node.elts:
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                continue
            if elt.value not in drop:
                continue
            ln = elt.lineno
            if elt.end_lineno != ln:      # 跨行元素：不敢按行删
                skipped.append((elt.value, ln))
                continue
            line = src.splitlines()[ln - 1]
            if any(ch in line for ch in "([])"):   # 与括号同行的元素：删了会破坏结构
                skipped.append((elt.value, ln))
                continue
            out.append(ln)
    return sorted(set(out)), skipped if skipped else []


def prune(path: Path, var: str, drop, write: bool = False) -> dict:
    got = item_lines(path, var, drop)
    lines, skipped = got if isinstance(got, tuple) else (got, [])
    src = path.read_text(encoding="utf-8")
    body = src.splitlines(keepends=True)
    keep = [ln for i, ln in enumerate(body, 1) if i not in set(lines)]
    res = {"file": path.name, "var": var, "to_drop": len(drop), "removable_lines": len(lines),
           "skipped": skipped, "written": False}
    if write and lines:
        path.write_text("".join(keep), encoding="utf-8")
        res["written"] = True
    return res


def verdict_of(rows) -> str:
    """缺项率 = 这份名单里「已经不再起作用」的条目占比；过半就说明它在豁免旧账。"""
    worst = max((r["gone_rate"] for r in rows), default=0.0)
    return "RED" if worst > 0.8 else ("YELLOW" if worst > 0.5 else "OK")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="freeze", description="三份存量冻结名单的体检与裁剪")
    ap.add_argument("--check", action="store_true", help="只报数与失真判词（黄/红按缺项率）")
    ap.add_argument("--prune", action="store_true", help="删缺项条目（默认 dry-run）")
    ap.add_argument("--write", action="store_true", help="配合 --prune：真落盘")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args(list(argv or []))

    rows = []
    for key, fname, var, fn in LISTS:
        total, alive, gone = fn()
        rate = (len(gone) / total) if total else 0.0
        rows.append({"key": key, "file": fname, "var": var, "total": total,
                     "alive": alive, "gone": len(gone), "gone_rate": round(rate, 3),
                     "gone_list": list(gone)})
    if a.json_out:
        write_json(Path(a.json_out), rows, indent=1)

    verdict = verdict_of(rows)
    print(f"freeze: {verdict}")
    for r in rows:
        print(f"  {r['key']:<13s} {r['file']}  {r['var']}: 总 {r['total']} / 还在起作用 {r['alive']}"
              f" / 缺项 {r['gone']}（{r['gone_rate']:.0%}）")
    if verdict != "OK":
        print("  · 缺项率过半 = 这份名单主要在豁免早已修好的东西；判据的可信度已经退化，该裁")

    if a.prune:
        drop_by_file = {}
        for r in rows:
            if r["gone_list"]:
                drop_by_file.setdefault(r["file"], (r["var"], set(r["gone_list"])))
        for fname, (var, drop) in drop_by_file.items():
            res = prune(HERE / fname, var, drop, write=a.write)
            print(f"  {fname}: 将删 {res['removable_lines']}/{res['to_drop']} 条"
                  + ("（已落盘）" if res["written"] else "（dry-run，加 --write 落盘）"))
            if res["skipped"]:
                print(f"    ! {len(res['skipped'])} 条无法按行删（跨行/与括号同行），需手改：{res['skipped'][:3]}")
        print("  落盘后请跑：python _rigcheck/toollint.py —— 必须「新增数不变 + 缺项归零」，否则删错豁免")
    return 1 if verdict == "RED" else 0


if __name__ == "__main__":
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    sys.exit(main(sys.argv[1:]))
