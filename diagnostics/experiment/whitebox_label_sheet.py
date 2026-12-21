# -*- coding: utf-8 -*-
"""whitebox_label_sheet.py — 白模警报的逐件/逐对/逐处候选证据表与标注计分（只读）。

    python diagnostics/experiment/whitebox_label_sheet.py \
        --reports /home/user/dev/rigcheck-reports/gate \
        --asset-root /home/user/dev/AI-3d-model-library \
        --json out.json --md out.md [--labels labels.json] [--control-seed N]

## 做什么

22 份 g1gate 报告只有整模判词，无法回答「这条提醒指的具体是哪一件、在什么位置、
依据是什么」，也就没法做 P0 人工真值标注。本工具重跑只读的 part_peek + 开放片埋入
测量 + 自交检测 + 0.5mm 焊缝配对，把当前会进入提醒/阻断的候选展开成**逐候选**清单，
并给每个候选一个稳定 id 供标注：

    label = "T"  确认存在目标几何缺陷
    label = "A"  合理建模结构，规则误报
    label = "?"  证据不足，暂时无法判断

覆盖的规则：

- PART_SUSPECT / PART_WARN：逐分件（原逻辑）
- BURIED_SHEET：逐「开放片×闭合件」对（原逻辑）
- SELF_INTERSECT：逐相交面事件（face_a/face_b、类型、pen/out 深度、位置、涉及分件）。
  默认全量重跑 `core.self_intersect.check_file`（参数与 g1gate 一致）；深穿全部列出，
  无深穿时列中档前 5 条；重跑失败/UNVERIFIED 时回退到报告里仅存的 top5 并标注来源。
- WELD_STUCK：报告判 BLOCKED 时，把 0.1mm 量化焊后仍分离、但 0.5mm 距离焊可合并的
  分件对逐缝列出（最近缝距、接触点、双方分件/面数/中心）。只列可定位的缝合处，
  不改生产 0.1mm/0.5mm 阈值。
- CONTROL：固定随机种子的分层随机抽查（按分件面数档位 × 拓扑类型分层），记录每层
  总体数量、抽中数量与抽样概率；给了 `--labels` 时按「分件」单位计算 Horvitz–Thompson
  加权漏检估计 `estimated_missed_parts`。分层不等于每层样本充分，且各规则统计单位不同
  （PART/CONTROL=分件、BURIED_SHEET=面对、SELF_INTERSECT=相交面事件、WELD_STUCK=分件对），
  因此只按规则分别计分，**不跨单位合并发布整体召回率**（待统一真值对象 ID）。

标注与基线字段：

- 候选保留 `report_verdict`（旧报告总判词）、`current_verdict`（当前基线，由
  `--current-reports` 对照，不覆盖历史）、`report_consistent` 与 `annotation`。
- `--labels` 的 JSON 值为对象（旧 `"T"|"A"|"?"` 字符串仍可读取但计为未核验）
  `{label, candidate_ref, annotator, reviewer, review_status, reviewed_at, evidence, basis}`。
  **只有 `review_status=reviewed` 且 annotator/reviewer 非空且互不相同的 `VERIFIED` 记录
  进入正式统计**；pending / needs_recheck / 缺复核人 / 同人复核 / 缺 candidate_ref 均不计分。
  `annotator_label` / `reviewer_label` 保留双方独立判读，供 P2 一致性与分歧分析。
- 各提醒规则精确率 `T / (T + A)`（只统计 VERIFIED 的 T/A，`?` 保留为已复核但证据不足，不计入
  精确率），按规则附 `stat_unit`；存在未决/未核验标签时不发布 CONTROL 的 HT 估计。
- `--current-reports` 指向当前检测器重跑的报告目录，按相对 `file` 和源件指纹核对。
  指定后，WELD 候选只依赖已核对的当前焊接判据；旧判词仍保留。

身份绑定（version=4）：每条候选保留 `candidate_ref`（资产 SHA256 + 三角化面序摘要 +
字段快照）、`source_mesh_sha256` 与 `evidence_grade`（EXACT/APPROX/PART_ONLY/UNLOCATED）；
SELF_INTERSECT 另存 `triangulation_rev`、`face_a/b_vertex_ids`、`face_a/b_geometry_sha256`。
`--labels` 对象须带与候选一致的 `candidate_ref`（以及可选的 candidate_id/source_mesh_sha256）；
不一致或旧格式标签计入 `unverified_labels`，不参与精确率/漏检估计。

不改资产、reports/、生产常量与判词。
"""

from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import json
import math
import random
import zlib
from pathlib import Path

EXPERIMENT = "whitebox_label_sheet"
import paths_hash as _ph  # noqa: E402
_ROOTS = _ph.get_roots()
DEFAULT_REPORTS = str(_ROOTS.reports_root / "gate")
DEFAULT_ASSET_ROOT = str(_ROOTS.assets_root)
VALID_LABELS = ("T", "A", "?")
TRIANGULATION_REV = "fan_v1"
CONTROL_PARTS_PER_ASSET = 5
DEFAULT_CONTROL_SEED = 20261221
SIZE_BUCKETS = (("tiny", 16), ("small", 64), ("medium", 256), ("large", 10 ** 9))
WELD_SEAM_MM = 0.5
SI_MID_TOP = 5
STAT_UNITS = {
    "PART_WARN": "part",
    "PART_SUSPECT": "part",
    "BURIED_SHEET": "pair(open_sheet,closed_shell)",
    "SELF_INTERSECT": "face_intersection_event",
    "WELD_STUCK": "part_pair_seam",
    "CONTROL": "part",
}
ANNOTATION_FIELDS = ("candidate_ref", "candidate_id", "source_mesh_sha256",
                     "evidence_grade", "annotator", "reviewer", "review_status",
                     "annotator_label", "reviewer_label",
                     "reviewed_at", "evidence", "basis")


def mesh_face_order(source_sha256, triangles):
    """Reuse G1's little-endian triangle-order witness for whitebox snapshots."""
    from core.mesh_io import MESH_SNAPSHOT_VERSION

    return {"source_sha256": source_sha256, "source_snapshot": MESH_SNAPSHOT_VERSION,
            "encoding": "u32le-v1",
            "indices_sha256": _ph.bytes_digest(triangles.astype("<u4", copy=False).tobytes())}


def triangle_geometry_sha256(coords, vertex_ids):
    """规范化三角顶点坐标的指纹（6 位小数），用于逐候选面几何身份校验。"""
    rows = []
    for i in vertex_ids:
        x, y, z = (float(v) for v in coords[int(i)])
        rows.append("%.6f,%.6f,%.6f" % (x, y, z))
    return _ph.text_digest(";".join(rows))


