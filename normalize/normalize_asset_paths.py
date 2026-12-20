"""normalize_asset_paths.py — 把存量 asset.json 的绝对路径归一化为仓库相对路径。

一次性修复工具（2026-11-28）：tools/asset/manifest.py 已内建归一化，但此前生成的
asset.json 里 files.blend/glb 锁死了绝对路径，换机器/挪目录即失效（莲交付件丢失同因）。
本脚本只改 files.blend / files.glb（含多服饰 files.outfits.<服装> 同名槽），其余字段
（known_limits / geometry / rig / checks）原样保留，不重跑 Blender、不动闸门读数。
用法：python normalize_asset_paths.py [root]

**同族工具**：`tools/rig/relocate_paths.py`（2026-12-02）是全量口径——`reports/**/*.json` + `*/asset.json`
里任何「整串以仓根开头」的值，且保格式/保行尾/保 mtime（`docs/217`）。本件只治 asset.json 的
`files.*` 两键，deliver 链的历史账（`143`）仍指它，故两者都留。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from paths_hash import REPO_ROOT  # noqa: E402
from proc_io import read_json  # noqa: E402

import os
import sys
from pathlib import Path
from proc_io import write_json  # noqa: E402

# 参数只有三种：位置参数 root、`--dry-run`、`--json <path>`。别用「过滤掉 -- 开头的」
# 来取位置参数——`--json` 的值本身不以 `--` 开头，会被当成 root（实测踩过：
# `--dry-run --json /tmp/x.json` 让 ROOT 变成 /tmp/x.json，然后安静地「改了 0 个账」）。
_argv = list(sys.argv[1:])
JSON_OUT = None
if "--json" in _argv:
    _i = _argv.index("--json")
    JSON_OUT = _argv[_i + 1] if len(_argv) > _i + 1 else "normalize_asset_paths.json"
    del _argv[_i:_i + 2]
DRY_RUN = "--dry-run" in _argv
_argv = [a for a in _argv if not a.startswith("--") and a != "--dry-run"]
ROOT = Path(_argv[0]).resolve() if _argv else REPO_ROOT
_REPO = os.path.normcase(str(ROOT))


def _norm(p: str) -> str:
    """仓库内 → 相对仓库根 + 正斜杠（保留原始大小写）；仓库外原样。

    R11-F4：旧版 normcase 求相对路径，Windows 上会把整条路径小写化——Linux 侧
    大小写敏感时解不开；返回也仍是反斜杠。现在只把 normcase 用于前缀比较，
    输出保留大小写并统一成 `/`，与 manifest._norm / backup_manifest.sha256 同口径。
    """
    if not p:
        return p
    raw = str(p).replace("\\", "/")
    absp = os.path.abspath(raw if os.path.isabs(raw) else str(ROOT / raw))
    try:
        if os.path.normcase(absp) == _REPO or os.path.normcase(absp).startswith(_REPO + os.sep):
            return os.path.relpath(absp, str(ROOT)).replace(os.sep, "/")
    except ValueError:
        pass
    return p


def main() -> int:
    changed = 0
    entries = []
    for aj in sorted(ROOT.glob("*/asset.json")):
        data = read_json(aj)
        files = dict(data.get("files") or {})   # 保留 blend_mb/glb_mb 等兄弟键
        dirty = False

        def _norm_block(block):
            nonlocal dirty
            for k in ("blend", "glb"):
                v = block.get(k)
                if v:
                    nv = _norm(v)
                    if nv != v:
                        dirty = True
                    block[k] = nv

        _norm_block(files)
        outfits = files.get("outfits")
        if isinstance(outfits, dict):
            for block in outfits.values():
                if isinstance(block, dict):
                    _norm_block(block)
        if not dirty:
            continue
        if not DRY_RUN:
            data["files"] = files
            write_json(aj, data, indent=2, newline=True)
        changed += 1
        entries.append({"asset_json": str(aj.relative_to(ROOT)), "dry_run": DRY_RUN,
                        "slots": ["files.blend", "files.glb"], "applied": not DRY_RUN})
        print(f"[{'预演' if DRY_RUN else '改'}] {aj.relative_to(ROOT)}: "
              f"files.blend/glb（含 outfits.*）→ 相对路径（正斜杠）")
    print(f"完成，共{'会' if DRY_RUN else ''}改 {changed} 个 asset.json。"
          + ("（--dry-run 未落盘）" if DRY_RUN else ""))
    if JSON_OUT:
        from rigcheck_util import emit_json
        emit_json({"dry_run": DRY_RUN, "root": str(ROOT), "changed": changed,
                   "entries": entries}, JSON_OUT, echo=False)
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    raise SystemExit(main())
