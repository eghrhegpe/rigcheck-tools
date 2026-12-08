# -*- coding: utf-8 -*-
"""目录归属 dry-run：按 paths.classify() 给出建议，不移动文件。"""
import argparse, json
from pathlib import Path
import paths
import view_contract as VC


def has_four(d):
    views = {VC.normalize_view(p.stem.rsplit("_", 1)[-1]) for p in d.glob("*.png")}
    return all(v in views for v in ("front", "left", "right", "back"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(paths.SHOTS))
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    root = Path(a.root)
    rows = []
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        cat = paths.classify(d.name)
        if cat == "asset" and not has_four(d):
            cat = "legacy"
        rows.append({"name": d.name, "target": cat, "four_view": has_four(d)})
    counts = {}
    for r in rows:
        counts[r["target"]] = counts.get(r["target"], 0) + 1
    print(json.dumps({"counts": counts, "rows": rows}, ensure_ascii=False, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps({"counts": counts, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
