# -*- coding: utf-8 -*-
"""把旧出图根收敛到 reports/shots/<asset>/；默认 dry-run，--apply 才移动并留兼容软链。"""
import argparse, os, shutil
from pathlib import Path

REPORTS = Path(__file__).resolve().parent / "reports"
DEST_ROOT = REPORTS / "shots"


def candidates():
    out = []
    vp = REPORTS / "visual_proof"
    if vp.is_dir():
        out += [(d, DEST_ROOT / d.name) for d in sorted(vp.iterdir()) if d.is_dir()]
    for d in sorted(REPORTS.glob("shots_*")):
        if d.is_dir():
            out.append((d, DEST_ROOT / d.name[len("shots_"):]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    DEST_ROOT.mkdir(parents=True, exist_ok=True)
    moved = skipped = 0
    for src, dst in candidates():
        if dst.exists() or dst.is_symlink():
            print(f"SKIP 已存在 {dst}")
            skipped += 1
            continue
        print(f"{'MOVE' if a.apply else 'DRY '} {src} -> {dst}")
        if a.apply:
            shutil.move(str(src), str(dst))
            os.symlink(os.path.relpath(dst, src.parent), src)
            moved += 1
    print(f"{'moved' if a.apply else 'dry-run'}: {moved if a.apply else len(candidates()) - skipped} / skipped {skipped}")


if __name__ == "__main__":
    main()
