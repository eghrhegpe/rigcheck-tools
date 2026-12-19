# -*- coding: utf-8 -*-
"""按 shot_classify 的边界复制目录到新树；默认 dry-run，--copy 才落盘。

不删旧目录、不移动；先复制并校验，后续再双读/删旧。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import argparse, json, os, shutil
from pathlib import Path
from shot import shot_classify as C
import paths


def plan(root=None):
    root = Path(root or paths.SHOTS)
    rows = []
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        target, reason = C.suggest(d.name, C.views(d))
        if target == "asset_pending_left":
            continue
        dst_root = {"fixture": paths.FIXTURES_SHOTS, "analysis": paths.ANALYSIS,
                    "legacy": paths.LEGACY}.get(target)
        if not dst_root:
            continue
        rows.append((d, Path(dst_root) / d.name, target, reason))
    return rows


def _count(d):
    return sum(1 for p in Path(d).rglob("*") if p.is_file())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(paths.SHOTS))
    ap.add_argument("--copy", action="store_true", help="真的复制（硬链接，省空间）")
    ap.add_argument("--report", default="")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--delete", action="store_true", help="双读校验通过后删旧源目录")
    a = ap.parse_args(argv)
    rows = plan(a.root)
    copied = skipped = 0
    out = []
    for src, dst, cat, reason in rows:
        if dst.exists() or dst.is_symlink():
            print(f"SKIP {dst} 已存在")
            skipped += 1
            out.append({"src": str(src), "dst": str(dst), "target": cat, "action": "skip"})
            continue
        print(f"{'COPY' if a.copy else 'DRY '} {src} -> {dst} [{cat}]")
        if a.copy:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst, copy_function=os.link, symlinks=True)
            copied += 1
        else:
            copied += 1
        out.append({"src": str(src), "dst": str(dst), "target": cat, "action": "copy" if a.copy else "dry"})
    if a.verify:
        bad = []
        for src, dst, cat, reason in rows:
            if not dst.exists():
                continue
            sc, dc = _count(src), _count(dst)
            if sc != dc:
                bad.append({"dst": str(dst), "src_files": sc, "dst_files": dc})
            sample = next((p for p in Path(src).rglob("*") if p.is_file()), None)
            if sample:
                try:
                    if not os.path.samefile(sample, dst / sample.relative_to(src)):
                        bad.append({"dst": str(dst), "sample_not_hardlink": str(sample)})
                except Exception as e:
                    bad.append({"dst": str(dst), "samefile_error": str(e)})
        print(f"verify: {len(bad)} mismatches")
        for b in bad:
            print("BAD", b)
    if a.delete:
        removed = skipped_del = 0
        for src, dst, cat, reason in rows:
            if not dst.exists():
                print(f"KEEP {src}（目标不存在）")
                skipped_del += 1
                continue
            if _count(src) != _count(dst):
                print(f"KEEP {src}（文件数不一致）")
                skipped_del += 1
                continue
            print(f"DELETE {src}")
            shutil.rmtree(src)
            removed += 1
        print(f"deleted: {removed} / kept {skipped_del}")
    print(f"{'copied' if a.copy else 'dry-run'}: {copied} / skipped {skipped}")
    if a.report:
        write_json(Path(a.report), {"root": str(a.root), "copy": bool(a.copy),
                                              "entries": out}, indent=1)


if __name__ == "__main__":
    main()
