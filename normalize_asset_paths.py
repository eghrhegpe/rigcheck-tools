"""normalize_asset_paths.py — 把存量 asset.json 的绝对路径归一化为仓库相对路径。

一次性修复工具（2026-11-28）：manifest.py 已内建归一化，但此前生成的
asset.json 里 files.blend/glb 锁死了绝对路径，换机器/挪目录即失效（莲交付件丢失同因）。
本脚本只改 files.blend / files.glb，其余字段（known_limits / geometry / rig / checks）
原样保留，不重跑 Blender、不动闸门读数。用法：python normalize_asset_paths.py [root]
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
_REPO = os.path.normcase(str(ROOT))


def _norm(p: str) -> str:
    if not p:
        return p
    norm = os.path.normcase(os.path.abspath(str(ROOT / p) if not os.path.isabs(p) else p))
    try:
        if norm == _REPO or norm.startswith(_REPO + os.sep):
            return os.path.relpath(norm, _REPO)
    except ValueError:
        pass
    return p


def main() -> int:
    changed = 0
    for aj in sorted(ROOT.glob("*/asset.json")):
        with open(aj, encoding="utf-8") as f:
            data = json.load(f)
        files = data.get("files") or {}
        new_files = {}
        dirty = False
        for k in ("blend", "glb"):
            v = files.get(k)
            if v:
                nv = _norm(v)
                if nv != v:
                    dirty = True
                new_files[k] = nv
            else:
                new_files[k] = v
        if not dirty:
            continue
        data["files"] = new_files
        with open(aj, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        changed += 1
        print(f"[改] {aj.relative_to(ROOT)}: files.blend/glb → 相对路径")
    print(f"完成，共改 {changed} 个 asset.json。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
