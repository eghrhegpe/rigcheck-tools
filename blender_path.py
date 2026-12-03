"""blender_path.py — Blender 可执行文件的**唯一**发现逻辑。

R9-F4 之前曾有两条互不相认的路径（下列是历史，不是现状）：
  run.py / facing / ref_overlay / viewer_serve 用 `RIGCHECK_BLENDER` + glob 版本目录；
  flowcheck.py 用 `BLENDER_EXE` + 硬编码 `Blender 5.2`。
换 Blender 版本时 flowcheck 会静默找不到（uv_island_count 返回 None → 该行判过）。

这里统一：`RIGCHECK_BLENDER` → 兼容旧 `BLENDER_EXE` → glob 版本目录取最新。

迁移状态（2026-11-29，R9-F4 收尾）：
  run.py / flowcheck.py / facing.py / ref_overlay.py / e1_gate.py / viewer_serve.py
  已全部改调 try_find()，旁路 0（toollint 规则 2 已上机器闸，出现 Blender 安装路径即红）。
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

_ENV = ("RIGCHECK_BLENDER", "BLENDER_EXE")
_WIN_ROOTS = (Path(r"C:\Program Files\Blender Foundation"),
              Path(r"C:\Program Files\Blender"))
# 公开分发要跨平台：mac/Linux 常见安装位。有 PATH 优先走 PATH（shutil.which）。
_OTHER = (Path("/Applications/Blender.app/Contents/MacOS/Blender"),
          Path("/usr/bin/blender"),
          Path("/usr/local/bin/blender"),
          Path("/snap/bin/blender"))


def _ver_key(p: Path):
    """'Blender 4.10/blender.exe' → (4, 10)；解析不出数字的排最后（正数升序里用 (-1,) 垫底）。"""
    nums = re.findall(r"\d+", p.parent.name)
    return tuple(int(x) for x in nums) if nums else (-1,)


def try_find():
    """找到返回路径，找不到返回 None（给「环境缺失要降级成 SKIP」的调用方）。"""
    for key in _ENV:
        v = os.environ.get(key)
        if v and Path(v).exists():
            return str(v)
    w = shutil.which("blender") or shutil.which("blender.exe")
    if w:
        return w
    cands = []
    for root in _WIN_ROOTS:
        if root.exists():
            # R38-F60：字典序 reverse 排序在两位数小版本上选错（"4.9" > "4.10"），
            # 装了 4.10 仍拿 4.9。按版本目录名的数字段降序排。
            cands += sorted(root.glob("Blender */blender.exe"),
                            key=_ver_key, reverse=True)
    cands += [p for p in _OTHER if p.exists()]
    return str(cands[0]) if cands else None


def find() -> str:
    """找到返回路径，找不到直接 SystemExit（给出可操作的报错）。"""
    p = try_find()
    if not p:
        raise SystemExit("找不到 blender，先设环境变量 RIGCHECK_BLENDER（或 BLENDER_EXE），或把 blender 放进 PATH")
    return p


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    print(try_find() or "")