# -*- coding: utf-8 -*-
"""给历史 reports/shots/<asset>/ 补 shot_manifest.json；默认 dry-run，--apply 才写。

只做“搬运+标注”，不伪造判词：没有 selfcheck 的目录标 status=legacy，不写 pass/fail。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
import riglib
import argparse, json
from datetime import datetime
from pathlib import Path

import paths
from core import view_contract as VC

REPORTS = paths.REPORTS


def _load(p):
    return riglib.read_json_or(p, {})


def _discover(d: Path):
    views, stems = {}, []
    for p in sorted(d.glob("*.png")):
        if p.stem.endswith("_grid") or p.stem.endswith("_facing"):
            continue
        tail = p.stem.rsplit("_", 1)[-1]
        v = VC.normalize_view(tail)
        if v not in VC.CANONICAL:
            continue
        views.setdefault(v, str(p))
        stems.append(p.stem[: -(len(tail) + 1)])
    stem = max(set(stems), key=stems.count) if stems else d.name
    return VC.order(views), views, stem


def build(d: Path):
    sc = _load(d / "selfcheck.json")
    pose = _load(d / "pose_sidecar.json")
    man = _load(d / "manifest.json")
    views_order, views, stem = _discover(d)
    if not views:
        return None
    size = None
    try:
        from PIL import Image
        with Image.open(views[views_order[0]]) as im:
            size = im.width
    except Exception:
        size = man.get("size")
    status = "verified" if sc and len(views) >= 4 else ("partial" if views else "empty")
    status = "verified" if sc and len(views) >= 4 else ("partial" if views else "empty")
    from shot import shot_manifest as SM
    return SM.build(d, stem, size, sc, pose, views=views, status=status,
                    legacy=True, render_manifest=man)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="reports 根，默认 _rigcheck/reports")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true", help="覆盖已有 shot_manifest.json")
    a = ap.parse_args(argv)
    reports = Path(a.root) if a.root else REPORTS
    root = reports / "shots"
    if not root.is_dir():
        print(f"NO shots root: {root}")
        return 2
    made = planned = skipped = empty = 0
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        out = d / "shot_manifest.json"
        if out.exists() and not a.force:
            skipped += 1
            continue
        doc = build(d)
        if not doc:
            empty += 1
            continue
        print(f"{'WRITE' if a.apply else 'DRY  '} {out} [{doc['status']}] views={len(doc['views'])}")
        if a.apply:
            write_json(out, doc, indent=1)
            made += 1
        else:
            planned += 1
    print(f"{'written' if a.apply else 'dry-run'}: {made if a.apply else planned} / skipped {skipped} / empty {empty}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
