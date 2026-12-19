# -*- coding: utf-8 -*-
"""diagnostics/probes/bootstrap_assets.py — 给「只有 说明.md、没有 asset.json」的资产补一份只含盘上事实的档。

**为什么**：`ref_audit` 的 N1/N2 只能拿 `refs` 复核「AI 该喂哪张图」，没有 `asset.json`
就无从复核，只能一路软提醒；`status_scan` 也读不到阶段。实测 4 个资产（蕾娜 / 樱花云-所长 /
百可花 / 静羽-心愿）是这种形状——它们停在 S1，没有交付件，所以从没人跑 `deliver` 建过档。

**只写三类可复核的东西，一个数都不编**：
1. `files.stage`：抄各自 `说明.md` 里「当前阶段：S<n>」那行；读不到就不补（宁可缺）。
2. `refs.outfits.<服装>.views`：按盘上实际文件名（front/left/right/back/tpose）建。
3. `refs.outfits.<服装>.character_art`：**只在 权威源立绘/ 恰好 1 张时**登记。
   多张意味着「还没做选择」，脚本替人选就是伪造语义——留给 N1 顶着，等人看图定。

`files.blend/glb` 一律留空：S1 阶段没有交付件，写了指针就是伪造交付。

旧 `素材.json`（`material: true` 那种标记）转成档内 `material/material_reason` 后改名
`.bak-boot`——两者并存会被 `status_scan` 判 `MATERIAL_STALE`。

用法：
    python diagnostics/probes/bootstrap_assets.py D:\\GameDev\\assets-3d-model            # 干跑
    python diagnostics/probes/bootstrap_assets.py D:\\GameDev\\assets-3d-model --write    # 落盘
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import ensure_utf8_stdio, read_json, write_json  # noqa: E402

import json
import re
import shutil
import sys
from pathlib import Path

from core.cli import root_write_parser

from infrastructure.registry import slots
from rigcheck_util import ledger_path, auto_bind_root, asset_dir_candidates

REF = slots.REF
ART = "权威源立绘"
VIEW = "三视图输入源"
STAGE_RE = re.compile(r"当前阶段[:：]\s*(S[\d.]*)")
VIEW_STEMS = ("front", "left", "right", "back", "tpose")


def stage_of(note: Path) -> str | None:
    """`说明.md` 里「当前阶段：S1（…）」→ "S1"；没有这句就 None（不补）。"""
    if not note.is_file():
        return None
    m = STAGE_RE.search(note.read_text(encoding="utf-8", errors="ignore"))
    return m.group(1).rstrip(".") if m else None


def outfit_block(outfit_dir: Path) -> dict:
    block: dict = {}
    vdir = outfit_dir / REF / VIEW
    views = {}
    if vdir.is_dir():
        for p in sorted(vdir.glob("*")):
            if p.is_file() and p.stem in VIEW_STEMS:
                views[p.stem] = f"{outfit_dir.name}/{REF}/{VIEW}/{p.name}"
    if views:
        block["views"] = views
    arts = [p for p in (outfit_dir / REF / ART).glob("*") if p.is_file()]
    if len(arts) == 1:                       # 唯一才登记；多张＝没选，不替人选
        block["character_art"] = f"{outfit_dir.name}/{REF}/{ART}/{arts[0].name}"
    return block


def ledger_target(asset_dir: Path, bind_root: Path | None) -> Path:
    """补档落点（2026-12-03 裁定：状态台账只住成品区）。

    成品区在 → `rigcheck-dist/<资产>/asset.json`（与存量 dist 账同形）；
    没有 dist（老环境/测试沙箱）→ 退回资产目录内，保持旧行为逐位一致。
    """
    if bind_root is not None:
        return Path(bind_root) / Path(asset_dir).name / "asset.json"
    return Path(asset_dir) / "asset.json"


def build(asset_dir: Path, bind_root: Path | None = None) -> dict | None:
    # 存在性走 ledger_path 跨根认：assets 侧删了账、dist 侧还有 → 不重复补档
    if ledger_path(asset_dir, bind_root).exists():
        return None
    stage = stage_of(asset_dir / "说明.md")
    if stage is None:
        return None
    outfits = {}
    for od in sorted(asset_dir.iterdir()):
        if od.is_dir() and (od / REF).is_dir():
            block = outfit_block(od)
            if block:
                outfits[od.name] = block
    if not outfits:
        return None
    data = {"asset": asset_dir.name, "kind": "character",
            "files": {"stage": stage, "archived": {}}, "refs": {"outfits": outfits}}
    mat = asset_dir / "素材.json"
    if mat.is_file():
        try:
            m = read_json(mat)
        except Exception:
            m = {}
        if m.get("material"):
            data["material"] = True
            if m.get("reason"):
                data["material_reason"] = m["reason"]
    return data


def run(root: Path, write: bool) -> int:
    n = 0
    # 账本搬家（2026-12-03）：资产目录可能住在主仓根 / rigcheck-assets / rigcheck-dist，
    # 枚举域走 asset_dir_candidates，按资产名去重；补档落点走 ledger_target（有 dist 进 dist）。
    seen = set()
    for base in asset_dir_candidates(root):
        bind = auto_bind_root(base)
        for ad in sorted(base.iterdir()):
            if not ad.is_dir() or ad.name in seen:
                continue
            seen.add(ad.name)
            data = build(ad, bind)
            if data is None:
                continue
            outfits = data["refs"]["outfits"]
            print(f"补档 {ad.name}: stage {data['files']['stage']}，服装 "
                  + ", ".join(f"{k}(views={sorted(v.get('views', {}))}"
                              + (", art=1" if v.get("character_art") else ", art=未定")
                              + ")" for k, v in outfits.items()))
            n += 1
            if write:
                mat = ad / "素材.json"
                if mat.is_file():
                    shutil.move(str(mat), str(mat.with_suffix(".json.bak-boot")))
                lp = ledger_target(ad, bind)
                lp.parent.mkdir(parents=True, exist_ok=True)
                write_json(lp, data, indent=2, newline=True)
    print(f"{'已补' if write else '待补'} {n} 个资产")
    return 0


def main(argv=None) -> int:
    a = root_write_parser("无 asset.json 资产补档（只写盘上事实）").parse_args(argv)
    return run(Path(a.root), a.write)


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
