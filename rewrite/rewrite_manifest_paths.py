# -*- coding: utf-8 -*-
"""修正 shot_manifest.json 里的旧 visual_proof 路径；默认 dry-run。"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402
import argparse, json
from pathlib import Path

import paths
from paths_hash import LEGACY_VISUAL_PROOF_REL, LOGICAL_TOOL_PREFIX_SLASH, REPORTS_SHOTS_REL  # noqa: E402
ROOT = paths.HERE
REPORTS = paths.REPORTS


def _map(s, shots_root):
    if LEGACY_VISUAL_PROOF_REL not in s:
        return s, True
    if s.startswith(LOGICAL_TOOL_PREFIX_SLASH):
        new = s[len(LOGICAL_TOOL_PREFIX_SLASH):].replace(LEGACY_VISUAL_PROOF_REL, REPORTS_SHOTS_REL)
    else:
        new = s.replace(LEGACY_VISUAL_PROOF_REL, REPORTS_SHOTS_REL)
    return new, Path(new).exists()


def walk(obj, shots_root, missing):
    if isinstance(obj, dict):
        return {k: walk(v, shots_root, missing) for k, v in obj.items()}
    if isinstance(obj, list):
        return [walk(v, shots_root, missing) for v in obj]
    if isinstance(obj, str) and LEGACY_VISUAL_PROOF_REL in obj:
        new, ok = _map(obj, shots_root)
        if not ok:
            missing.append((obj, new))
        return new
    return obj


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root) if a.root else REPORTS / "shots"
    changed = planned = 0
    missing = []
    for p in sorted(root.glob("**/shot_manifest.json")):
        doc = read_json(p)
        new = walk(doc, root, missing)
        if new != doc:
            print(f"{'WRITE' if a.apply else 'DRY  '} {p}")
            planned += 1
            if a.apply:
                write_json(p, new, indent=1)
                changed += 1
    for old, new in missing:
        print(f"MISSING {old} -> {new}")
    print(f"{'rewritten' if a.apply else 'dry-run'}: {changed if a.apply else planned} / missing {len(missing)}")
    return 2 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
