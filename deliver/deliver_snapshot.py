# -*- coding: utf-8 -*-
"""deliver_snapshot.py — deliver 链的现状快照（改 deliver 前先钉「现在是什么样」）

    python _rigcheck/deliver_snapshot.py --out _rigcheck/baselines/deliver_snapshot.json
    python _rigcheck/deliver_snapshot.py --check _rigcheck/baselines/deliver_snapshot.json

为什么需要：`deliver --shots` 是**给交付链加副作用**的改动。默认关的路径必须逐位不变，
否则「加了截图」会顺手改掉人家正在用的 asset.json / 四环读数。这里先把现状（12 件
asset.json + reports/legacy 全部交付读数）按 sha 钉住，改完再跑 `--check`：

- 退出码 0 = 零漂移（默认路径没被动过）；
- 退出码 1 = 有文件变了，逐条点名（asset 的 status/bind 变化单独标，因为可能是别路在交付）。

口径：**只认字节哈希**，不解析内容。读数 JSON 的字段语义归 manifest / 探针，这里只回答
「和基线是否同一份」。`mtime` 不入账（重跑 deliver 时 mtime 必变，会把快照变成假红）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import sha256_file as _sha256_file  # noqa: E402  文件摘要唯一实现

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent   # 工具仓根（_rigcheck）
ROOT = REPO.parent                              # 资产库根
SCHEMA = 1


def _asset_row(asset_json: Path) -> dict:
    data = read_json(asset_json)
    checks = data.get("checks") or {}
    return {
        "path": str(asset_json.relative_to(ROOT)).replace("\\", "/"),
        "sha256": _sha256_file(asset_json),
        # 这三项只用于「变了但可能是别路在交付」的人读归因，不参与判等
        "status": data.get("status"),
        "bind": data.get("bind"),
        "checks": sorted(checks) if isinstance(checks, dict) else [],
        "glb_sha": (data.get("files") or {}).get("glb_sha"),
    }


def collect(dist: Path = ROOT / "rigcheck-dist", legacy: Path = ROOT / "reports" / "legacy") -> dict:
    assets = []
    if dist.exists():
        for p in sorted(dist.rglob("asset.json")):
            try:
                assets.append(_asset_row(p))
            except (OSError, ValueError) as e:      # 半截 JSON 也要在快照里可见，不能静默跳过
                assets.append({"path": str(p.relative_to(ROOT)), "error": f"{type(e).__name__}: {e}"})
    legacy_rows = []
    if legacy.exists():
        for p in sorted(legacy.glob("*.json")):
            legacy_rows.append({"name": p.name, "sha256": _sha256_file(p)})
    return {
        "schema": SCHEMA,
        "taken_at": datetime.now().isoformat(timespec="seconds"),
        "dist": str(dist.relative_to(ROOT)).replace("\\", "/"),
        "legacy": str(legacy.relative_to(ROOT)).replace("\\", "/"),
        "assets": assets,
        "legacy_readouts": legacy_rows,
    }


def compare(base: dict, cur: dict) -> tuple[list[str], list[str]]:
    """→ (changed, added_removed)。changed 里把 asset 的 status/bind 变化单独标出来。"""
    changed, moved = [], []
    b_assets = {r["path"]: r for r in base.get("assets", []) if "path" in r}
    c_assets = {r["path"]: r for r in cur.get("assets", []) if "path" in r}
    for path in sorted(set(b_assets) | set(c_assets)):
        b, c = b_assets.get(path), c_assets.get(path)
        if b is None:
            moved.append(f"+ asset.json 新增：{path}")
        elif c is None:
            moved.append(f"- asset.json 消失：{path}")
        elif b.get("sha256") != c.get("sha256"):
            why = []
            if b.get("status") != c.get("status"):
                why.append(f"status {b.get('status')} → {c.get('status')}")
            if b.get("bind") != c.get("bind"):
                why.append(f"bind {b.get('bind')} → {c.get('bind')}")
            if b.get("checks") != c.get("checks"):
                why.append("checks 段增删")
            changed.append(f"{path} 字节变了" + (f"（{'；'.join(why)}）" if why else "（内容变、判词不变）"))
    b_legacy = {r["name"]: r["sha256"] for r in base.get("legacy_readouts", [])}
    c_legacy = {r["name"]: r["sha256"] for r in cur.get("legacy_readouts", [])}
    for name in sorted(set(b_legacy) | set(c_legacy)):
        if name not in b_legacy:
            moved.append(f"+ 读数新增：{name}")
        elif name not in c_legacy:
            moved.append(f"- 读数消失：{name}")
        elif b_legacy[name] != c_legacy[name]:
            changed.append(f"reports/legacy/{name} 字节变了")
    return changed, moved


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="deliver 四环读数现状快照")
    ap.add_argument("--dist", default=str(ROOT / "rigcheck-dist"))
    ap.add_argument("--legacy", default=str(ROOT / "reports" / "legacy"))
    ap.add_argument("--out", default="", help="写基线 JSON（默认 _rigcheck/baselines/deliver_snapshot.json）")
    ap.add_argument("--check", default="", help="对照基线：0=零漂移，1=有变化")
    a = ap.parse_args(argv)
    cur = collect(Path(a.dist), Path(a.legacy))
    if not a.check:
        out = Path(a.out) if a.out else REPO / "baselines" / "deliver_snapshot.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, cur, indent=1)
        print(f"SNAPSHOT {out}：asset {len(cur['assets'])} 件 / 读数 {len(cur['legacy_readouts'])} 份")
        return 0
    base = read_json(Path(a.check))
    changed, moved = compare(base, cur)
    print(f"对照 {a.check}")
    print(f"  当前：asset {len(cur['assets'])} 件 / 读数 {len(cur['legacy_readouts'])} 份")
    for line in moved:
        print(f"  [结构] {line}")
    for line in changed:
        print(f"  [漂移] {line}")
    if not (changed or moved):
        print("SNAPSHOT_IDENTICAL（零漂移）")
        return 0
    print(f"SNAPSHOT_DRIFT（变更 {len(changed)} / 结构 {len(moved)}）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
