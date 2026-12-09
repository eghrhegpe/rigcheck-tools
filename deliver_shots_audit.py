# -*- coding: utf-8 -*-
"""deliver_shots_audit.py — 交付现状图的体检：图、账、交付件三方对得上吗

    python _rigcheck/deliver_shots_audit.py --root rigcheck-dist
    python _rigcheck/deliver_shots_audit.py --root rigcheck-dist --json out.json

为什么需要：`deliver --shots auto` 把图落在 `<件目录>/体检图/交付现状/`，**不在
`reports/shots` 下**，`shot_audit --root` 扫不到——没有这层，那张图就是「没人审的图」。
本工具补的正是这一环，三问：

  1. 有图吗：`contact_sheet.png` 在不在；`deliver_shots.json` 在不在（失败也有账，ok=false）；
  2. 图没被手改过：contact 的 sha256 与账里记的一致；
  3. 血缘对得上：账里的 `source_sha256` = 同件 asset.json 的 `files.glb_sha`，
     且 asset.json 冻结的 `checks.shots.contact_sha256` 与账一致（没冻结 = WARN，不是 FAIL，
     因为老件可能从未重交付过）。

退出码：0 全 PASS/WARN；1 有 FAIL（缺图/被改/血缘不符）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SUB = "体检图/交付现状"


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_json_for(dir_path: Path) -> Path | None:
    """从 `<件目录>/体检图/交付现状` 往上找 `<件目录>/asset.json`。"""
    for parent in [dir_path.parent.parent] + list(dir_path.parent.parent.parents):
        p = parent / "asset.json"
        if p.exists():
            return p
    return None


def check_dir(d: Path) -> dict:
    row = {"dir": str(d), "level": "PASS", "notes": []}
    contact, ledger = d / "contact_sheet.png", d / "deliver_shots.json"
    if not ledger.exists():
        row.update(level="FAIL", notes=["缺 deliver_shots.json（图没有账＝来历不明）"])
        return row
    try:
        with open(ledger, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        row.update(level="FAIL", notes=[f"deliver_shots.json 读不出：{type(e).__name__}"])
        return row
    if not meta.get("ok"):
        row["level"] = "WARN"
        row["notes"].append(f"本轮渲染失败（{meta.get('error') or '无 error 字段'}）——有账无图")
    if not contact.exists():
        row["level"] = "FAIL"
        row["notes"].append("缺 contact_sheet.png")
        return row
    sha_now = _sha(contact)
    if meta.get("contact_sha256") and meta["contact_sha256"] != sha_now:
        row["level"] = "FAIL"
        row["notes"].append("contact sha 与账不符（图被改过或账过期）")
    row["contact_sha256"] = sha_now
    aj = _asset_json_for(d)
    if aj is None:
        row["level"] = "WARN" if row["level"] == "PASS" else row["level"]
        row["notes"].append("找不到同件 asset.json（无法核对血缘）")
        return row
    try:
        with open(aj, encoding="utf-8") as f:
            asset = json.load(f)
    except (OSError, ValueError):
        row["level"] = "WARN" if row["level"] == "PASS" else row["level"]
        row["notes"].append("asset.json 读不出，跳过血缘核对")
        return row
    glb_sha = ((asset.get("files") or {}).get("glb_sha")) or ""
    src_sha = meta.get("source_sha256") or ""
    if glb_sha and src_sha and glb_sha != src_sha:
        row["level"] = "FAIL"
        row["notes"].append("source_sha256 ≠ asset.json files.glb_sha（渲的不是这一版交付件）")
    frozen = (asset.get("checks") or {}).get("shots") or {}
    if not frozen:
        if row["level"] == "PASS":
            row["level"] = "WARN"
        row["notes"].append("asset.json 未冻结 checks.shots（老件未重交付，属预期）")
    elif frozen.get("contact_sha256") and frozen["contact_sha256"] != sha_now:
        row["level"] = "FAIL"
        row["notes"].append("asset.json 冻结的 contact sha 与盘上不符")
    row["asset"] = str(aj)
    return row


def scan(root: Path) -> list[dict]:
    return [check_dir(d) for d in sorted(root.rglob("交付现状")) if d.is_dir()]


def uncovered(root: Path) -> list[str]:
    """有 asset.json 但旁边没有现状图的交付件——「0 处 = OK」不算数，得看分母。"""
    out = []
    for aj in sorted(root.rglob("asset.json")):
        if not (aj.parent / SUB).is_dir():
            out.append(str(aj.parent))
    return out


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="交付现状图体检（图/账/交付件三方）")
    ap.add_argument("--root", default=str(ROOT / "rigcheck-dist"))
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.exists():
        print(f"找不到 {root}")
        return 2
    rows = scan(root)
    miss = uncovered(root)
    total = len(rows) + len(miss)
    print(f"交付现状图：{len(rows)} 处（{root}）")
    print(f"交付件覆盖：{len(rows)}/{total} 件有图" + (f"，缺 {len(miss)} 件（老件未重交付）" if miss else ""))
    for m in miss:
        print(f"  [缺图] {m}")
    bad = 0
    for r in rows:
        if r["level"] == "FAIL":
            bad += 1
        print(f"  [{r['level']}] {r['dir']}")
        for n in r["notes"]:
            print(f"         {n}")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"dirs": rows, "uncovered": miss},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {a.json}")
    print(f"判词：{'FAIL' if bad else 'OK'}（FAIL {bad} / 有图 {len(rows)} / 交付件 {total}）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