def candidate_ref(face_order, item):
    fields = {k: v for k, v in item.items()
              if k not in ("candidate_ref", "label", "annotation", "report_verdict",
                           "current_verdict", "report_consistent", "sampling_probability")}
    payload = json.dumps([1, face_order, fields], sort_keys=True, separators=(",", ":"))
    return _ph.text_digest(payload)


def annotation_label(rec):
    """标签记录兼容 'T' 字符串或 {label, annotator, review_status, evidence, basis} 对象。"""
    if rec is None:
        return None
    if isinstance(rec, str):
        return rec
    if isinstance(rec, dict):
        return rec.get("label")
    raise ValueError("标注记录必须是 'T'|'A'|'?' 字符串或含 label 的对象")


def classify_annotation(rec):
    """标注生命周期分类：只有双人独立复核完成的记录才可进入正式计分。"""
    if not isinstance(rec, dict):
        return "UNVERIFIED"
    status = rec.get("review_status")
    if status == "needs_recheck":
        return "NEEDS_RECHECK"
    if status in (None, "", "pending"):
        return "PENDING"
    if status != "reviewed":
        return "UNVERIFIED"
    annotator = str(rec.get("annotator") or "").strip()
    reviewer = str(rec.get("reviewer") or "").strip()
    if not annotator or not reviewer:
        return "UNVERIFIED"
    if annotator.casefold() == reviewer.casefold():
        return "UNVERIFIED"
    if not rec.get("candidate_ref"):
        return "UNVERIFIED"
    return "VERIFIED"


BURIAL_SCAN_CODES = ("BURIED_SHEET", "BURIED_SHEET_READ")
BURIAL_SCAN_GAP_NOTE = "0 条候选不等于没有埋入。以下是资产级扫描缺口，不计作候选或人工真值。"


def _buried_scan_gap(asset):
    checks = [r for r in asset.get("buried_scan_checks") or []
              if isinstance(r, dict) and r.get("code") in BURIAL_SCAN_CODES]
    missing = not checks or not any(
        r.get("code") == "BURIED_SHEET" and r.get("exec") == "OK" for r in checks)
    incomplete = [r for r in checks if r.get("exec") == "UNVERIFIED"]
    if not missing and not incomplete:
        return None
    return {"asset": asset.get("key") or asset.get("asset") or "未命名资产",
            "status": "UNVERIFIED" if incomplete else "UNKNOWN",
            "details": [r.get("detail") or "本次读取未验证" for r in incomplete]
            if incomplete else ["本次埋入扫描结果未记录"]}


def buried_scan_gaps(sheet):
    return [gap for a in sheet.get("assets") or [] if (gap := _buried_scan_gap(a))]


def target_shell_review_issue(item):
    """Return the reason an experimental burial measurement cannot be scored."""
    if item.get("rule") != "BURIED_SHEET":
        return None
    audit = item.get("target_shell_audit")
    if not isinstance(audit, dict):
        return "target_audit_missing"
    if audit.get("exec") == "OK":
        return None
    reason = audit.get("reason")
    return reason if isinstance(reason, str) and reason else "target_audit_incomplete"


def candidate_annotation_state(item, rec):
    state = classify_annotation(rec)
    return "NEEDS_RECHECK" if state == "VERIFIED" and target_shell_review_issue(item) else state


def buried_readout(item):
    frac = item.get("fraction")
    estimate = f"{frac:.1%}" if isinstance(frac, (int, float)) else "—"
    issue = target_shell_review_issue(item)
    reason = {
        "target_audit_missing": "旧表缺核验结果",
        "target_audit_asset_budget": "本资产核验额度已用完",
        "target_triangle_limit": "参考壳超出可检查规模",
        "target_audit_budget": "局部自交检查超预算",
        "target_self_intersection_evidence": "发现自交、接触或退化证据",
    }.get(issue, issue)
    shell = f"参考壳未核验（{reason}）" if issue else "参考壳局部自交检查通过"
    return f"原始采样 {estimate}；{shell}"


def _audit_buried_targets(rows, mp):
    """Audit proportion-ranked candidate shells once per asset, with the existing caps."""
    from core.buried_sheet import BURIED_RECHECK_MAX_PAIRS, _part_tris
    from tools.gate.g1gate import _buried_target_audit

    coords, vc, _, faces, _ = mp
    targets = dict.fromkeys(row[2] for row in sorted(rows, key=lambda r: (-r[0], r[2], r[1])))
    audits = {}
    for index, target in enumerate(targets):
        if index >= BURIED_RECHECK_MAX_PAIRS:
            audits[target] = {"exec": "UNVERIFIED", "reason": "target_audit_asset_budget"}
            continue
        tris = _part_tris(faces, coords, vc, target)
        audits[target] = (_buried_target_audit(tris) if tris is not None else
                          {"exec": "UNVERIFIED", "reason": "target_mesh_missing"})
    return audits


def annotation_payload(rec, label):
    if not isinstance(rec, dict):
        return None
    out = {"label": label}
    for k in ANNOTATION_FIELDS:
        v = rec.get(k)
        if k == "evidence":
            out[k] = list(v or []) if not isinstance(v, str) else [v]
        elif k == "basis":
            out[k] = v or ""
        else:
            out[k] = v
    return out


def _report_index(reports_dir):
    idx = {}
    if not reports_dir:
        return idx
    for p in sorted(Path(reports_dir).glob("*/*_g1gate.json")):
        d = _read_report(p)
        f = d.get("file")
        if f:
            idx[f] = d if f not in idx else None
    return idx


def _current_report(current_idx, file):
    """G1 报告的 src_sha 口径为 SHA256 前 16 位，不代表面序已核验。"""
    if file not in current_idx:
        return None, "missing_report"
    doc = current_idx[file]
    if doc is None:
        return None, "duplicate_report"
    expected = doc.get("src_sha")
    if not isinstance(expected, str) or len(expected) != 16:
        return None, "missing_source_digest"
    return doc, None


def _current_weld_reason(report):
    rows = [row for row in (report.get("checks") or [])
            if isinstance(row, dict) and row.get("code") in
            ("WELD_STUCK", "WELD_OK", "NEEDS_WELD")]
    if len(rows) != 1 or rows[0].get("exec", "OK") != "OK":
        return "weld_check_unverified"
    row = rows[0]
    if row.get("level") != {"WELD_STUCK": "BLOCKED", "WELD_OK": "PASS",
                            "NEEDS_WELD": "PASS_WITH_LIMITS"}[row["code"]]:
        return "weld_check_unverified"
    return None


