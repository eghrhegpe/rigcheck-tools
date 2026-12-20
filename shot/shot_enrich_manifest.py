# -*- coding: utf-8 -*-
"""shot_enrich_manifest.py — 给已有 shot_manifest 加法补 view_evidence/check_meta。

只补 canonical 字段，保留 status/source/legacy/路径/判词；默认 dry-run，--apply 才写。
    python3 _rigcheck/shot/shot_enrich_manifest.py [--root reports] [--apply] [--force]
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
_ROOT = TOOL_REPO_ROOT
import paths
from shot import shot_manifest as SM


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="reports 根；默认 _rigcheck/reports")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true", help="已含 view_evidence 也重写")
    ap.add_argument("--asset", action="append", default=[], help="只处理指定资产，可重复")
    a = ap.parse_args(argv)
    reports = Path(a.root) if a.root else paths.REPORTS
    root = reports / "shots"
    if not root.is_dir():
        print("NO shots root: %s" % root)
        return 2
    changed = skipped = empty = 0
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        if a.asset and d.name not in a.asset:
            continue
        p = d / "shot_manifest.json"
        if not p.exists():
            empty += 1
            continue
        try:
            old = read_json(p)
        except (OSError, ValueError) as e:
            print("BAD   %s %s" % (p, e))
            continue
        new = SM.enrich(old)
        if not a.force and new == old:
            skipped += 1
            continue
        changed += 1
        print("%s %s views=%d evidence=%d" % (
            "WRITE" if a.apply else "DRY  ", p,
            len(new.get("views") or {}), len(new.get("view_evidence") or {})))
        if a.apply:
            write_json(p, new, indent=1)
    print("%s: %d / skipped %d / no manifest %d" % (
        "written" if a.apply else "dry-run", changed, skipped, empty))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
