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

import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT = HERE / "reports" / "refgraph.json"
CLUSTER_RE = re.compile(
    r"(shot|render|contact_sheet|view_contract|viewer_serve|view_|viewcompare|"
    r"compare|preview|pose|turntable|legend|overlay|frame|bind_views|normalize_views|"
    r"classify_shots|split_shots)", re.I)


def py_files() -> list[Path]:
    return sorted(HERE.glob("*.py"))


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
    print("\n引用数  行数  docs  脚本")
    for r in (dead + semi)[:30]:
        print(f"{r['inbound']:>4}  {r['loc']:>6}  {r['docs']:>4}  {r['name']}")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
