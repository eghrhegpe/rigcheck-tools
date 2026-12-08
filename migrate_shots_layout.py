# -*- coding: utf-8 -*-
"""把旧出图根收敛到 reports/shots/<asset>/；默认 dry-run，--apply 才移动并留兼容软链。"""
import argparse, os, shutil
from pathlib import Path

REPORTS = Path(__file__).resolve().parent / "reports"
DEST_ROOT = REPORTS / "shots"


def candidates(reports=None, dest=None):
    reports = Path(reports or REPORTS)
    dest = Path(dest or DEST_ROOT)
    out = []
    vp = reports / "visual_proof"
    if vp.is_dir():
        out += [(d, dest / d.name) for d in sorted(vp.iterdir()) if d.is_dir()]
    for d in sorted(reports.glob("shots_*")):
        if d.is_dir():
            out.append((d, dest / d.name[len("shots_"):]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="reports 根，默认 _rigcheck/reports")
    ap.add_argument("--dest", default="", help="目标根，默认 <root>/shots")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    reports = Path(a.root) if a.root else REPORTS
    dest = Path(a.dest) if a.dest else reports / "shots"
    dest.mkdir(parents=True, exist_ok=True)
    moved = skipped = 0
    for src, dst in candidates(reports, dest):
        if dst.exists() or dst.is_symlink():
            print(f"SKIP 已存在 {dst}")
            skipped += 1
            continue
        print(f"{'MOVE' if a.apply else 'DRY '} {src} -> {dst}")
        if a.apply:
            shutil.move(str(src), str(dst))
            os.symlink(os.path.relpath(dst, src.parent), src)
            moved += 1
    total = len(candidates(reports, dest))
    print(f"{'moved' if a.apply else 'dry-run'}: {moved if a.apply else total - skipped} / skipped {skipped}")


if __name__ == "__main__":
    main()
