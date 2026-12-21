# -*- coding: utf-8 -*-
"""whitebox_label_sheet.py — 白模警报的逐件/逐对候选证据表与标注计分（只读）。

    python diagnostics/experiment/whitebox_label_sheet.py \
        --reports /home/user/dev/rigcheck-reports/gate \
        --asset-root /home/user/dev/AI-3d-model-library \
        --json out.json --md out.md [--labels labels.json]

## 做什么

22 份 g1gate 报告只有整模判词，无法回答「这条提醒指的具体是哪一件、在什么位置、
依据是什么」，也就没法做 P0 人工真值标注。本工具重跑只读的 part_peek + 开放片埋入
测量，把当前会进入提醒的候选展开成**逐候选**清单（含分件号、面数、包围盒、埋入占比、
位置），并给每个候选一个稳定 id 供标注：

    label = "T"  确认存在目标几何缺陷
    label = "A"  合理建模结构，规则误报
    label = "?"  证据不足，暂时无法判断

`--labels` 可传入 `{id: "T"|"A"|"?"}`（JSON）计算各规则的精确率
`T / (T + A)`（未标与 ? 不计）；召回率仍需抽查未触发分件，本工具不伪造。
不改资产、reports/、生产常量与判词。
"""

from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import json
from pathlib import Path

EXPERIMENT = "whitebox_label_sheet"
DEFAULT_REPORTS = "/home/user/dev/rigcheck-reports/gate"
DEFAULT_ASSET_ROOT = "/home/user/dev/AI-3d-model-library"
VALID_LABELS = ("T", "A", "?")


def extract_asset(src_path, report_path=None):
    """提取单资产当前会触发的逐件/逐对候选（只读）。"""
    from core import mesh_topology, part_peek, buried_sheet as bs

    src_path = str(src_path)
    topo = mesh_topology.build(src_path)
    pa = part_peek.analyze(src_path, vertex_maps=True, topo=topo, with_bowtie=False)
    parts = pa.get("parts") or []
    key = str(report_path) if report_path else Path(src_path).name
    items = []
    for idx, p in enumerate(parts):
        sev = p.get("severity")
        if sev not in ("ERR", "WARN"):
            continue
        bbox = p.get("bbox") or []
        center = None
        if len(bbox) == 6:
            center = [round((bbox[k] + bbox[k + 1]) / 2.0, 3) for k in (0, 2, 4)]
        items.append({
            "id": f"{key}#PART#{idx}",
            "rule": "PART_SUSPECT" if sev == "ERR" else "PART_WARN",
            "part": idx,
            "severity": sev,
            "reason": p.get("severity_reason") or p.get("suspect") or "",
            "faces": p.get("faces"),
            "verts": p.get("verts"),
            "topo": p.get("topo"),
            "hole_ratio": p.get("hole_ratio"),
            "nm_ratio": p.get("nm_ratio"),
            "bbox": bbox,
            "center": center,
            "label": None,
        })
    mp = bs._mesh_parts(pa, topo.faces)
    checks = []
    rows = bs.buried_sheet_rows(mp, checks) or []
    for frac, j, i, ntri, center in rows:
        items.append({
            "id": f"{key}#BURIED#{j}-{i}",
            "rule": "BURIED_SHEET",
            "source_part": j,
            "target_shell": i,
            "fraction": round(float(frac), 4),
            "source_triangles": ntri,
            "center": list(center),
            "source_bbox": (parts[j].get("bbox") if j < len(parts) else None),
            "target_bbox": (parts[i].get("bbox") if i < len(parts) else None),
            "source_faces": (parts[j].get("faces") if j < len(parts) else None),
            "target_faces": (parts[i].get("faces") if i < len(parts) else None),
            "label": None,
        })
    return {"asset": src_path, "key": key, "parts_total": len(parts), "items": items}


def score_alert_items(items, labels):
    """按规则计算精确率；labels 缺省返回 None，不伪造召回率。"""
    labels = labels or {}
    by_rule = {}
    for it in items:
        lbl = labels.get(it["id"])
        if lbl is not None and lbl not in VALID_LABELS:
            raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）；只认 T / A / ?")
        rec = by_rule.setdefault(it["rule"], {"T": 0, "A": 0, "?": 0, "unlabeled": 0})
        if lbl is None:
            rec["unlabeled"] += 1
        else:
            rec[lbl] += 1
    out = {}
    for rule, rec in sorted(by_rule.items()):
        decided = rec["T"] + rec["A"]
        out[rule] = dict(rec, precision=(rec["T"] / decided) if decided else None)
    return out


def _all_items(assets):
    return [it for a in assets for it in a["items"]]


def _read_report_context(report_path):
    try:
        d = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    levels = {c.get("code"): c.get("level") for c in d.get("checks", [])}
    return {"verdict": d.get("verdict"), "report_levels": {
        k: levels.get(k) for k in ("PART_WARN", "PART_SUSPECT", "BURIED_SHEET") if k in levels}}


