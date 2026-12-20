# -*- coding: utf-8 -*-
"""把受控基线里旧的 visual_proof 绝对路径改写为 reports/shots 新树。

默认 dry-run；--apply 才写。只改 shots_dir，不碰边缘/面积等测量数据。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402
import argparse, json
from pathlib import Path

import paths
ROOT = paths.HERE
BASE = ROOT / "baselines/c2/baseline_edges.json"


def rewrite(doc, shots_root=None):
    rows = []
    for a, vs in (doc.get("assets") or {}).items():
        for v, envs in vs.items():
            for h, e in envs.items():
                sd = e.get("shots_dir") or ""
                if "/reports/visual_proof/" in sd:
                    old = sd
                    name = Path(sd).name
                    new = str(Path(shots_root or paths.SHOTS) / name)
                    if Path(new).is_dir():
                        try:
                            from rigcheck_util import repo_rel
                            stored = str(repo_rel(new))
                        except Exception:
                            stored = new
                        e["shots_dir"] = stored
                        rows.append((a, v, h, old, stored))
                    else:
                        rows.append((a, v, h, old, "TARGET_MISSING:" + new))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(BASE))
    ap.add_argument("--shots-root", default="", help="目标 shots 根，测试用")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    p = Path(args.file)
    doc = read_json(p)
    rows = rewrite(doc, args.shots_root or None)
    ok = [r for r in rows if not r[4].startswith("TARGET_MISSING:")]
    missing = [r for r in rows if r[4].startswith("TARGET_MISSING:")]
    for asset, v, h, old, new in rows:
        print(f"{'WRITE' if args.apply else 'DRY  '} {asset}/{v}/{h}: {old} -> {new}")
    if args.apply:
        if missing:
            print(f"拒绝写入：{len(missing)} 个目标不存在")
            return 2
        write_json(p, doc, indent=1, newline=True)
        print(f"rewritten {len(ok)} / missing {len(missing)}")
    else:
        print(f"dry-run: {len(ok)} / missing {len(missing)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
