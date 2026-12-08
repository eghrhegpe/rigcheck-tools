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
    sc = dict(selfcheck or {})
    sc.setdefault("asset", d.name)
    sc.setdefault("view_order", order)
    sc.setdefault("generated", gen)
    checks = {c.get("id"): c.get("level") for c in (sc.get("checks") or [])
              if isinstance(c, dict) and c.get("id")}
    sc_views = sc.get("views") if isinstance(sc.get("views"), dict) else {}
    vrt_path = Path(vrt) if vrt else (d / "vrt")
    vrt_entries = {}
    vrt_index = vrt_path / "vrt_index.json"
    if vrt_index.exists():
        try:
            vdoc = json.loads(vrt_index.read_text(encoding="utf-8"))
            vrt_entries = {e.get("view"): e for e in vdoc.get("entries", [])
                           if isinstance(e, dict) and e.get("view")}
        except (OSError, ValueError):
            vrt_entries = {}
    view_evidence = {}
    for v in order:
        sv = sc_views.get(v) if isinstance(sc_views.get(v), dict) else {}
        view_evidence[v] = {
            "view": v,
            "path": views[v],
            "size": sv.get("size") or [size, size],
            "bbox": sv.get("bbox"),
            "fg_px": sv.get("fg_px"),
            "fg_frac": sv.get("fg_frac"),
            "ncomp": sv.get("ncomp"),
            "checks": checks,
            "vrt": vrt_entries.get(v),
        }
    return {
        "schema": "shot_manifest/v1",
        "evidence_schema": "view_evidence/v1",
        "asset": d.name,
        "asset_stem": asset_stem,
        "generated": gen,
        "size": size,
        "views": {v: views[v] for v in order},
        "view_order": order,
        "pose": pose or {},
        "selfcheck": sc,
        "selfcheck_path": str(d / "selfcheck.json") if (d / "selfcheck.json").exists() else None,
        "render_manifest": render_manifest or {},
        "contact_sheet": str(contact_sheet) if contact_sheet else (
            str(d / "contact_sheet.png") if (d / "contact_sheet.png").exists() else None),
        "color_report": str(color_report) if color_report else (
            str(d / "palette_panel.png") if (d / "palette_panel.png").exists() else None),
        "vrt": str(vrt) if vrt else (str(d / "vrt") if (d / "vrt").is_dir() else None),
        "vrt_index": str(vrt_path / "vrt_index.json") if vrt_index.exists() else None,
        "view_evidence": view_evidence,
        "check_verdict": sc.get("verdict"),
        "qa_verdict": sc.get("qa_verdict"),
        "status": status,
        "legacy": bool(legacy),
        "source": "backfill_shot_manifest" if legacy else "run.py shots",
    }


def write(path, doc):
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
