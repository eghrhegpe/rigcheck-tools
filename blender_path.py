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
from pathlib import Path

_ENV = ("RIGCHECK_BLENDER", "BLENDER_EXE")
_ROOTS = (Path(r"C:\Program Files\Blender Foundation"),
          Path(r"C:\Program Files\Blender"))


def try_find():
    """找到返回路径，找不到返回 None（给「环境缺失要降级成 SKIP」的调用方）。"""
    for key in _ENV:
        v = os.environ.get(key)
        if v and Path(v).exists():
            return str(v)
    cands = []
    for root in _ROOTS:
        if root.exists():
            cands += sorted(root.glob("Blender */blender.exe"), reverse=True)
    return str(cands[0]) if cands else None


def find() -> str:
    """找到返回路径，找不到直接 SystemExit（给出可操作的报错）。"""
    p = try_find()
    if not p:
        raise SystemExit("找不到 blender.exe，先设环境变量 RIGCHECK_BLENDER（或 BLENDER_EXE）")
    return p


if __name__ == "__main__":
    print(try_find() or "")