def _rule_verdict(doc, rule):
    cm = _check_map(doc)
    code = rule
    if code not in cm and rule.startswith("PART_"):
        code = "PART_WARN"
    if code in cm:
        return cm[code].get("level")
    if rule == "CONTROL":
        return (doc or {}).get("verdict")
    return None


def annotate_report_fields(asset_items, old_doc, current_doc):
    """给每个候选补 report_verdict / current_verdict / report_consistent（不覆盖旧报告）。"""
    for it in asset_items:
        rule = it.get("rule")
        if rule == "CONTROL":
            rv = (old_doc or {}).get("verdict")
            cv = (current_doc or {}).get("verdict") if current_doc else None
        else:
            rv = _rule_verdict(old_doc, rule)
            cv = _rule_verdict(current_doc, rule) if current_doc else None
        it["report_verdict"] = rv
        it["current_verdict"] = cv
        it["report_consistent"] = (rv == cv) if (current_doc and rv is not None) else None
        it.setdefault("annotation", None)


def _size_bucket(faces):
    n = int(faces or 0)
    for name, hi in SIZE_BUCKETS:
        if n <= hi:
            return name
    return "large"


def _read_report(report_path):
    try:
        d = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return d if isinstance(d, dict) else {}


def _check_map(report_doc):
    return {c.get("code"): c for c in (report_doc or {}).get("checks", [])
            if isinstance(c, dict) and c.get("code")}


def choose_control_parts(parts, unflagged, key, seed=DEFAULT_CONTROL_SEED,
                         budget=CONTROL_PARTS_PER_ASSET):
    """固定种子的分层 Bernoulli 抽查。

    分层键 = (面数档位, 拓扑类型)。每个未提醒分件以同一概率 p = min(1, budget/N)
    独立入选（按层内 Binomial 次抽样实现）；记录每层总体/抽中/抽样概率，支持 HT 加权。
    返回 (picks, strata, p)。
    """
    unflagged = list(unflagged)
    total = len(unflagged)
    if not total:
        return [], [], None
    p = min(1.0, float(budget) / total)
    # Same marginal probability whether this particular draw needed the fallback or not.
    inclusion = p + (1.0 - p) ** total / total
    rng = random.Random((int(seed) * 1000003) ^ zlib.crc32(str(key).encode("utf-8")))
    strata = {}
    for i in unflagged:
        p2 = parts[i] if i < len(parts) else {}
        k = (_size_bucket(p2.get("faces")), p2.get("topo") or "unknown")
        strata.setdefault(k, []).append(i)
    picks = []
    strata_info = []
    for (size_bucket, topo), ids in sorted(strata.items()):
        n_pop = len(ids)
        if p >= 1.0:
            chosen = list(ids)
        else:
            k = sum(1 for _ in range(n_pop) if rng.random() < p)
            chosen = rng.sample(ids, k) if k else []
        picks.extend(chosen)
        strata_info.append({
            "size_bucket": size_bucket,
            "topo": topo,
            "population": n_pop,
            "sample": len(chosen),
            "sampling_probability": round(inclusion, 6),
        })
    if not picks and total > 0:
        # 空抽时补抽 1 件（固定种子均匀选）；该资产每件的总入选概率变为
        # p + (1-p)^N / N，仍可做 HT 加权，同时保证每个资产至少有 1 条对照。
        chosen = rng.choice(unflagged)
        picks = [chosen]
        for s in strata_info:
            s["fallback_draw"] = True
        # 把补抽件计入所属层
        p_dummy = parts[chosen] if chosen < len(parts) else {}
        skey = (_size_bucket(p_dummy.get("faces")), p_dummy.get("topo") or "unknown")
        for s in strata_info:
            if (s["size_bucket"], s["topo"]) == skey:
                s["sample"] += 1
                break
    return sorted(picks), strata_info, inclusion


def _part_center(p):
    bbox = p.get("bbox") or []
    if len(bbox) == 6:
        return [round((bbox[k] + bbox[k + 1]) / 2.0, 3) for k in (0, 2, 4)]
    return None


def _part_fields(idx, p2):
    bbox = p2.get("bbox") or []
    return {
        "part": idx,
        "severity": p2.get("severity"),
        "reason": p2.get("severity_reason") or p2.get("suspect") or "",
        "faces": p2.get("faces"),
        "verts": p2.get("verts"),
        "topo": p2.get("topo"),
        "hole_ratio": p2.get("hole_ratio"),
        "nm_ratio": p2.get("nm_ratio"),
        "bbox": bbox,
        "center": _part_center(p2),
        "label": None,
    }


