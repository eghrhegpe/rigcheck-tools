# -*- coding: utf-8 -*-
"""把旧出图根收敛到 reports/shots/<asset>/；默认 dry-run，--apply 才移动并留兼容软链。"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
import argparse, json, os, shutil
from pathlib import Path
import paths

REPORTS = paths.REPORTS
DEST_ROOT = REPORTS / "shots"


def _real_dirs(path):
    """只收真实目录：已迁移的兼容软链不再重复计入，避免每次跑都报 119 skipped。"""
    if not path.is_dir():
        return []
    return [d for d in sorted(path.iterdir()) if d.is_dir() and not d.is_symlink()]


def candidates(reports=None, dest=None):
    reports = Path(reports or REPORTS)
    dest = Path(dest or DEST_ROOT)
    out = []
    out += [(d, dest / d.name) for d in _real_dirs(reports / "visual_proof")]
    for d in _real_dirs(reports):
        if d.name.startswith("shots_"):
            out.append((d, dest / d.name[len("shots_"):]))
    return out


def vrt_candidates(reports=None, dest=None):
    """顶层 reports/vrt/<asset>/ → reports/shots/<asset>/vrt/；只处理已有资产目录。"""
    reports = Path(reports or REPORTS)
    dest = Path(dest or DEST_ROOT)
    out = []
    for d in _real_dirs(reports / "vrt"):
        asset = dest / d.name
        if not asset.is_dir():
            continue
        target = asset / "vrt"
        if target.exists() or target.is_symlink():
            continue
        out.append((d, target))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="reports 根，默认 _rigcheck/reports")
    ap.add_argument("--dest", default="", help="目标根，默认 <root>/shots")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--vrt", action="store_true", help="同时把顶层 reports/vrt/<asset> 收进资产内")
    ap.add_argument("--report", default="", help="可选：把迁移计划/结果写成 JSON")
    a = ap.parse_args(argv)
    reports = Path(a.root) if a.root else REPORTS
    dest = Path(a.dest) if a.dest else reports / "shots"
    dest.mkdir(parents=True, exist_ok=True)
    moved = skipped = 0
    entries = []
    planned = candidates(reports, dest) + (vrt_candidates(reports, dest) if a.vrt else [])
    for src, dst in planned:
        if dst.exists() or dst.is_symlink():
            print(f"SKIP 已存在 {dst}")
            skipped += 1
            entries.append({"src": str(src), "dst": str(dst), "action": "skip"})
            continue
        print(f"{'MOVE' if a.apply else 'DRY '} {src} -> {dst}")
        if a.apply:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            os.symlink(os.path.relpath(dst, src.parent), src)
            moved += 1
            entries.append({"src": str(src), "dst": str(dst), "action": "move"})
        else:
            entries.append({"src": str(src), "dst": str(dst), "action": "dry"})
    total = len(planned)
    msg = f"{'moved' if a.apply else 'dry-run'}: {moved if a.apply else total - skipped} / skipped {skipped}"
    print(msg)
    if a.report:
        write_json(Path(a.report), {"mode": "apply" if a.apply else "dry-run",
                                    "vrt": bool(a.vrt), "total": total,
                                    "skipped": skipped, "entries": entries}, indent=1)


if __name__ == "__main__":
    main()
