# -*- coding: utf-8 -*-
"""shot_manifest.json 唯一构造器：run.py 与 backfill 共用同一 schema。"""
from __future__ import annotations
import json
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
from datetime import datetime
from pathlib import Path
import view_contract as VC
from schema_constants import SHOT_MANIFEST_SCHEMA, VIEW_EVIDENCE_SCHEMA


def _checks(sc):
    checks = {c.get("id"): c.get("level") for c in (sc.get("checks") or [])
              if isinstance(c, dict) and c.get("id")}
    meta = {}
    for c in (sc.get("checks") or []):
        if not isinstance(c, dict) or not c.get("id"):
            continue
        m = {"level": c.get("level")}
        for k in ("cause", "summary"):
            if c.get(k):
                m[k] = c[k]
        vals = c.get("values") if isinstance(c.get("values"), dict) else {}
        for k in ("edge_verdict", "edge_reason", "edge_flagged_views"):
            if vals.get(k) is not None:
                m[k] = vals[k]
        meta[c["id"]] = m
    return checks, meta


_SELFCHECK_SUMMARY_KEYS = (
    "schema", "asset", "view_order", "generated", "status", "verdict",
    "qa_verdict", "overall", "gate", "n_fail", "n_untested", "n_na",
    "digest", "tool_rev",
)


def _selfcheck_summary(sc):
    """manifest 内只存摘要；完整 checks/views 走 selfcheck_path，不复制第二份。"""
    sc = sc if isinstance(sc, dict) else {}
    return {k: sc[k] for k in _SELFCHECK_SUMMARY_KEYS if k in sc}


def _full_selfcheck(doc):
    """读完整 selfcheck：嵌入块优先，摘要块则回退到 selfcheck_path。"""
    sc = doc.get("selfcheck") if isinstance(doc, dict) else {}
    if isinstance(sc, dict) and (sc.get("checks") or sc.get("views")):
        return sc
    path = doc.get("selfcheck_path") if isinstance(doc, dict) else None
    if path:
        try:
            ext = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(ext, dict):
                return ext
        except (OSError, ValueError):
            pass
    return sc if isinstance(sc, dict) else {}


def _vrt_summary(entry):
    """view_evidence 只留 VRT 判词和最大边缘偏差；路径在 vrt_index。"""
    if not isinstance(entry, dict):
        return None
    return {k: entry[k] for k in ("view", "verdict", "max_edge_dev_px")
            if k in entry}


def _make_view_evidence(views, order, selfcheck, size, vrt_entries=None,
                        include_checks=False):
    """view 级几何/VR；checks 默认只在 manifest 顶层存一份。

    include_checks=True 只给旧 manifest 的兼容回退用：旧文档没有 view_evidence
    时，调用方拿不到顶层 checks，只能在重建出的 view 里带上。
    """
    sc = selfcheck or {}
    checks, check_meta = _checks(sc)
    sc_views = sc.get("views") if isinstance(sc.get("views"), dict) else {}
    out = {}
    for v in order:
        sv = sc_views.get(v) if isinstance(sc_views.get(v), dict) else {}
        rec = {
            "view": v, "path": views[v],
            "size": sv.get("size") or [size, size],
            "bbox": sv.get("bbox"), "fg_px": sv.get("fg_px"),
            "fg_frac": sv.get("fg_frac"), "ncomp": sv.get("ncomp"),
            "vrt": _vrt_summary((vrt_entries or {}).get(v)),
        }
        if include_checks:
            rec["checks"] = checks
            rec["check_meta"] = check_meta
        out[v] = rec
    return out


def _vrt_entries(vrt_index):
    try:
        doc = json.loads(Path(vrt_index).read_text(encoding="utf-8"))
        return {e.get("view"): e for e in doc.get("entries", [])
                if isinstance(e, dict) and e.get("view")}
    except (OSError, ValueError, TypeError):
        return {}


def evidence_views(doc):
    """读 canonical view_evidence；旧 manifest 回退到 views + selfcheck.checks。

    回退路径给 view 带 checks，因为没有顶层 checks 可引用；新 build 不再带。
    """
    ve = doc.get("view_evidence") if isinstance(doc, dict) else None
    if isinstance(ve, dict) and ve:
        return ve
    views = doc.get("views") if isinstance(doc.get("views"), dict) else {}
    order = doc.get("view_order") or VC.order(views)
    sc = _full_selfcheck(doc)
    vrt_entries = _vrt_entries(doc.get("vrt_index")) if doc.get("vrt_index") else {}
    return _make_view_evidence(views, order, sc, doc.get("size"), vrt_entries,
                               include_checks=True)