def find_report_assets(reports_dir, asset_root):
    out = []
    for p in sorted(Path(reports_dir).glob("*/*_g1gate.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        f = d.get("file")
        if not f:
            continue
        cand = Path(asset_root) / f
        if str(cand).lower().endswith((".obj", ".glb")) and cand.exists():
            out.append((str(cand), str(p)))
    seen, uniq = set(), []
    for src, rep in out:
        if src not in seen:
            seen.add(src)
            uniq.append((src, rep))
    return uniq


def build_sheet(reports_dir, asset_root, labels=None, limit=0):
    assets = []
    pairs = find_report_assets(reports_dir, asset_root)
    if limit:
        pairs = pairs[:limit]
    for idx, (src, rep) in enumerate(pairs):
        a = extract_asset(src, rep)
        a.update(_read_report_context(rep))
        assets.append(a)
        print("[%d/%d] %s（%d 候选）" % (idx + 1, len(pairs), Path(src).name, len(a["items"])))
    items = _all_items(assets)
    labels = labels or {}
    for it in items:
        lbl = labels.get(it["id"])
        if lbl is not None:
            if lbl not in VALID_LABELS:
                raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）")
            it["label"] = lbl
    return {"experiment": EXPERIMENT, "version": 1, "assets": assets,
            "counts": {
                "assets": len(assets),
                "part_alerts": sum(1 for it in items if it["rule"].startswith("PART_")),
                "buried_alerts": sum(1 for it in items if it["rule"] == "BURIED_SHEET"),
            },
            "label_summary": score_alert_items(items, labels) if labels else None}


def to_markdown(doc):
    c = doc["counts"]
    lines = ["# 白模候选证据标注表（逐件/逐对）", "",
             "- 入口：`diagnostics/experiment/whitebox_label_sheet.py`（只读）",
             "- 资产 %d；逐件提醒候选 %d 条；埋入对候选 %d 条" % (
                 c["assets"], c["part_alerts"], c["buried_alerts"]),
             "- 标注口径：`T` = 确认目标缺陷；`A` = 合理结构（规则误报）；`?` = 证据不足。"
             "标签写入 JSON 的 `labels` 或外部 labels 文件后用 `--labels` 计分。",
             "- 召回率不在本表内：它需要抽查未触发提醒的分件；本表只支持计算已触发项的精确率。",
             ""]
    if doc.get("label_summary"):
        lines += ["## 标注计分（T / (T+A)）", "",
                  "| 规则 | T | A | ? | 未标 | 精确率 |", "|---|---|---|---|---|---|"]
        for rule, rec in doc["label_summary"].items():
            prec = "-" if rec["precision"] is None else "%.1f%%" % (rec["precision"] * 100)
            lines.append("| %s | %d | %d | %d | %d | %s |" % (
                rule, rec["T"], rec["A"], rec["?"], rec["unlabeled"], prec))
        lines.append("")
    for a in doc["assets"]:
        lines.append("## %s" % a["key"])
        ctx = a.get("report_levels") or {}
        lines.append("判词 %s；报告行 %s；候选 %d 条" % (
            a.get("verdict"), json.dumps(ctx, ensure_ascii=False), len(a["items"])))
        if not a["items"]:
            lines.append("（无当前提醒候选）")
            lines.append("")
            continue
        lines += ["", "| 标注 | 编号 | 规则 | 分件/对 | 读数 | 位置 |",
                  "|---|---|---|---|---|---|"]
        for it in a["items"]:
            if it["rule"] == "BURIED_SHEET":
                who = "#%s→#%s" % (it["source_part"], it["target_shell"])
                reading = "埋入 %.0f%%，源 %s 三角" % (
                    it["fraction"] * 100, it.get("source_triangles"))
                pos = "@(%s)" % ",".join(str(x) for x in it["center"])
            else:
                who = "#%s" % it["part"]
                reading = "%s；%s 面/%s 顶点；%s" % (
                    it["reason"], it.get("faces"), it.get("verts"), it.get("topo"))
                pos = "@(%s)" % ",".join(str(x) for x in (it.get("center") or [])) if it.get("center") else "-"
            lines.append("| %s | `%s` | %s | %s | %s | %s |" % (
                it.get("label") or "T/A/?", it["id"], it["rule"], who, reading, pos))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模候选证据标注表与精确率计分（只读）")
    ap.add_argument("--reports", default=DEFAULT_REPORTS)
    ap.add_argument("--asset-root", default=DEFAULT_ASSET_ROOT)
    ap.add_argument("--labels", default=None, help="JSON: {candidate_id: 'T'|'A'|'?'}")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)
    labels = {}
    if a.labels:
        labels = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    doc = build_sheet(a.reports, a.asset_root, labels=labels, limit=a.limit)
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    print("assets=%d part_alerts=%d buried_alerts=%d" % (
        doc["counts"]["assets"], doc["counts"]["part_alerts"], doc["counts"]["buried_alerts"]))
    if doc.get("label_summary"):
        for rule, rec in doc["label_summary"].items():
            prec = "-" if rec["precision"] is None else "%.1f%%" % (rec["precision"] * 100)
            print("%-14s T=%d A=%d ?=%d 未标=%d precision=%s" % (
                rule, rec["T"], rec["A"], rec["?"], rec["unlabeled"], prec))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())