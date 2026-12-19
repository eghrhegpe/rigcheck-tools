# -*- coding: utf-8 -*-
"""目录归属 dry-run：给出建议 + 理由；不移动文件。

target:
  asset              真实四视图资产
  asset_pending_left 真实资产但缺 left，需补渲或明确降级
  fixture            合成反例/受控测试资产
  analysis           对比稿/叠图稿
  legacy             单图/历史产物
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
import argparse, csv, json
from pathlib import Path
import paths
from view import view_contract as VC

TEST_PREFIXES = ("bound_", "inject_", "stress_", "gap_", "pose_std_", "shoulder45_",
                 "pose_w_", "healthy_", "contact_", "manifest_", "test_", "trial_",
                 "group_color_")
REAL_PREFIXES = ("congyu_", "fangnai_", "koharu_", "lian_", "luhua_", "matsuri_", "朝武芳乃")


def views(d):
    out = set()
    for p in d.glob("*.png"):
        v = VC.normalize_view(p.stem.rsplit("_", 1)[-1])
        if v in VC.CANONICAL:
            out.add(v)
    return out


def suggest(name, vs):
    if name.startswith(("viewcompare_", "views_", "overlay_")):
        return "analysis", "对比/叠图前缀"
    if name.startswith(TEST_PREFIXES):
        return "fixture", "受控测试前缀"
    if name.startswith(REAL_PREFIXES):
        if all(v in vs for v in ("front", "left", "right", "back")):
            return "asset", "真实资产且四视图齐全"
        return "asset_pending_left", "真实资产但四视图不全"
    if all(v in vs for v in ("front", "left", "right", "back")):
        return "asset", "四视图齐全，待人工确认是否测试稿"
    return "legacy", "无四视图或历史产物"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(paths.SHOTS))
    ap.add_argument("--csv", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    root = Path(a.root)
    rows = []
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        vs = views(d)
        target, reason = suggest(d.name, vs)
        rows.append({"name": d.name, "views": ",".join(sorted(vs)),
                     "target": target, "reason": reason})
    counts = {}
    for r in rows:
        counts[r["target"]] = counts.get(r["target"], 0) + 1
    data = {"counts": counts, "rows": rows}
    print(json.dumps({"counts": counts}, ensure_ascii=False, indent=1))
    if a.json:
        write_json(Path(a.json), data, indent=1)
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["name", "views", "target", "reason"])
            w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