def self_intersect_items(src_path, pa, parts, key, report_doc=None,
                         limit_mid=SI_MID_TOP, *, tri, face_order, coords):
    """把 SELF_INTERSECT 展开成逐面事件的候选，并映射到 part_peek 分件号。"""
    from tools.geometry import self_intersect as SI
    from tools.gate import g1gate
    UNIT_MM = g1gate.UNIT_MM

    try:
        r = SI.check_file(
            str(src_path),
            max_candidates=g1gate.SELF_INTERSECT_MAX_CAND,
            max_report=g1gate.SELF_INTERSECT_MAX_EV,
            depth_summary_spec=g1gate._si_summary_spec(),
        )
        source = "rerun"
    except Exception as exc:  # 不让一条判据失败拖垮整张标注表
        r = {"status": "ERROR", "evidence": [], "triangles": None, "error": repr(exc)}
        source = "error"

    evidence = list(r.get("evidence") or [])
    status = r.get("status")
    truncated = bool(r.get("evidence_truncated"))
    if source != "rerun" or status == "UNVERIFIED":
        rows = [r for r in ((report_doc or {}).get("checks") or [])
                if isinstance(r, dict) and r.get("code") == "SELF_INTERSECT"]
        row = rows[0] if len(rows) == 1 else {}
        rep_ev = row.get("evidence")
        if (isinstance(rep_ev, list) and rep_ev and row.get("exec") == "OK"
                and row.get("face_order") == face_order
                and report_doc.get("src_sha") == face_order["source_sha256"][:16]):
            evidence = rep_ev
            source = "report_top5"
            truncated = True
        elif rep_ev:
            r["fallback_issue"] = "report_face_order_unverified"

    # 相交事件原始面号 → part_peek 三角化后的分件号（同一 OBJ 原始面序，0-based 三角形）。
    tri_parts = None
    mapping_note = None
    try:
        vc = pa.get("vertex_comp") or []
        tri_parts = []
        for t in tri:
            p = -1
            for v in t:
                iv = int(v)
                if 0 <= iv < len(vc) and vc[iv] >= 0:
                    p = int(vc[iv])
                    break
            tri_parts.append(p)
        if int(r.get("triangles") or len(tri_parts)) != len(tri_parts):
            mapping_note = "三角形数与检测报告不一致（分件映射可能不全）"
    except Exception as exc:
        mapping_note = "分件映射失败：%r" % (exc,)

    bands = {"deep": 0, "mid": 0, "shallow": 0, "touch": 0, "other": 0}
    hits = []
    for hit in evidence:
        if not isinstance(hit, dict):
            continue
        if hit.get("type") not in ("TRANSVERSE", "EDGE_PIERCE"):
            continue
        if any(type(hit.get(k)) is not int or not 0 <= hit[k] < len(tri)
               for k in ("face_a", "face_b")):
            continue
        raw = hit.get("pen_depth")
        if raw is None:
            raw = hit.get("depth")
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(val):
            continue
        pen_mm = val * float(UNIT_MM)
        od_raw = hit.get("out_depth")
        out_mm = float(od_raw or 0.0) * float(UNIT_MM)
        if pen_mm >= g1gate.SI_DEEP_MM:
            band = "deep"
        elif pen_mm >= g1gate.SI_MID_MM:
            band = "mid"
        elif pen_mm >= g1gate.SI_SHALLOW_MM:
            band = "shallow"
        else:
            band = "touch"
        bands[band] += 1
        hits.append((band, pen_mm, out_mm, hit))

    selected = [h for h in hits if h[0] == "deep"]
    if not selected:
        mids = [h for h in hits if h[0] == "mid"]
        mids.sort(key=lambda x: (-x[1], x[3].get("face_a", -1), x[3].get("face_b", -1)))
        selected = mids[:limit_mid]
    # 最深的排前，位置/面号保证稳定次序。
    selected.sort(key=lambda x: (-x[1], x[3].get("face_a", -1), x[3].get("face_b", -1)))

    items = []
    seen = {}
    for band, pen_mm, out_mm, hit in selected:
        fa, fb = hit.get("face_a"), hit.get("face_b")
        pa_i = tri_parts[fa] if (tri_parts is not None and isinstance(fa, int)
                                 and 0 <= fa < len(tri_parts)) else -1
        pb_i = tri_parts[fb] if (tri_parts is not None and isinstance(fb, int)
                                 and 0 <= fb < len(tri_parts)) else -1
        base_id = f"{key}#SI#{fa}-{fb}"
        seen[base_id] = seen.get(base_id, 0) + 1
        cid = base_id if seen[base_id] == 1 else "%s-%d" % (base_id, seen[base_id])
        pos = hit.get("position")
        if pos is not None:
            try:
                pos = [round(float(x), 4) for x in pos]
            except (TypeError, ValueError):
                pos = None

        def pdesc(i):
            if i < 0 or i >= len(parts):
                return None
            return {"part": i, "faces": parts[i].get("faces"),
                    "verts": parts[i].get("verts"), "topo": parts[i].get("topo"),
                    "center": _part_center(parts[i])}

        involved = [x for x in (pa_i, pb_i) if x >= 0]
        vids_a = [int(v) for v in tri[fa]]
        vids_b = [int(v) for v in tri[fb]]
        geo_a = triangle_geometry_sha256(coords, vids_a)
        geo_b = triangle_geometry_sha256(coords, vids_b)
        item = {
            "id": cid,
            "rule": "SELF_INTERSECT",
            "band": band,
            "type": hit.get("type"),
            "face_a": fa,
            "face_b": fb,
            "triangulation_rev": TRIANGULATION_REV,
            "face_a_vertex_ids": vids_a,
            "face_b_vertex_ids": vids_b,
            "face_a_geometry_sha256": geo_a,
            "face_b_geometry_sha256": geo_b,
            "evidence_grade": "EXACT" if (geo_a and geo_b) else "PART_ONLY",
            "parts": sorted(set(involved)),
            "part_a": pdesc(pa_i),
            "part_b": pdesc(pb_i),
            "position": pos,
            "pen_mm": round(pen_mm, 2),
            "out_mm": round(out_mm, 2),
            "label": None,
        }
        items.append(item)

    summary = {
        "status": status,
        "source": source,
        "triangles": r.get("triangles"),
        "bands": bands,
        "selected": len(items),
        "evidence_truncated": truncated,
        "mapping_note": mapping_note,
        "fallback_issue": r.get("fallback_issue"),
    }
    if r.get("error"):
        summary["error"] = r["error"]
    return items, summary


def weld_seam_items(topo, pa, parts, key, report_doc=None, tol_mm=WELD_SEAM_MM):
    """WELD_STUCK：列出 0.1mm 量化焊后分离、0.5mm 距离焊可合并的分件对及最近缝位置。"""
    row = _check_map(report_doc).get("WELD_STUCK")
    if not row or row.get("level") != "BLOCKED":
        return [], {
            "triggered": False,
            "report_level": (row or {}).get("level"),
            "tol_mm": tol_mm,
        }
    coords = pa.get("coords") or []
    vc = pa.get("vertex_comp") or []
    n_parts = len(parts)
    tol = float(tol_mm) / 1000.0
    cell = tol
    grid = {}
    for i, c in enumerate(coords):
        if i >= len(vc):
            break
        p = vc[i]
        if p is None or p < 0 or p >= n_parts:
            continue
        k = (math.floor(c[0] / cell), math.floor(c[1] / cell), math.floor(c[2] / cell))
        grid.setdefault(k, []).append((i, int(p)))

    parent = list(range(n_parts))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs = {}
    tol2 = tol * tol
    for (gx, gy, gz), items in grid.items():
        for i, p in items:
            ci = coords[i]
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for j, q in grid.get((gx + dx, gy + dy, gz + dz), ()):
                            if j <= i or q == p:
                                continue
                            cj = coords[j]
                            d2 = ((ci[0] - cj[0]) ** 2 + (ci[1] - cj[1]) ** 2
                                  + (ci[2] - cj[2]) ** 2)
                            if d2 > tol2:
                                continue
                            union(p, q)
                            key2 = (p, q) if p < q else (q, p)
                            prev = pairs.get(key2)
                            if prev is None or d2 < prev[0]:
                                pairs[key2] = (d2, (ci[0] + cj[0]) / 2.0,
                                               (ci[1] + cj[1]) / 2.0,
                                               (ci[2] + cj[2]) / 2.0)

    groups = len({find(i) for i in range(n_parts)})
    items_out = []
    for (pa_i, pb_i), (d2, mx, my, mz) in sorted(pairs.items()):
        p2a = parts[pa_i] if 0 <= pa_i < n_parts else {}
        p2b = parts[pb_i] if 0 <= pb_i < n_parts else {}
        items_out.append({
            "id": f"{key}#WELD#{pa_i}-{pb_i}",
            "rule": "WELD_STUCK",
            "part_a": pa_i,
            "part_b": pb_i,
            "gap_mm": round(math.sqrt(d2) * 1000.0, 3),
            "position": [round(mx, 4), round(my, 4), round(mz, 4)],
            "part_a_faces": p2a.get("faces"),
            "part_b_faces": p2b.get("faces"),
            "part_a_center": _part_center(p2a),
            "part_b_center": _part_center(p2b),
            "part_a_topo": p2a.get("topo"),
            "part_b_topo": p2b.get("topo"),
            "label": None,
        })
    return items_out, {
        "triggered": True,
        "report_level": row.get("level"),
        "tol_mm": tol_mm,
        "components_before": n_parts,
        "components_after_0p5mm": groups,
        "seam_pairs": len(items_out),
        "report_detail": row.get("detail", ""),
    }


