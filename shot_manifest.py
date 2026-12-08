# -*- coding: utf-8 -*-
"""shot_manifest.json 唯一构造器：run.py 与 backfill 共用同一 schema。"""
from __future__ import annotations
import json
from datetime import datetime
from pathlib import Path
import view_contract as VC


def build(asset_dir, asset_stem, size, selfcheck, pose, views=None, *,
          contact_sheet=None, color_report=None, vrt=None,
          status=None, legacy=False, render_manifest=None):
    d = Path(asset_dir)
    if views is None:
        views = {v: str(d / f"{asset_stem}_{v}.png") for v in VC.CANONICAL
                 if (d / f"{asset_stem}_{v}.png").exists()}
    views = {VC.normalize_view(k): str(v) for k, v in views.items()}
    order = VC.order(views)
    if status is None:
        status = "verified" if selfcheck and len(views) >= 4 else ("partial" if views else "empty")
    gen = (selfcheck or {}).get("generated") or datetime.fromtimestamp(
        d.stat().st_mtime).isoformat(timespec="seconds")
    return {
        "schema": "shot_manifest/v1",
        "asset": d.name,
        "asset_stem": asset_stem,
        "generated": gen,
        "size": size,
        "views": {v: views[v] for v in order},
        "view_order": order,
        "pose": pose or {},
        "selfcheck": selfcheck or {},
        "selfcheck_path": str(d / "selfcheck.json") if (d / "selfcheck.json").exists() else None,
        "render_manifest": render_manifest or {},
        "contact_sheet": str(contact_sheet) if contact_sheet else (
            str(d / "contact_sheet.png") if (d / "contact_sheet.png").exists() else None),
        "color_report": str(color_report) if color_report else (
            str(d / "palette_panel.png") if (d / "palette_panel.png").exists() else None),
        "vrt": str(vrt) if vrt else (str(d / "vrt") if (d / "vrt").is_dir() else None),
        "status": status,
        "legacy": bool(legacy),
        "source": "backfill_shot_manifest" if legacy else "run.py shots",
    }


def write(path, doc):
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
