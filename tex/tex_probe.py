"""tex_probe.py — blend 里的贴图还在不在（不判断好不好，只判断「有没有」）

    blender -b x.blend -P tex_probe.py -- [--json out.json]

为什么有（2026-12-06，docs/808）：
    `relink --write` 会从 .blend 重导 GLB。但 blend 里的贴图可能是
    ① 打包在 blend 内（packed=True）→ 导得出来；
    ② 只有外部路径、文件已不在 → `image.size == (0,0)` → 导出来是白模。
    实测丛雨 packed 2048×2048 可用，芳乃 / 芦花 引用的 jpg 全仓不存在、未打包。
    所以重导之前必须先问这一句，否则会把白模 GLB 写进交付账，比缺 GLB 更坏。

判据（故意很松）：packed 或 size>0 就算在；都不满足就是 MISSING。
退出码：全在 0 / 有 MISSING 2（拒绝当交付源）。
"""
from __future__ import annotations

import json
import os
import sys

import bpy

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

SKIP_NAMES = {"Render Result", "Viewer Node", "Render Result.001"}


def main() -> int:
    ensure_utf8_stdio()
    argv = _argv()
    out = None
    if "--json" in argv:
        i = argv.index("--json")
        if i + 1 < len(argv):
            out = argv[i + 1]

    rows, missing = [], []
    for img in bpy.data.images:
        if img.name in SKIP_NAMES:
            continue
        w, h = (img.size[0], img.size[1]) if img.size else (0, 0)
        packed = bool(img.packed_file)
        ok = packed or (w > 0 and h > 0)
        row = {
            "name": img.name,
            "w": int(w),
            "h": int(h),
            "packed": packed,
            "filepath": img.filepath or "",
            "ok": ok,
        }
        rows.append(row)
        print(f"TEX {img.name} {w}x{h} packed={packed} {'OK' if ok else 'MISSING'}"
              f"  {os.path.basename(img.filepath or '')}")
        if not ok:
            missing.append(img.name)

    print(f"TEX_SUMMARY images={len(rows)} missing={len(missing)}")
    if out:
        write_json(out, {"images": rows, "missing": missing}, indent=1)
        print(f"report → {out}")
    return 0 if not missing else 2


if __name__ == "__main__":
    sys.exit(main())