def extract_asset(src_path, report_path=None, control_seed=DEFAULT_CONTROL_SEED,
                  self_intersect=True, *, current_report=None, current_report_issue=None):
    """提取单资产当前会触发的逐件/逐对/逐处候选（只读）。"""
    from core.mesh_io import mesh_source_snapshot

    with mesh_source_snapshot(src_path) as snapshot:
        return _extract_snapshot(str(src_path), snapshot, report_path, control_seed,
                                 self_intersect, current_report, current_report_issue)


def _extract_snapshot(src_path, snapshot, report_path, control_seed, self_intersect,
                      current_report, current_report_issue):
    from core import mesh_topology, part_peek, buried_sheet as bs, self_intersect as si

    report_doc = _read_report(report_path) if report_path else {}
    topo = mesh_topology.build(snapshot)
    pa = part_peek.analyze(snapshot, vertex_maps=True, topo=topo, with_bowtie=False)
    tri = si.triangulate(topo.faces)
    order = mesh_face_order(_ph.sha256_file(snapshot), tri)
    parts = pa.get("parts") or []
    key = str(report_path) if report_path else Path(src_path).name

    items = []
    flagged = set()
    for idx, p in enumerate(parts):
        sev = p.get("severity")
        if sev not in ("ERR", "WARN"):
            continue
        flagged.add(idx)
        it = {"id": f"{key}#PART#{idx}",
              "rule": "PART_SUSPECT" if sev == "ERR" else "PART_WARN"}
        it.update(_part_fields(idx, p))
        items.append(it)

    # 未触发提醒分件的固定种子分层随机抽查（记录每层总体/抽样概率，支持 HT 加权）。
    unflagged = [i for i in range(len(parts)) if i not in flagged]
    controls, control_strata, control_p = choose_control_parts(
        parts, unflagged, key, seed=control_seed)
    for idx in controls:
        it = {"id": f"{key}#CTRL#{idx}", "rule": "CONTROL", "control": True,
              "sampling_probability": control_p}
        p2 = parts[idx]
        it.update(_part_fields(idx, p2))
        it["stratum"] = {"size_bucket": _size_bucket(p2.get("faces")),
                         "topo": p2.get("topo") or "unknown"}
        items.append(it)

    mp = bs._mesh_parts(pa, topo.faces)
    checks = []
    rows = bs.buried_sheet_rows(mp, checks) or []
    target_audits = _audit_buried_targets(rows, mp) if rows else {}
    for frac, j, i, ntri, center in rows:
        items.append({
            "id": f"{key}#BURIED#{j}-{i}",
            "rule": "BURIED_SHEET",
            "source_part": j,
            "target_shell": i,
            "target_shell_audit": target_audits[i],
            "fraction": round(float(frac), 4),
            "source_triangles": ntri,
            "center": list(center),
            "source_bbox": (parts[j].get("bbox") if j < len(parts) else None),
            "target_bbox": (parts[i].get("bbox") if i < len(parts) else None),
            "source_faces": (parts[j].get("faces") if j < len(parts) else None),
            "target_faces": (parts[i].get("faces") if i < len(parts) else None),
            "label": None,
        })

    si_summary = None
    if self_intersect:
        si_items, si_summary = self_intersect_items(
            snapshot, pa, parts, key, report_doc, tri=tri, face_order=order,
            coords=topo.coords)
        items.extend(si_items)

    if current_report is not None:
        current_report_issue = (_current_weld_reason(current_report)
                                if current_report["src_sha"] == order["source_sha256"][:16]
                                else "source_mismatch")
    if current_report_issue:
        weld_summary = {"triggered": None, "report_source": "current",
                        "status": "UNVERIFIED", "reason": current_report_issue}
    else:
        weld_report = current_report if current_report is not None else report_doc
        weld_key = key
        if current_report is not None and report_doc.get("src_sha") != current_report["src_sha"]:
            weld_key = f"{key}@src:{current_report['src_sha']}"
        weld_items, weld_summary = weld_seam_items(topo, pa, parts, weld_key, weld_report)
        weld_summary["report_source"] = "current" if current_report is not None else "archive"
        items.extend(weld_items)
    annotate_report_fields(items, report_doc, None)
    grade_defaults = {
        "SELF_INTERSECT": "EXACT",
        "BURIED_SHEET": "APPROX",
        "WELD_STUCK": "APPROX",
        "PART_WARN": "PART_ONLY",
        "PART_SUSPECT": "PART_ONLY",
        "CONTROL": "PART_ONLY",
    }
    source_sha = order["source_sha256"]
    for item in items:
        item["source_mesh_sha256"] = source_sha
        item.setdefault("evidence_grade", grade_defaults.get(item.get("rule"), "UNLOCATED"))
        item["candidate_ref"] = candidate_ref(order, item)

    return {
        "face_order": order,
        "source_mesh_sha256": source_sha,
        "asset": src_path,
        "key": key,
        "parts_total": len(parts),
        "flagged_part_count": len(flagged),
        "control_parts": controls,
        "control_sampling_fraction": (len(controls) / len(unflagged)) if unflagged else None,
        "control_sampling_probability": control_p,
        "control_seed": int(control_seed),
        "control_strata": control_strata,
        "self_intersect": si_summary,
        "buried_scan_checks": [r for r in checks if r.get("code") in BURIAL_SCAN_CODES],
        "weld_stuck": weld_summary,
        "items": items,
    }


