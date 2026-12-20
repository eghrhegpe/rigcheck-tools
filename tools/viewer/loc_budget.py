# -*- coding: utf-8 -*-
"""loc_budget.py — 截图簇行数预算账本（T0 的一部分，纯 python，不开 Blender）

    python3 _rigcheck/loc_budget.py freeze     # 冻结当前簇清单（写 configs/shot_cluster.json）
    python3 _rigcheck/loc_budget.py report     # 现算 vs 预算：删了多少 / 新长出来什么
    python3 _rigcheck/loc_budget.py --check    # 超预算 rc=1（CI 用）

口径（2026-12-08 拍板）：只算 .py 物理行；fixture/JSON/YAML 不计入行数预算，
但 fixture 组数单独有上限（默认 350 组）。新增未登记文件不算违规，但会让 rc=3，
逼着人把它写进清单或改名离开簇——「静默长大」才是预算失效的真原因。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402

import json
import re
import sys
from pathlib import Path
from rigcheck_util import ensure_utf8_stdio
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

HERE = TOOL_REPO_ROOT
CONF = HERE / "configs" / "shot_cluster.json"
REPORT = reports_root() / "loc_budget.json"
FIXTURES = HERE / "fixtures" / "shot_golden"

# 簇的识别规则：文件名命中即算截图代码（冻结后以清单为准，规则只用于发现新增）
CLUSTER_RE = re.compile(
    r"(shot|render|contact_sheet|view_contract|viewer_serve|view_|viewcompare|"
    r"compare|preview|pose|turntable|legend|overlay|frame|bind_views|normalize_views|"
    r"shot_classify|split_shots)", re.I)

BUDGET = {"prod": 2400, "test": 700, "fixtures_max": 350}


def loc(p: Path) -> int:
    with open(p, "r", encoding="utf-8", errors="ignore") as f:
        return sum(1 for _ in f)


def in_cluster(p: Path) -> bool:
    return bool(CLUSTER_RE.search(p.stem))


def scan(names=(), root=None) -> dict:
    """簇成员 = 命中 CLUSTER_RE **或** 已登记在清单里（清单即准入，见 2026-12-08 评审）。

    2026-12-20：分类后脚本在子目录；旧写法只 glob 根级，report 恒报「0 文件、删掉 84 个」。
    清单键历史上有裸文件名也有相对路径，这里统一按 basename 对应（当前无同名脚本）。
    """
    here = Path(root or HERE)
    names = {Path(str(n)).name for n in names}
    try:
        import registry
        pool = registry.script_paths(here)
    except Exception:  # noqa: BLE001
        pool = sorted(here.glob("*.py"))
    files = {}
    for p in sorted(pool):
        if not (in_cluster(p) or p.name in names):
            continue
        kind = "test" if p.name.startswith("test_") else "prod"
        files[p.name] = {"kind": kind, "loc": loc(p)}
    return files


def read_conf() -> dict:
    if not CONF.exists():
        print(f"缺 {CONF.name}：先跑 loc_budget.py freeze")
        sys.exit(2)
    return read_json(CONF)


def freeze() -> int:
    files = scan()
    prod = sum(v["loc"] for v in files.values() if v["kind"] == "prod")
    test = sum(v["loc"] for v in files.values() if v["kind"] == "test")
    data = {
        "frozen_at": "2026-12-08",
        "budget": BUDGET,
        "baseline": {"prod": prod, "test": test, "total": prod + test},
        "files": files,
    }
    CONF.parent.mkdir(parents=True, exist_ok=True)
    write_json(CONF, data, indent=1)
    print(f"冻结 {len(files)} 个文件：prod {prod} / test {test} = {prod + test} 行")
    print(f"→ {CONF}")
    return 0


def fixture_groups() -> int:
    if not FIXTURES.exists():
        return 0
    return sum(1 for d in FIXTURES.iterdir() if (d / "case.json").exists())


def summarize_delta(base: dict, now: dict, baseline_total: int) -> dict:
    """当前簇相对基线总行数的净变化拆分（存量改写 / 新增 / 删除基线件），不再把「删了旧件」误写净减。"""
    kept_old = sum(base[n]["loc"] for n in base if n in now)
    kept_now = sum(now[n]["loc"] for n in base if n in now)
    new_loc = sum(v["loc"] for n, v in now.items() if n not in base)
    removed = sum(base[n]["loc"] for n in base if n not in now)
    total = kept_now + new_loc
    return {"total": total, "delta": total - baseline_total,
            "changed_delta": kept_now - kept_old, "new_loc": new_loc, "removed": removed}


def report(check: bool = False) -> int:
    conf = read_conf()
    base = {Path(k).name: v for k, v in conf["files"].items()}
    now = scan(base)
    now = {k: v for k, v in now.items()}
    budget = conf.get("budget", BUDGET)

    gone = [n for n in base if n not in now]
    new = [n for n in now if n not in base]
    changed = [(n, base[n]["loc"], now[n]["loc"]) for n in base if n in now
               and base[n]["loc"] != now[n]["loc"]]

    prod = sum(v["loc"] for v in now.values() if v["kind"] == "prod")
    test = sum(v["loc"] for v in now.values() if v["kind"] == "test")
    total = prod + test
    d = summarize_delta(base, now, conf["baseline"]["total"])
    groups = fixture_groups()

    print(f"簇：{len(now)} 文件  prod {prod} / test {test} = {total} 行"
          f"（基线 {conf['baseline']['total']}，净变化 {d['delta']:+d}："
          f"存量改写 {d['changed_delta']:+d} / 新增 {d['new_loc']:+d} / 删除 {-d['removed']:+d}）")
    print(f"预算：prod ≤{budget['prod']} / test ≤{budget['test']} / fixture ≤{budget['fixtures_max']} 组"
          f"（现 {groups} 组）")
    if gone:
        print(f"删掉 {len(gone)} 个：{', '.join(gone[:12])}{'…' if len(gone) > 12 else ''}")
    if new:
        print(f"⚠ 未登记新增 {len(new)} 个（要么写进清单，要么挪出簇）：")
        for n in new:
            print(f"   +{now[n]['loc']:>5}  {n}")
    if changed:
        print(f"有改动的 {len(changed)} 个：")
        for n, a, b in sorted(changed, key=lambda t: t[2] - t[1])[:12]:
            print(f"   {b - a:+6d}  {n}  ({a}→{b})")

    over = []
    if prod > budget["prod"]:
        over.append(f"prod {prod}>{budget['prod']}")
    if test > budget["test"]:
        over.append(f"test {test}>{budget['test']}")
    if groups > budget["fixtures_max"]:
        over.append(f"fixtures {groups}>{budget['fixtures_max']}")

    write_json(REPORT, {
        "files": len(now), "prod": prod, "test": test, "total": total,
        "baseline": conf["baseline"], "deleted": gone, "new": new,
        "changed": [{"name": n, "from": a, "to": b} for n, a, b in changed],
        "budget": budget, "fixtures": groups, "over": over,
    }, indent=1)

    if check:
        if over:
            print("BUDGET_FAIL " + "；".join(over))
            return 1
        if new:
            print("BUDGET_WARN 未登记新增：预算没超，但清单没跟上")
            return 3
        print("BUDGET_PASS")
    return 0


def main() -> int:
    a = sys.argv[1:]
    if not a:
        return report()
    if a[0] == "freeze":
        return freeze()
    if a[0] == "--check":
        return report(check=True)
    if a[0] == "report":
        return report()
    print(__doc__)
    return 2


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