def enrich(doc):
    """给旧 shot_manifest 补 canonical 字段；保留原有 status/source/路径，不伪造判词。

    v2 归一：checks/check_meta 从每个 view 副本收归顶层；旧 v1 的副本在这里剥离，
    所以 `enrich` 也可作为一次性的兼容迁移。
    """
    out = dict(doc or {})
    out["schema"] = SHOT_MANIFEST_SCHEMA
    out["evidence_schema"] = VIEW_EVIDENCE_SCHEMA
    out["selfcheck"] = _full_selfcheck(out)
    if not isinstance(out.get("view_evidence"), dict) or not out["view_evidence"]:
        out["view_evidence"] = evidence_views(out)
    sc = dict(out.get("selfcheck") or {})
    if out.get("asset"):
        sc.setdefault("asset", out["asset"])
    if out.get("view_order"):
        sc.setdefault("view_order", out["view_order"])
    if out.get("generated"):
        sc.setdefault("generated", out["generated"])
    if not isinstance(out.get("check_meta"), dict) or not out["check_meta"]:
        out["check_meta"] = _checks(sc)[1]
    if not isinstance(out.get("checks"), dict) or not out["checks"]:
        out["checks"] = _checks(sc)[0]
    for rec in (out.get("view_evidence") or {}).values():
        if isinstance(rec, dict):
            rec.pop("checks", None)
            rec.pop("check_meta", None)
            if isinstance(rec.get("vrt"), dict) and "verdict" in rec["vrt"]:
                rec["vrt"] = _vrt_summary(rec["vrt"])
    out["selfcheck"] = _selfcheck_summary(sc)
    if not out.get("check_verdict") and sc.get("verdict"):
        out["check_verdict"] = sc.get("verdict")
    if not out.get("qa_verdict") and sc.get("qa_verdict"):
        out["qa_verdict"] = sc.get("qa_verdict")
    if not out.get("vrt_index") and out.get("vrt"):
        ip = Path(out["vrt"]) / "vrt_index.json"
        if ip.exists():
            out["vrt_index"] = str(ip)
    return out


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
    checks, check_meta = _checks(sc)
    vrt_path = Path(vrt) if vrt else (d / "vrt")
    vrt_entries = {}
    vrt_index = vrt_path / "vrt_index.json"
    if vrt_index.exists():
        try:
            vdoc = read_json(vrt_index)
            vrt_entries = {e.get("view"): e for e in vdoc.get("entries", [])
                           if isinstance(e, dict) and e.get("view")}
        except (OSError, ValueError):
            vrt_entries = {}
    view_evidence = _make_view_evidence(views, order, sc, size, vrt_entries)
    return {
        "schema": SHOT_MANIFEST_SCHEMA,
        "evidence_schema": VIEW_EVIDENCE_SCHEMA,
        "asset": d.name,
        "asset_stem": asset_stem,
        "generated": gen,
        "size": size,
        "views": {v: views[v] for v in order},
        "view_order": order,
        "pose": pose or {},
        "selfcheck": _selfcheck_summary(sc),
        "selfcheck_path": str(d / "selfcheck.json") if (d / "selfcheck.json").exists() else None,
        "render_manifest": render_manifest or {},
        "contact_sheet": str(contact_sheet) if contact_sheet else (
            str(d / "contact_sheet.png") if (d / "contact_sheet.png").exists() else None),
        "color_report": str(color_report) if color_report else (
            str(d / "palette_panel.png") if (d / "palette_panel.png").exists() else None),
        "vrt": str(vrt) if vrt else (str(d / "vrt") if (d / "vrt").is_dir() else None),
        "vrt_index": str(vrt_path / "vrt_index.json") if vrt_index.exists() else None,
        "view_evidence": view_evidence,
        "checks": checks,
        "check_meta": check_meta,
        "check_verdict": sc.get("verdict"),
        "qa_verdict": sc.get("qa_verdict"),
        # status 只描述「证据信封是否完整」，不表示 QA 通过：
        # 四视图齐 + selfcheck 在 → verified，缺一个 → partial，无图 → empty。
        # 验收结论只看 qa_verdict（来自 selfcheck/契约），两者不得互相代读。
        "status": status,
        "status_scope": "evidence",
        "evidence_status": status,
        "legacy": bool(legacy),
        "source": "backfill_shot_manifest" if legacy else "run.py shots",
    }


def write(path, doc):
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