def score_alert_items(items, labels):
    """按规则/统计单位分别计算精确率；只把双人复核 VERIFIED 的 T/A/? 计入指标。"""
    labels = labels or {}
    by_rule = {}
    for it in items:
        rec_in = labels.get(it["id"])
        lbl = annotation_label(rec_in)
        if lbl is not None and lbl not in VALID_LABELS:
            raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）；只认 T / A / ?")
        rec = by_rule.setdefault(it["rule"], {
            "T": 0, "A": 0, "?": 0, "unlabeled": 0,
            "verified": 0, "pending": 0, "needs_recheck": 0, "unverified": 0})
        if lbl is None:
            rec["unlabeled"] += 1
            continue
        state = candidate_annotation_state(it, rec_in)
        if state == "VERIFIED":
            rec[lbl] += 1
            rec["verified"] += 1
        elif state == "PENDING":
            rec["pending"] += 1
        elif state == "NEEDS_RECHECK":
            rec["needs_recheck"] += 1
        else:
            rec["unverified"] += 1
    out = {}
    for rule, rec in sorted(by_rule.items()):
        unit = STAT_UNITS.get(rule, "unknown")
        if rule == "CONTROL":
            out[rule] = dict(rec, stat_unit=unit, precision=None,
                             missed_parts=rec["T"], missed_defects=rec["T"])
            continue
        decided = rec["T"] + rec["A"]
        out[rule] = dict(rec, stat_unit=unit,
                         precision=(rec["T"] / decided) if decided else None)

    # HT 估计：CONTROL 每个 VERIFIED T 样本代表 1/p 个未提醒分件；统计单位为「分件」。
    # 不把不同单位（分件/面对/相交面事件/分件对）相加成整体召回率。
    if "CONTROL" in out:
        est = 0.0
        control = out["CONTROL"]
        can_est = not (control["?"] or control["unlabeled"] or control["pending"]
                       or control["needs_recheck"] or control["unverified"])
        for it in items:
            if it.get("rule") != "CONTROL":
                continue
            rec_in = labels.get(it["id"])
            p = it.get("sampling_probability")
            if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 < p <= 1:
                can_est = False
            elif (classify_annotation(rec_in) == "VERIFIED"
                  and annotation_label(rec_in) == "T"):
                est += 1.0 / float(p)
        val = round(est, 3) if can_est else None
        out["CONTROL"]["estimated_missed_parts"] = val
        out["CONTROL"]["estimated_missed_defects"] = val
        out["CONTROL"]["overall_recall_estimate"] = None
        out["CONTROL"]["overall_recall_withheld_reason"] = (
            "跨规则统计单位未统一（分件/面对/相交面事件/分件对）；仅按规则/单位分别统计")
    return out


def _all_items(assets):
    return [it for a in assets for it in a["items"]]


def _read_report_context(report_path, report_doc=None):
    d = report_doc if report_doc is not None else _read_report(report_path)
    levels = {c.get("code"): c.get("level") for c in d.get("checks", [])
              if isinstance(c, dict)}
    want = ("PART_WARN", "PART_SUSPECT", "BURIED_SHEET",
            "SELF_INTERSECT", "WELD_STUCK")
    return {"verdict": d.get("verdict"), "report_levels": {
        k: levels.get(k) for k in want if k in levels}}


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


def build_sheet(reports_dir, asset_root, labels=None, limit=0,
                control_seed=DEFAULT_CONTROL_SEED, self_intersect=True,
                current_reports_dir=None):
    assets = []
    pairs = find_report_assets(reports_dir, asset_root)
    if limit:
        pairs = pairs[:limit]
    current_idx = _report_index(current_reports_dir) if current_reports_dir else {}
    for idx, (src, rep) in enumerate(pairs):
        old_doc = _read_report(rep)
        current_doc, issue = (_current_report(current_idx, old_doc.get("file"))
                              if current_reports_dir else (None, None))
        a = extract_asset(src, rep, control_seed=control_seed, self_intersect=self_intersect,
                          current_report=current_doc, current_report_issue=issue)
        if current_doc and current_doc["src_sha"] != a["face_order"]["source_sha256"][:16]:
            current_doc = None
        a.update(_read_report_context(rep, report_doc=old_doc))
        annotate_report_fields(a["items"], old_doc, current_doc)
        a["report_verdict"] = old_doc.get("verdict")
        a["current_verdict"] = current_doc.get("verdict") if current_doc else None
        a["report_consistent"] = (
            (a["report_verdict"] == a["current_verdict"]) if current_doc else None)
        if current_doc:
            a["current_report_levels"] = _read_report_context(
                rep, report_doc=current_doc).get("report_levels")
        si = a.get("self_intersect") or {}
        lv = (a.get("report_levels") or {}).get("SELF_INTERSECT")
        if si.get("source") == "rerun" and lv is not None:
            a["si_report_consistent"] = ((lv == "BLOCKED")
                                         == ((si.get("bands") or {}).get("deep", 0) > 0))
        else:
            a["si_report_consistent"] = None
        assets.append(a)
        print("[%d/%d] %s（%d 候选）" % (idx + 1, len(pairs), Path(src).name, len(a["items"])))
    items = _all_items(assets)
    labels = labels or {}
    accepted_labels, unverified_labels = {}, 0
    for it in items:
        rec = labels.get(it["id"])
        lbl = annotation_label(rec)
        if lbl is not None:
            if lbl not in VALID_LABELS:
                raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）")
            if not isinstance(rec, dict) or rec.get("candidate_ref") != it["candidate_ref"]:
                unverified_labels += 1
                continue
            if (rec.get("candidate_id") not in (None, it["id"])
                    or rec.get("source_mesh_sha256") not in
                    (None, it.get("source_mesh_sha256"))):
                unverified_labels += 1
                continue
            rec = dict(rec)
            rec.setdefault("candidate_id", it["id"])
            rec.setdefault("source_mesh_sha256", it.get("source_mesh_sha256"))
            rec.setdefault("evidence_grade", it.get("evidence_grade"))
            it["label"] = lbl
            it["annotation_state"] = candidate_annotation_state(it, rec)
            it["annotation"] = annotation_payload(rec, lbl)
            accepted_labels[it["id"]] = rec
    return {"experiment": EXPERIMENT, "version": 4, "assets": assets,
            "triangulation_rev": TRIANGULATION_REV,
            "control_seed": int(control_seed),
            "control_design": "stratified_bernoulli(size_bucket,topo)",
            "current_reports_dir": str(current_reports_dir) if current_reports_dir else None,
            "counts": {
                "assets": len(assets),
                "unverified_labels": unverified_labels,
                "part_alerts": sum(1 for it in items if it["rule"].startswith("PART_")),
                "buried_alerts": sum(1 for it in items if it["rule"] == "BURIED_SHEET"),
                "self_intersect_alerts": sum(1 for it in items
                                             if it["rule"] == "SELF_INTERSECT"),
                "weld_alerts": sum(1 for it in items if it["rule"] == "WELD_STUCK"),
                "control_parts": sum(1 for it in items if it["rule"] == "CONTROL"),
                "si_report_disagreements": sum(
                    1 for a in assets if a.get("si_report_consistent") is False),
                "report_compared_assets": sum(
                    1 for a in assets if a.get("current_verdict") is not None),
                "report_mismatch_assets": sum(
                    1 for a in assets if a.get("report_consistent") is False),
            },
            "label_summary": score_alert_items(items, accepted_labels) if labels else None}


