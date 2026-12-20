# -*- coding: utf-8 -*-
"""refgraph.py — 反向引用图：谁在用这个脚本（T0 的删除依据，纯 python）

    python3 _rigcheck/refgraph.py            # 打印簇内引用 ≤5 的脚本
    python3 _rigcheck/refgraph.py --json     # 落 reports/refgraph.json
    python3 _rigcheck/refgraph.py --docs     # 连 docs / skills 里的点名一起数

计数口径（刻意保守，宁少不多）：
  1. import 语句（AST，`import x` / `from x import`）；
  2. `_script("x")` / `"x.py"` 字面量（run.py 台账与 subprocess 的真相）；
  3. 可选：`../docs/*.md` 与 `.agents/skills/**/*.md` 里出现 `x.py`。
不计：函数同名（`shotlib.render` 不是模块引用）、注释里的提及。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json, run_capture, git_argv  # noqa: E402

import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from rigcheck_util import ensure_utf8_stdio, REPO_ROOT
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
REPORT = reports_root() / "refgraph.json"
CLUSTER_RE = re.compile(
    r"(shot|render|contact_sheet|view_contract|viewer_serve|view_|viewcompare|"
    r"compare|preview|pose|turntable|legend|overlay|frame|bind_views|normalize_views|"
    r"shot_classify|split_shots)", re.I)


def py_files() -> list[Path]:
    import registry
    return registry.script_paths(HERE)


def refs_of(p: Path) -> tuple[set[str], set[str]]:
    """返回 (import 的模块名, 字面量里提到的 .py 名)。"""
    mods, lits = set(), set()
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        tree = None
    if tree is not None:
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for al in n.names:
                    mods.add(al.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                if n.module and n.level == 0:
                    mods.add(n.module.split(".")[0])
    txt = p.read_text(encoding="utf-8", errors="ignore")
    for m in re.finditer(r"[\"']([A-Za-z0-9_]+)\.py[\"']", txt):
        lits.add(m.group(1))
    for m in re.finditer(r"_script\(\s*[\"']([A-Za-z0-9_]+)[\"']", txt):
        lits.add(m.group(1))
    return mods, lits


def build(with_docs: bool = False) -> dict:
    files = py_files()
    stems = {p.stem for p in files}
    inbound: dict[str, list[dict]] = defaultdict(list)
    for p in files:
        mods, lits = refs_of(p)
        for target in (mods | lits) & stems:
            if target == p.stem:
                continue
            inbound[target].append({"from": p.name, "kind": "import" if target in mods else "literal"})

    docs = defaultdict(int)
    if with_docs:
        globs = [ROOT / "docs", ROOT / ".agents" / "skills"]
        for g in globs:
            for md in g.rglob("*.md"):
                t = md.read_text(encoding="utf-8", errors="ignore")
                for s in stems:
                    if f"{s}.py" in t:
                        docs[s] += 1

    rows = []
    for p in files:
        n = len(inbound.get(p.stem, []))
        d = docs.get(p.stem, 0)
        tier = "DEAD" if n <= 1 else ("SEMI" if n <= 5 else "LIVE")
        rows.append({
            "name": p.name, "stem": p.stem,
            "loc": sum(1 for _ in p.open(encoding="utf-8", errors="ignore")),
            "inbound": n, "tier": tier, "docs": d,
            "from": sorted({x["from"] for x in inbound.get(p.stem, [])}),
        })
    rows.sort(key=lambda r: (r["inbound"], r["name"]))
    return {"with_docs": with_docs, "files": len(files), "rows": rows}


def liveness(rows: list[dict], days: int = 60, age_fn=None) -> list[dict]:
    """给「DEAD」补死亡证明：四道证据任一存在即不是死件（2026-12-08 实测）。

    只按 import 数判死会漏掉独立 CLI：全仓 337 个 DEAD 里绝大多数是「人敲命令跑」
    的工具，inbound=0 是设计而非废弃。四道证据：
      1. 文档点名（docs/ + .agents/skills，测过：asset_rig_frame 10 处）
      2. toollint / scripts_root 基线名单（删了 toollint 直接红）
      3. run.py 台账入口（TOOLS）
      4. 测试点名（test_*.py 里的字面量，含 --python 调用）
      5. 新鲜度：60 天内改过 → 不判死（今天的活儿不叫死件）
    """
    base = (HERE / "infrastructure" / "ci" / "scripts_root_baseline.py").read_text(encoding="utf-8", errors="ignore")
    tlb = (HERE / "infrastructure" / "lint" / "toollint_rules_baseline.py").read_text(encoding="utf-8", errors="ignore")
    from rigcheck_tools import TOOLS
    entries = {v["file"] for v in TOOLS.values()}
    # 台账 file 可能带族目录（pose/pose_shot.py）；按 basename 再出一份，否则搬迁后
    # 在用脚本查不到 entry，会被判成可退役（registry 模块注释里写的就是这个口径）。
    entry_names = {f.rsplit("/", 1)[-1] for f in entries}
    tests_txt = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                          for p in HERE.glob("test_*.py"))

    out = []
    for r in rows:
        stem = r["stem"]
        ev = {
            "docs": r.get("docs", 0),
            "baseline": f'"{stem}"' in base or f"{stem}.py" in tlb,
            "entry": r["name"] in entries or r["name"].rsplit("/", 1)[-1] in entry_names,
            "tests": f"{stem}.py" in tests_txt or f"import {stem}" in tests_txt,
            "inbound": r["inbound"],
        }
        fresh = (age_fn or _days_since)(r["name"])
        ev["age_days"] = fresh
        r2 = dict(r, evidence=ev)
        verdict = "RETIRE" if (
            ev["inbound"] == 0 and ev["docs"] == 0 and not ev["baseline"]
            and not ev["entry"] and not ev["tests"] and fresh >= days) else "KEEP"
        r2["retire"] = verdict
        out.append(r2)
    return out


def _days_since(name: str) -> int:
    """文件最后一次提交距今多少天（未入 git 记 0 = 新鲜）。"""
    import datetime as _dt
    import subprocess
    try:
        s = run_capture(git_argv(None, "log", "-1", "--format=%cs", "--", name), cwd=HERE).stdout.strip()
        if not s:
            return 0
        return (_dt.date.today() - _dt.date.fromisoformat(s)).days
    except Exception:
        return 0


def main() -> int:
    a = sys.argv[1:]
    with_docs = "--docs" in a
    data = build(with_docs)
    cluster = [r for r in data["rows"] if CLUSTER_RE.search(r["stem"]) and not r["name"].startswith("test_")]
    dead = [r for r in cluster if r["tier"] == "DEAD"]
    semi = [r for r in cluster if r["tier"] == "SEMI"]
    print(f"全仓 {data['files']} 个脚本；截图簇生产件 {len(cluster)}")
    print(f"DEAD(≤1) {len(dead)} 个 / {sum(r['loc'] for r in dead)} 行；"
          f"SEMI(2–5) {len(semi)} 个 / {sum(r['loc'] for r in semi)} 行")
    print(f"合计可删候选：{len(dead) + len(semi)} 个 / {sum(r['loc'] for r in dead + semi)} 行"
          f"（占生产截图代码 {sum(r['loc'] for r in dead + semi) / max(1, sum(r['loc'] for r in cluster)):.0%}）")
    living = liveness([r for r in cluster if r["tier"] == "DEAD"], days=60) if "--docs" in a else []
    if living:
        retire = [r for r in living if r["retire"] == "RETIRE"]
        keep = [r for r in living if r["retire"] == "KEEP"]
        print(f"死亡证明（四道证据 + 60 天新鲜度）：可退休 {len(retire)} 个 / "
              f"{sum(r['loc'] for r in retire)} 行；证据不足 {len(keep)} 个 / "
              f"{sum(r['loc'] for r in keep)} 行")
        data["retire"] = retire
        data["keep"] = keep
        if retire:
            for r in retire:
                print(f"  RETIRE {r['name']} ({r['loc']} 行)")
    print("\n引用数  行数  docs  脚本")
    for r in (dead + semi)[:30]:
        print(f"{r['inbound']:>4}  {r['loc']:>6}  {r['docs']:>4}  {r['name']}")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    write_json(REPORT, data, indent=1)
    print(f"\n→ {REPORT}")
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