def to_markdown(doc):
    c = doc["counts"]
    lines = ["# 白模候选证据标注表（逐件/逐对/逐处）", "",
             "- 入口：`diagnostics/experiment/whitebox_label_sheet.py`（只读）",
             "- 资产 %d；逐件提醒 %d；埋入对 %d；自交事件 %d；焊接缝对 %d；未提醒对照 %d；"
             "自交重跑与旧报告判级不一致 %d 个资产；已对照当前基线 %d 个（总判词不一致 %d）" % (
                 c["assets"], c["part_alerts"], c["buried_alerts"],
                 c.get("self_intersect_alerts", 0), c.get("weld_alerts", 0),
                 c.get("control_parts", 0), c.get("si_report_disagreements", 0),
                 c.get("report_compared_assets", 0), c.get("report_mismatch_assets", 0)),
             "- 标注口径：`T` = 确认目标缺陷；`A` = 合理结构（规则误报）；`?` = 证据不足。"
             "**只有 review_status=reviewed 且标注人/复核人均存在且互不相同的 VERIFIED 记录才进入精确率与 HT 漏检估计**；"
             "pending、needs_recheck、缺复核人/同人复核、无 candidate_ref 的记录均不计分。"
             "所有候选保留 `report_verdict`（旧报告）/`current_verdict`（当前基线）/`report_consistent`（不覆盖旧记录）。",
             "- CONTROL：固定种子 `%s`，按「面数档位 × 拓扑类型」分层 Bernoulli 随机抽查（空抽补抽并修正概率）；"
             "每层总体/抽中/抽样概率见 JSON `control_strata`。`estimated_missed_parts` 为 HT 估计（单位=分件），"
             "不与其他规则跨单位相加发布整体召回。" % doc.get("control_seed"),
             "- 各规则统计单位：PART/CONTROL=分件，BURIED_SHEET=面对，SELF_INTERSECT=相交面事件，"
             "WELD_STUCK=分件对；精确率按规则分别统计，待统一真值对象 ID 后再合并。",
             "- SELF_INTERSECT 为全量重跑后的深穿事件（无深穿资产列中档前 %d 条）；"
             "WELD_STUCK 仅对报告判 BLOCKED 的资产列 0.5mm 距离焊可合并的分件缝对。" % SI_MID_TOP,
             "- 埋入比例是原始采样读数。参考壳未做或未通过局部自交核验，仍保留候选，但不进入已核验标注计分。",
             "- 证据身份：每条候选绑定 `candidate_ref`（资产 SHA256 + 三角化面序摘要 + 字段快照）、"
             "`source_mesh_sha256` 与 `evidence_grade`（EXACT/APPROX/PART_ONLY/UNLOCATED）；"
             "SELF_INTERSECT 另带 `triangulation_rev=%s`、面顶点 ID 与几何指纹。" % doc.get("triangulation_rev", TRIANGULATION_REV),
             ""]
    if c.get("unverified_labels"):
        lines += ["- 版本未核验的旧标注：%d 条未计分。请用新截图模板复审。"
                  % c["unverified_labels"], ""]
    if doc.get("label_summary"):
        lines += ["## 标注计分（仅双人复核 VERIFIED；按规则/统计单位分开）", "",
                  "| 规则 | 统计单位 | T | A | ? | pending | 待复核 | 未核验 | 未标 | 精确率/分件漏检估计 |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for rule, rec in doc["label_summary"].items():
            if rule == "CONTROL":
                est = rec.get("estimated_missed_parts")
                extra = "漏检 %d" % rec.get("missed_parts", rec["T"])
                if est is not None:
                    extra += "；HT 估计漏检（单位=分件）%s" % est
                else:
                    extra += "；HT 暂不发布（存在未决/未核验标签或入样率不可用）"
                prec = extra
            elif rec["precision"] is None:
                prec = "-"
            else:
                prec = "%.1f%%" % (rec["precision"] * 100)
            lines.append("| %s | %s | %d | %d | %d | %d | %d | %d | %d | %s |" % (
                rule, rec.get("stat_unit", "-"), rec["T"], rec["A"], rec["?"],
                rec.get("pending", 0), rec.get("needs_recheck", 0),
                rec.get("unverified", 0), rec["unlabeled"], prec))
        lines += ["", "- 整体召回率：暂不发布（跨规则统计单位未统一；仅 CONTROL 分件加权漏检估计）。", ""]
    for a in doc["assets"]:
        lines.append("## %s" % a["key"])
        ctx = a.get("report_levels") or {}
        frac = a.get("control_sampling_fraction")
        frac_txt = "-" if frac is None else "%.0f%%" % (frac * 100)
        si = a.get("self_intersect") or {}
        wd = a.get("weld_stuck") or {}
        extra = []
        if si:
            bands = si.get("bands") or {}
            extra.append("SI 深穿%s/中%s（%s）" % (
                bands.get("deep", 0), bands.get("mid", 0), si.get("source")))
            if a.get("si_report_consistent") is False:
                extra.append("SI重跑与旧报告判级不一致（报告%s/重跑深%s）" % (
                    (a.get("report_levels") or {}).get("SELF_INTERSECT"),
                    bands.get("deep", 0)))
        if wd.get("triggered"):
            extra.append("WELD 0.5mm 缝 %s 处，件数 %s→%s" % (
                wd.get("seam_pairs", 0), wd.get("components_before"),
                wd.get("components_after_0p5mm")))
        if wd.get("status") == "UNVERIFIED":
            extra.append("当前焊接判据未核验（%s）" % wd["reason"])
        lines.append("判词 %s%s；报告行 %s；候选 %d 条；未提醒件抽查 %s/%s（观测 %s，p=%s）；%s" % (
            a.get("verdict"),
            ("（旧 %s → 当前基线 %s，一致=%s）" % (
                a.get("report_verdict"), a.get("current_verdict"), a.get("report_consistent")))
            if a.get("current_verdict") is not None else "",
            json.dumps(ctx, ensure_ascii=False), len(a["items"]),
            len(a.get("control_parts") or []),
            a.get("parts_total", 0) - a.get("flagged_part_count", 0), frac_txt,
            ("%.3f" % a.get("control_sampling_probability")) if a.get("control_sampling_probability") is not None else "-",
            "；".join(extra) or "无额外判据摘要"))
        gap = _buried_scan_gap(a)
        if gap:
            lines.append("埋入扫描未覆盖或未记录：%s。%s" %
                         ("；".join(gap["details"]), BURIAL_SCAN_GAP_NOTE))
        elif not any(it["rule"] == "BURIED_SHEET" for it in a["items"]):
            lines.extend("埋入扫描：%s" % r["detail"] for r in a["buried_scan_checks"]
                         if r.get("code") == "BURIED_SHEET" and r.get("detail"))
        if not a["items"]:
            lines.append("（无当前提醒候选）")
            lines.append("")
            continue
        lines += ["", "| 标注 | 编号 | 规则 | 证据等级 | 分件/对/面 | 读数 | 位置 |",
                  "|---|---|---|---|---|---|---|"]
        for it in a["items"]:
            rule = it["rule"]
            if rule == "CONTROL":
                who = "#%s" % it["part"]
                reading = "未提醒抽查；%s；%s 面/%s 顶点；p=%s" % (
                    it.get("reason") or it.get("severity"), it.get("faces"),
                    it.get("verts"), it.get("sampling_probability"))
                pos = "@(%s)" % ",".join(str(x) for x in (it.get("center") or [])) if it.get("center") else "-"
            elif rule == "BURIED_SHEET":
                who = "#%s→#%s" % (it["source_part"], it["target_shell"])
                reading = "%s；源 %s 三角" % (buried_readout(it), it.get("source_triangles"))
                pos = "@(%s)" % ",".join(str(x) for x in it["center"])
            elif rule == "SELF_INTERSECT":
                parts = it.get("parts") or []
                who = "/".join("#%s" % p for p in parts) if parts else "-"
                reading = "%s；%s；pen %s mm；out %s mm；面 %s×%s" % (
                    it.get("band"), it.get("type"), it.get("pen_mm"),
                    it.get("out_mm"), it.get("face_a"), it.get("face_b"))
                pos = ("@(%s)" % ",".join(str(x) for x in it["position"])
                       if it.get("position") else "-")
            elif rule == "WELD_STUCK":
                who = "#%s↔#%s" % (it["part_a"], it["part_b"])
                reading = "0.5mm 缝距 %s mm；%s 面/%s 面" % (
                    it.get("gap_mm"), it.get("part_a_faces"), it.get("part_b_faces"))
                pos = "@(%s)" % ",".join(str(x) for x in it["position"])
            else:
                who = "#%s" % it["part"]
                reading = "%s；%s 面/%s 顶点；%s" % (
                    it["reason"], it.get("faces"), it.get("verts"), it.get("topo"))
                pos = "@(%s)" % ",".join(str(x) for x in (it.get("center") or [])) if it.get("center") else "-"
            lbl = it.get("label") or "T/A/?"
            state = it.get("annotation_state")
            if it.get("label") and state and state != "VERIFIED":
                lbl = "%s [%s]" % (lbl, state)
            lines.append("| %s | `%s` | %s | %s | %s | %s | %s |" % (
                lbl, it["id"], rule,
                it.get("evidence_grade", "-"), who, reading, pos))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模候选证据标注表与精确率计分（只读）")
    ap.add_argument("--reports", default=DEFAULT_REPORTS)
    ap.add_argument("--asset-root", default=DEFAULT_ASSET_ROOT)
    ap.add_argument("--labels", default=None,
                    help="JSON: {candidate_id: {label, candidate_ref, annotator, reviewer, review_status, ...}}；仅双人复核 VERIFIED 计分")
    ap.add_argument("--current-reports", default=None,
                    help="当前版本 g1gate 报告目录（与 --reports 旧报告对照，不覆盖历史）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--control-seed", type=int, default=DEFAULT_CONTROL_SEED,
                    help="CONTROL 分层随机抽查种子")
    ap.add_argument("--no-self-intersect", action="store_true",
                    help="跳过整模自交重跑；埋入候选仍做局部参考壳核验")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)
    labels = {}
    if a.labels:
        labels = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    doc = build_sheet(a.reports, a.asset_root, labels=labels, limit=a.limit,
                      control_seed=a.control_seed,
                      self_intersect=not a.no_self_intersect,
                      current_reports_dir=a.current_reports)
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    print("assets=%d part_alerts=%d buried_alerts=%d self_intersect_alerts=%d "
          "weld_alerts=%d control_parts=%d" % (
              doc["counts"]["assets"], doc["counts"]["part_alerts"],
              doc["counts"]["buried_alerts"],
              doc["counts"]["self_intersect_alerts"],
              doc["counts"]["weld_alerts"], doc["counts"]["control_parts"]))
    if doc.get("label_summary"):
        for rule, rec in doc["label_summary"].items():
            if rule == "CONTROL":
                prec = "missed_parts=%d HT_est=%s (unit=part; 不发布整体召回)" % (
                    rec.get("missed_parts", rec["T"]),
                    rec.get("estimated_missed_parts"))
            else:
                prec = "-" if rec["precision"] is None else "%.1f%%" % (rec["precision"] * 100)
            print("%-14s [%s] T=%d A=%d ?=%d 未标=%d precision=%s" % (
                rule, rec.get("stat_unit", "-"), rec["T"], rec["A"], rec["?"],
                rec["unlabeled"], prec))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())