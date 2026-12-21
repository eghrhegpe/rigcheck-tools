# -*- coding: utf-8 -*-
"""whitebox_p2_audit.py — 白模 P2 真值审计、双人一致性与主动复核队列（只读）。

    python diagnostics/experiment/whitebox_p2_audit.py \
        --sheet 白模候选证据标注表.json \
        --labels annotations.json \
        --active-limit 30 \
        --json p2.json --md p2.md

边界：
- 只接受身份匹配且 classify_annotation(rec) == "VERIFIED" 的标签进入精度/召回；
  pending / needs_recheck / 未核验 / 身份不一致均单独计数，不进入指标。
- 规则帧未全部双人复核 VERIFIED 前，正式 precision 保持 null，只给已核验观测值；
  没有真实人工真值时，precision / recall 均为 null。
- 支持 `--labels passA.json --second-labels passB.json` 合并两路独立盲标：
  两人标签一致→reviewed VERIFIED；不一致→needs_recheck（保留双方标签供仲裁/一致性分析）。
- 支持 `--arbitration arbitration.json`：独立第三人记录，字段为
  `{candidate_ref, annotator_label, reviewer_label, arbitrator, final_label, reason, timestamp}`；
  不覆盖原始两路标签，只把有效仲裁合并为最终 VERIFIED 并统计仲裁率/采纳/改判。
- 主动抽样队列只用于发现高信息量样本与误差归因，**不得**直接用于估计总体精确率/患病率；
  CONTROL 是固定概率样本，必须整套复核，不能挑选高信息量子集做 HT 估计。
- 不修改资产、报告、生产检测规则与阈值。
"""

from __future__ import annotations

import argparse
import json
import math
import os as _boot_os
import sys as _boot_sys
import zlib
from collections import Counter, defaultdict
from pathlib import Path

_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

from proc_io import ensure_utf8_stdio, write_json  # noqa: E402
from diagnostics.experiment.whitebox_label_sheet import (  # noqa: E402
    STAT_UNITS, VALID_LABELS, classify_annotation, annotation_label, target_shell_review_issue,
    BURIAL_SCAN_GAP_NOTE, buried_scan_gaps, score_alert_items)

EXPERIMENT = "whitebox_p2_audit"
ACTIVE_SAMPLING_NOTE = (
    "主动抽样按信息量/边界/覆盖缺口选样，只用于误差发现与规则归因；"
    "不得把该队列的命中率当作总体精确率或召回率。总体指标必须使用完整帧或概率样本。")
CONTROL_NOTE = (
    "CONTROL 是固定种子的分层随机样本；HT 漏检估计要求整套 CONTROL 完成双人复核，"
    "不能只挑高信息量子集。")
RECALL_WITHHELD_REASONS = {
    "SELF_INTERSECT": "只列出检测器已报事件，缺少未报缺陷的总体抽样框；主动抽样不能替代概率抽样",
    "BURIED_SHEET": "只列出检测器已报埋入对，缺少未报埋入对的总体抽样框",
    "WELD_STUCK": "只列出 BLOCKED 资产内可合并缝对，缺少未报缝对的总体抽样框",
    "PART_WARN": "分件召回需同时完成全部 PART 提醒与 CONTROL 随机样本复核，见 category_recall.part",
    "PART_SUSPECT": "分件召回需同时完成全部 PART 提醒与 CONTROL 随机样本复核，见 category_recall.part",
    "CONTROL": "CONTROL 本身是漏检估计样本，不是提醒规则",
}


def _thresholds():
    """只读引用生产冻结阈值，用于衡量候选离阈值有多近，不修改任何规则。"""
    from tools.gate import g1gate
    from core.buried_sheet import BURIED_MIN_FRAC

    return {
        "si_shallow_mm": float(g1gate.SI_SHALLOW_MM),
        "si_mid_mm": float(g1gate.SI_MID_MM),
        "si_deep_mm": float(g1gate.SI_DEEP_MM),
        "buried_min_frac": float(BURIED_MIN_FRAC),
        "weld_seam_mm": 0.5,
    }


def _sheet_items(sheet):
    rows = []
    for asset_index, asset in enumerate(sheet.get("assets") or []):
        key = asset.get("key") or asset.get("asset") or ""
        asset_sha = (asset.get("source_mesh_sha256")
                     or (asset.get("face_order") or {}).get("source_sha256"))
        for item in asset.get("items") or []:
            if item.get("id"):
                rows.append({"asset_key": key, "asset": asset,
                             "asset_sha": asset_sha, "asset_index": asset_index, "item": item})
    return rows


def _bind_state(row, rec):
    """返回 (state, reason)。state 比 classify_annotation 多出 UNLABELED / IDENTITY_REJECTED。"""
    item = row["item"]
    if rec is None:
        return "UNLABELED", ""
    if not isinstance(rec, dict):
        return "UNVERIFIED", "not_object"
    if not rec.get("candidate_ref"):
        return "UNVERIFIED", "missing_candidate_ref"
    if rec.get("candidate_ref") != item.get("candidate_ref"):
        return "IDENTITY_REJECTED", "candidate_ref_mismatch"
    if rec.get("candidate_id") not in (None, item.get("id")):
        return "IDENTITY_REJECTED", "candidate_id_mismatch"
    sha = item.get("source_mesh_sha256") or row["asset_sha"]
    if not sha or rec.get("source_mesh_sha256") not in (None, sha):
        return "IDENTITY_REJECTED", "source_mesh_sha256_mismatch"
    state = classify_annotation(rec)
    lbl = rec.get("label")
    if lbl is not None and lbl not in VALID_LABELS:
        return "UNVERIFIED", "invalid_label"
    if state == "VERIFIED" and lbl is None:
        return "UNVERIFIED", "missing_label"
    issue = target_shell_review_issue(item)
    return ("NEEDS_RECHECK", issue) if state == "VERIFIED" and issue else (state, "")


def _wilson(k, n, z=1.96):
    if n <= 0:
        return None
    p = k / float(n)
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _kappa(pairs):
    """pairs: [(annotator_label, reviewer_label)]；返回精确一致率与 Cohen's kappa。"""
    n = len(pairs)
    if not n:
        return {"paired": 0, "agreements": 0, "agreement": None, "kappa": None}
    agree = sum(1 for a, b in pairs if a == b)
    po = agree / float(n)
    ca = Counter(a for a, _ in pairs)
    cb = Counter(b for _, b in pairs)
    pe = sum((ca[k] / float(n)) * (cb[k] / float(n))
             for k in set(ca) | set(cb))
    kappa = None if pe >= 1.0 - 1e-12 else round((po - pe) / (1.0 - pe), 4)
    return {"paired": n, "agreements": agree, "agreement": round(po, 4),
            "kappa": kappa,
            "marginal_annotator": dict(ca), "marginal_reviewer": dict(cb)}


def _audit_frame(rows, labels):
    states = []
    for row in rows:
        item = row["item"]
        cid = item["id"]
        rec = labels.get(cid)
        state, reason = _bind_state(row, rec)
        states.append({"row": row, "id": cid, "rec": rec,
                       "state": state, "reason": reason})
    return states


def _rule_audit(states, thresholds):
    by_rule = defaultdict(lambda: {
        "total": 0, "verified": 0, "T": 0, "A": 0, "?": 0,
        "pending": 0, "needs_recheck": 0, "unverified": 0,
        "identity_rejected": 0, "unlabeled": 0})
    for s in states:
        rule = s["row"]["item"].get("rule") or "UNKNOWN"
        rec = by_rule[rule]
        rec["total"] += 1
        state = s["state"]
        if state == "VERIFIED":
            rec["verified"] += 1
            rec[annotation_label(s["rec"])] += 1
        elif state == "PENDING":
            rec["pending"] += 1
        elif state == "NEEDS_RECHECK":
            rec["needs_recheck"] += 1
        elif state == "IDENTITY_REJECTED":
            rec["identity_rejected"] += 1
        elif state == "UNVERIFIED":
            rec["unverified"] += 1
        else:
            rec["unlabeled"] += 1
    out = {}
    for rule, rec in sorted(by_rule.items()):
        decided = rec["T"] + rec["A"]
        complete = rec["total"] > 0 and rec["verified"] == rec["total"]
        base = dict(rec, stat_unit=STAT_UNITS.get(rule, "unknown"),
                    complete_frame=complete,
                    recall=None,
                    recall_reason=RECALL_WITHHELD_REASONS.get(
                        rule, "缺少可定义召回率的未报缺陷总体抽样框"))
        if rule == "CONTROL":
            out[rule] = dict(base, precision_status="not_applicable_control",
                             precision=None, precision_ci=None,
                             observed_precision=None, observed_precision_ci=None)
            continue
        observed = (rec["T"] / float(decided)) if decided else None
        observed_ci = _wilson(rec["T"], decided)
        precision = observed if complete else None
        out[rule] = dict(
            base,
            precision_status=("ready" if complete and decided else
                              ("no_verified_decision" if complete else
                               ("partial_verified_only" if decided else "no_verified_labels"))),
            precision=precision,
            precision_ci=observed_ci if complete and decided else None,
            observed_precision=round(observed, 4) if observed is not None else None,
            observed_precision_ci=observed_ci,
        )
    return out


def _category_recall(rules, control_score):
    part_rules = {r: rec for r, rec in rules.items() if r.startswith("PART_")}
    control = rules.get("CONTROL")
    base = {
        "stat_unit": "part",
        "estimate_kind": "HT_control_plus_complete_alert_frame",
        "assumption": "全部 PART 提醒与整套 CONTROL 随机样本完成双人复核 VERIFIED；"
                      "CONTROL 只从未提醒分件抽样，与提醒分件不重叠",
    }
    if not part_rules or control is None:
        return dict(base, value=None, status="withheld",
                    reason="缺少 PART 规则或 CONTROL 抽样帧")
    if not all(r["complete_frame"] for r in part_rules.values()):
        return dict(base, value=None, status="withheld",
                    reason="PART 提醒帧尚未全部双人复核 VERIFIED")
    if not control["complete_frame"]:
        return dict(base, value=None, status="withheld",
                    reason="CONTROL 随机样本尚未全部双人复核 VERIFIED")
    if any(r["?"] for r in part_rules.values()) or control["?"]:
        return dict(base, value=None, status="withheld",
                    reason="存在已复核但证据不足的 ? 标签，不能发布召回率")
    ht = control_score.get("estimated_missed_parts")
    if ht is None:
        return dict(base, value=None, status="withheld",
                    reason="CONTROL 入样率或标签未就绪，HT 漏检估计为 null")
    tp = sum(r["T"] for r in part_rules.values())
    denom = tp + float(ht)
    if denom <= 0:
        return dict(base, value=None, status="ready", tp_alert_parts=tp,
                    ht_missed_parts=ht, reason="TP 修正后漏检均为 0，召回率无定义")
    return dict(base, value=round(tp / denom, 4), status="ready",
                tp_alert_parts=tp, ht_missed_parts=ht, reason="")


def _agreement(states):
    pairs, disagreements = [], []
    missing_pair = 0
    for s in states:
        rec = s["rec"]
        if not isinstance(rec, dict) or s["state"] in ("IDENTITY_REJECTED", "UNVERIFIED"):
            continue
        a = rec.get("annotator_label")
        b = rec.get("reviewer_label")
        annotator = str(rec.get("annotator") or "").strip()
        reviewer = str(rec.get("reviewer") or "").strip()
        if a not in VALID_LABELS or b not in VALID_LABELS:
            if rec.get("review_status") in ("reviewed", "needs_recheck"):
                missing_pair += 1
            continue
        if not annotator or not reviewer or annotator.casefold() == reviewer.casefold():
            continue
        row = {"id": s["id"], "rule": s["row"]["item"].get("rule"),
               "candidate_ref": rec.get("candidate_ref"),
               "annotator_label": a, "reviewer_label": b,
               "review_status": rec.get("review_status"),
               "arbitrated": bool(rec.get("arbitration")),
               "final_label": rec.get("label") if rec.get("arbitration") else None}
        pairs.append((a, b, row))
        if a != b:
            disagreements.append(row)
    overall = _kappa([(a, b) for a, b, _ in pairs])
    by_rule = {}
    for rule in sorted({r["rule"] for _, _, r in pairs}):
        sub = [(a, b) for a, b, r in pairs if r["rule"] == rule]
        by_rule[rule] = _kappa(sub)
    return {
        "note": "仅统计携带独立 annotator_label 与 reviewer_label 且复核人不同的记录；"
                "直接 reviewed 但缺独立首轮标签的记录不计入一致性。",
        "records_missing_independent_pair": missing_pair,
        "overall": overall,
        "by_rule": by_rule,
        "disagreements": disagreements,
    }


def _stratum(item, thresholds):
    rule = item.get("rule") or "UNKNOWN"
    if rule == "SELF_INTERSECT":
        return "SELF_INTERSECT/%s/%s" % (
            item.get("type") or "UNKNOWN", item.get("band") or "UNKNOWN")
    if rule == "BURIED_SHEET":
        if target_shell_review_issue(item):
            return "BURIED_SHEET/target_unverified"
        frac = item.get("fraction")
        if not isinstance(frac, (int, float)):
            return "BURIED_SHEET/UNKNOWN"
        b = thresholds["buried_min_frac"]
        if frac < b * 2:
            return "BURIED_SHEET/near_min(<10pct)"
        if frac < 0.30:
            return "BURIED_SHEET/mid(10-30pct)"
        return "BURIED_SHEET/large(>=30pct)"
    if rule == "WELD_STUCK":
        gap = item.get("gap_mm")
        if not isinstance(gap, (int, float)):
            return "WELD_STUCK/UNKNOWN"
        if gap >= 0.45:
            return "WELD_STUCK/near_max(>=0.45mm)"
        if gap >= 0.25:
            return "WELD_STUCK/mid(0.25-0.45mm)"
        return "WELD_STUCK/small(<0.25mm)"
    if rule.startswith("PART_"):
        reason = str(item.get("reason") or "")
        if "碎件" in reason:
            kind = "碎件"
        elif "翻转" in reason:
            kind = "翻转"
        else:
            kind = "其它"
        return "%s/%s/%s" % (rule, item.get("topo") or "UNKNOWN", kind)
    if rule == "CONTROL":
        st = item.get("stratum")
        if isinstance(st, dict):
            return "CONTROL/%s/%s" % (st.get("size_bucket") or "?",
                                      st.get("topo") or "?")
        return "CONTROL/%s" % (item.get("topo") or "UNKNOWN")
    return "%s/UNKNOWN" % rule


def _boundary_score(item, thresholds):
    """0..1：越接近冻结节阈值/分界，人工判断越容易有分歧。"""
    rule = item.get("rule")
    if rule == "SELF_INTERSECT":
        pen = item.get("pen_mm")
        if not isinstance(pen, (int, float)):
            return 0.3, "缺少 pen_mm"
        ts = [thresholds["si_shallow_mm"], thresholds["si_mid_mm"],
              thresholds["si_deep_mm"]]
        near = min(ts, key=lambda t: abs(pen - t))
        rel = abs(pen - near) / max(near, 1e-6)
        score = min(1.0, math.exp(-6.0 * rel) + (0.08 if item.get("band") == "deep" else 0.0))
        return score, "pen %.2fmm 距阈值 %.1fmm（相对差 %.2f）" % (pen, near, rel)
    if rule == "BURIED_SHEET":
        issue = target_shell_review_issue(item)
        if issue:
            return 1.0, "先核验参考壳：" + issue
        frac = item.get("fraction")
        if not isinstance(frac, (int, float)):
            return 0.3, "缺少 fraction"
        b = thresholds["buried_min_frac"]
        rel = abs(frac - b) / max(b, 1e-6)
        return min(1.0, math.exp(-3.0 * rel)), "fraction %.3f 距阈值 %.2f" % (frac, b)
    if rule == "WELD_STUCK":
        gap = item.get("gap_mm")
        if not isinstance(gap, (int, float)):
            return 0.3, "缺少 gap_mm"
        lim = thresholds["weld_seam_mm"]
        rel = abs(lim - gap) / lim
        return min(1.0, math.exp(-4.0 * rel)), "gap %.2fmm 距上限 %.2fmm" % (gap, lim)
    if rule and rule.startswith("PART_"):
        reason = str(item.get("reason") or "")
        hole = item.get("hole_ratio")
        if "碎件" in reason and isinstance(hole, (int, float)):
            rel = abs(hole - 0.5) / 0.5
            return min(1.0, math.exp(-4.0 * rel)), "碎件 hole_ratio %.2f 距 0.50" % hole
        if "翻转" in reason:
            return 0.45, "翻转面片计数需目检"
        return 0.25, "非边界型分件提醒"
    return 0.30, "无阈值读数"


def _active_queue(states, thresholds, limit=30, seed="20261221"):
    strata_total = Counter()
    strata_verified = Counter()
    for s in states:
        st = _stratum(s["row"]["item"], thresholds)
        strata_total[st] += 1
        if s["state"] == "VERIFIED":
            strata_verified[st] += 1
    max_rarity = max((1.0 / math.sqrt(max(1, n)) for n in strata_total.values()), default=1.0)
    grade_unc = {"UNLOCATED": 1.0, "PART_ONLY": 0.70, "APPROX": 0.55, "EXACT": 0.30}
    candidates = []
    adjudication = []
    for s in states:
        item = s["row"]["item"]
        rule = item.get("rule") or "UNKNOWN"
        if s["state"] == "NEEDS_RECHECK":
            rec = s["rec"] if isinstance(s["rec"], dict) else {}
            adjudication.append({
                "id": s["id"], "rule": rule,
                "candidate_ref": item.get("candidate_ref"),
                "annotator_label": rec.get("annotator_label"),
                "reviewer_label": rec.get("reviewer_label"),
                "reason": s["reason"] or "needs_recheck：标注人与复核人未一致或证据不足",
            })
            continue
        if s["state"] != "UNLABELED" or rule == "CONTROL":
            continue
        st = _stratum(item, thresholds)
        grade = item.get("evidence_grade") or "UNLOCATED"
        unc = grade_unc.get(grade, 0.60)
        bscore, breason = _boundary_score(item, thresholds)
        rarity = (1.0 / math.sqrt(max(1, strata_total[st]))) / max_rarity
        verified_n = strata_verified[st]
        coverage_gap = 1.0 / (1.0 + verified_n)
        base = 0.45 * unc + 0.35 * bscore + 0.20 * rarity
        candidates.append({
            "id": s["id"], "rule": rule, "stratum": st,
            "evidence_grade": grade, "candidate_ref": item.get("candidate_ref"),
            "source_mesh_sha256": item.get("source_mesh_sha256") or s["row"]["asset_sha"],
            "base_score": round(base, 4),
            "coverage_gap": round(coverage_gap, 4),
            "stratum_total": strata_total[st],
            "stratum_verified": verified_n,
            "boundary_score": round(bscore, 4),
            "reasons": [
                "evidence_grade=%s" % grade,
                breason,
                "stratum=%s 已核验 %d/%d" % (st, verified_n, strata_total[st]),
            ],
        })
    candidates.sort(key=lambda c: (
        -c["base_score"],
        zlib.crc32((c["id"] + "|" + str(seed)).encode("utf-8")),
        c["id"]))
    selected = []
    used = Counter()
    remaining = candidates[:]
    while limit > 0 and remaining and len(selected) < limit:
        best_i, best_val = 0, -1.0
        for i, c in enumerate(remaining):
            val = c["base_score"] * c["coverage_gap"] / (1.0 + 0.75 * used[c["stratum"]])
            if val > best_val + 1e-12:
                best_i, best_val = i, val
        pick = remaining.pop(best_i)
        pick = dict(pick, priority=round(best_val, 4),
                    stratum_selected_before=used[pick["stratum"]])
        selected.append(pick)
        used[pick["stratum"]] += 1
    control_items = [s["row"]["item"] for s in states
                     if s["row"]["item"].get("rule") == "CONTROL"]
    control_verified = sum(1 for s in states
                           if s["row"]["item"].get("rule") == "CONTROL"
                           and s["state"] == "VERIFIED")
    return {
        "limit": limit, "seed": str(seed), "queued": len(candidates),
        "selected": selected,
        "adjudication_queue": adjudication,
        "control_sampling": {
            "total": len(control_items), "verified": control_verified,
            "unlabeled": len(control_items) - control_verified,
            "note": CONTROL_NOTE,
            "sampling_probabilities": sorted({
                item.get("sampling_probability") for item in control_items
                if isinstance(item.get("sampling_probability"), (int, float))}),
        },
        "note": ACTIVE_SAMPLING_NOTE,
    }


def _error_attribution(states, thresholds):
    groups = {}
    for s in states:
        if s["state"] != "VERIFIED":
            continue
        lbl = annotation_label(s["rec"])
        if lbl not in VALID_LABELS:
            continue
        item = s["row"]["item"]
        st = _stratum(item, thresholds)
        g = groups.setdefault(st, {"rule": item.get("rule"), "stratum": st,
                                   "T": 0, "A": 0, "?": 0})
        g[lbl] += 1
    out = []
    for g in groups.values():
        decided = g["T"] + g["A"]
        g["decided"] = decided
        g["false_positive_rate_observed"] = (
            round(g["A"] / float(decided), 4) if decided else None)
        out.append(g)
    out.sort(key=lambda g: (g["rule"] or "", -(g["A"] + g["T"]), g["stratum"]))
    return out


def merge_pass_labels(sheet, pass_a, pass_b):
    """合并两路独立盲标 export（各自工作台 --out）：一致→reviewed，不一致→needs_recheck。"""
    if not pass_b:
        return pass_a, {"merged": False}
    rows = {r["item"]["id"]: r for r in _sheet_items(sheet)}
    out = dict(pass_a)
    stats = {"merged": True, "paired_candidates": 0, "agreed_verified": 0,
             "disagreed_needs_recheck": 0, "single_pass_only": 0,
             "identity_conflict": 0}
    for cid in set(pass_a) | set(pass_b):
        a, b = pass_a.get(cid), pass_b.get(cid)
        if a is None or b is None:
            out[cid] = a if a is not None else b
            stats["single_pass_only"] += 1
            continue
        stats["paired_candidates"] += 1
        if not isinstance(a, dict) or not isinstance(b, dict):
            out[cid] = a if isinstance(a, dict) else b
            continue
        if (a.get("review_status") == "reviewed" and a.get("reviewer")) or (
                b.get("review_status") == "reviewed" and b.get("reviewer")):
            out[cid] = a if (a.get("review_status") == "reviewed"
                             and a.get("reviewer")) else b
            continue
        row = rows.get(cid)
        item = row["item"] if row else {}
        sha = row["asset_sha"] if row else None

        def _matches(rec):
            return (rec.get("candidate_ref") == item.get("candidate_ref")
                    and rec.get("candidate_id") in (None, cid)
                    and (not sha or rec.get("source_mesh_sha256") in (None, sha)))

        if not (_matches(a) and _matches(b)):
            bad = dict(a)
            bad["candidate_ref"] = "__two_pass_identity_conflict__"
            out[cid] = bad
            stats["identity_conflict"] += 1
            continue
        name_a = str(a.get("annotator") or "").strip()
        name_b = str(b.get("annotator") or "").strip()
        if not name_a or not name_b or name_a.casefold() == name_b.casefold():
            out[cid] = a
            continue
        la, lb = a.get("label"), b.get("label")
        agree = la in VALID_LABELS and la == lb
        merged = dict(a)
        merged.update({
            "annotator": name_a, "reviewer": name_b,
            "annotator_label": la if la in VALID_LABELS else "",
            "reviewer_label": lb if lb in VALID_LABELS else "",
            "label": la,
            "review_status": "reviewed" if agree else "needs_recheck",
            "reviewed_at": b.get("reviewed_at") or a.get("reviewed_at") or "",
            "evidence": sorted(set(a.get("evidence") or []) | set(b.get("evidence") or [])),
            "basis": "；".join(x for x in [a.get("basis"), b.get("basis")] if x),
        })
        out[cid] = merged
        if agree:
            stats["agreed_verified"] += 1
        else:
            stats["disagreed_needs_recheck"] += 1
    return out, stats


ARBITRATION_FIELDS = ("candidate_ref", "annotator_label", "reviewer_label",
                      "arbitrator", "final_label", "reason", "timestamp")


def _iter_arbitrations(raw):
    """接受 list[record] 或 {candidate_id: record}；也接受单条记录。"""
    if raw is None:
        return []
    if isinstance(raw, dict):
        if "candidate_ref" in raw or "final_label" in raw:
            return [raw]
        out = []
        for key, val in raw.items():
            if isinstance(val, dict):
                rec = dict(val)
                rec.setdefault("candidate_id", key)
                out.append(rec)
            else:
                out.append(val)
        return out
    if isinstance(raw, list):
        return list(raw)
    return [raw]


def apply_arbitrations(sheet, states, raw):
    """将独立第三方仲裁记录合并到两路分歧样本；不覆盖原始两路标签。"""
    rows = {s["id"]: s["row"] for s in states}
    by_ref = defaultdict(list)
    for s in states:
        ref = s["row"]["item"].get("candidate_ref")
        if ref:
            by_ref[ref].append(s["id"])
    by_id = {s["id"]: s for s in states}
    updated = {s["id"]: dict(s) for s in states}
    stats = {"submitted": 0, "applied": 0, "rejected": 0,
             "adopted_annotator": 0, "adopted_reviewer": 0, "third_label": 0,
             "changed_vs_annotator": 0, "changed_vs_reviewer": 0,
             "applied_records": [], "errors": []}
    seen = set()
    if raw is None:
        stats["not_submitted"] = True
        return list(updated.values()), stats
    for idx, arb in enumerate(_iter_arbitrations(raw)):
        stats["submitted"] += 1

        def _reject(reason, cid=None, ref=None):
            stats["rejected"] += 1
            stats["errors"].append({"index": idx, "candidate_id": cid,
                                    "candidate_ref": ref, "reason": reason})

        if not isinstance(arb, dict):
            _reject("not_object")
            continue
        cref = arb.get("candidate_ref")
        cid = arb.get("candidate_id") or arb.get("id")
        if cid not in rows and cref:
            matches = by_ref.get(cref) or []
            if len(matches) == 1:
                cid = matches[0]
        if cid not in rows:
            _reject("unknown_candidate", cid, cref)
            continue
        row = rows[cid]
        item = row["item"]
        if not cref or cref != item.get("candidate_ref"):
            _reject("candidate_ref_mismatch", cid, cref)
            continue
        if cid in seen:
            _reject("duplicate_arbitration", cid, cref)
            continue
        state = by_id[cid]
        if state["state"] != "NEEDS_RECHECK":
            _reject("not_needs_recheck", cid, cref)
            continue
        if target_shell_review_issue(item):
            _reject("target_shell_unverified", cid, cref)
            continue
        rec = state["rec"] if isinstance(state["rec"], dict) else {}
        a = arb.get("annotator_label")
        b = arb.get("reviewer_label")
        final = arb.get("final_label")
        if a not in VALID_LABELS or b not in VALID_LABELS or final not in VALID_LABELS:
            _reject("invalid_label", cid, cref)
            continue
        if a == b:
            _reject("not_a_disagreement", cid, cref)
            continue
        if rec.get("annotator_label") != a or rec.get("reviewer_label") != b:
            _reject("labels_mismatch_with_source", cid, cref)
            continue
        ann = str(rec.get("annotator") or "").strip()
        rev = str(rec.get("reviewer") or "").strip()
        arbiter = str(arb.get("arbitrator") or "").strip()
        if (not ann or not rev or ann.casefold() == rev.casefold()
                or not arbiter
                or arbiter.casefold() in (ann.casefold(), rev.casefold())):
            _reject("arbitrator_must_be_third_party", cid, cref)
            continue
        reason = str(arb.get("reason") or "").strip()
        timestamp = str(arb.get("timestamp") or "").strip()
        if not reason or not timestamp:
            _reject("missing_reason_or_timestamp", cid, cref)
            continue
        record = {
            "candidate_ref": cref,
            "annotator_label": a,
            "reviewer_label": b,
            "arbitrator": arbiter,
            "final_label": final,
            "reason": reason,
            "timestamp": timestamp,
        }
        resolved = dict(rec)
        resolved.update({
            "label": final,
            "review_status": "reviewed",
            "label_source": "arbitration",
            "arbitration": record,
        })
        updated[cid] = {"row": row, "id": cid, "rec": resolved,
                        "state": "VERIFIED", "reason": "arbitrated"}
        seen.add(cid)
        stats["applied"] += 1
        if final == a:
            stats["adopted_annotator"] += 1
        elif final == b:
            stats["adopted_reviewer"] += 1
        else:
            stats["third_label"] += 1
        if final != a:
            stats["changed_vs_annotator"] += 1
        if final != b:
            stats["changed_vs_reviewer"] += 1
        stats["applied_records"].append(dict(
            record, candidate_id=cid, rule=item.get("rule")))
    return list(updated.values()), stats


def _shell_outcomes(total, passed, reasons):
    anomaly = reasons.get("target_self_intersection_evidence", 0)
    return {"conclusive": passed + anomaly, "anomaly": anomaly,
            "inconclusive": total - passed - anomaly}


def _buried_target_coverage(rows):
    """Describe the current candidate frame, independently of human labels."""
    def reading(item):
        value = item.get("fraction")
        if type(value) in (int, float) and 0 <= value <= 1:
            return value
        return None

    def band(frac):
        if frac is None:
            return "unknown"
        if frac < 0.10:
            return "below_10pct"
        return "below_30pct" if frac < 0.30 else "at_least_30pct"

    def counts(values):
        tally = Counter(values)
        passed = tally.pop(None, 0)
        total = passed + sum(tally.values())
        return {"total": total, "passed": passed, "reasons": dict(sorted(tally.items())),
                **_shell_outcomes(total, passed, tally)}

    candidates = defaultdict(list)
    shells = defaultdict(list)
    missing = 0
    for row in rows:
        item = row["item"]
        if item.get("rule") != "BURIED_SHEET":
            continue
        frac = reading(item)
        issue = target_shell_review_issue(item)
        target = item.get("target_shell")
        item_sha = item.get("source_mesh_sha256")
        asset_sha = row["asset_sha"]
        source_sha = item_sha or asset_sha
        identity_conflict = asset_sha and item_sha and asset_sha != item_sha
        if identity_conflict:
            issue = "target_shell_identity_mismatch"
        identifiable = (type(target) is int and target >= 0
                        and isinstance(source_sha, str) and bool(source_sha)
                        and not identity_conflict)
        if not identifiable and issue is None:
            issue = "target_shell_identity_missing"
        candidates[band(frac)].append(issue)
        if not identifiable:
            missing += 1
            continue
        shells[row["asset_index"], source_sha, target].append((frac, issue))

    shell_bands = defaultdict(list)
    for members in shells.values():
        readings = [frac for frac, _ in members if frac is not None]
        issues = {issue for _, issue in members}
        shell_bands[band(max(readings, default=None))].append(
            next(iter(issues)) if len(issues) == 1 else "conflicting_shell_audit")

    return {
        "candidate_pairs": counts(v for group in candidates.values() for v in group),
        "referenced_shells": counts(v for group in shell_bands.values() for v in group),
        "candidates_without_shell_id": missing,
        "bands": {key: {"candidate_pairs": counts(candidates[key]),
                        "referenced_shells": counts(shell_bands[key])}
                  for key in ("below_10pct", "below_30pct", "at_least_30pct", "unknown")},
    }


def build_audit(sheet, labels=None, second_labels=None, arbitration=None,
                active_limit=30, seed="20261221"):
    labels, merge_stats = merge_pass_labels(sheet, labels or {}, second_labels or {})
    thresholds = _thresholds()
    rows = _sheet_items(sheet)
    states = _audit_frame(rows, labels)
    states, arbitration_stats = apply_arbitrations(sheet, states, arbitration)
    rules = _rule_audit(states, thresholds)
    # 只有身份/引用一致且仍属 VERIFIED/PENDING/NEEDS_RECHECK 的记录交给 score_alert_items；
    # 身份拒绝/未核验记录故意省略，让 CONTROL HT 因 unlabeled 而保持 null。
    scoring_labels = {
        s["id"]: s["rec"] for s in states
        if s["state"] in ("VERIFIED", "PENDING", "NEEDS_RECHECK")
        and isinstance(s["rec"], dict)
    }
    control_items = [s["row"]["item"] for s in states
                     if s["row"]["item"].get("rule") == "CONTROL"]
    control_score = (score_alert_items(control_items, scoring_labels).get("CONTROL")
                     if control_items else None)
    if control_score is not None and "CONTROL" in rules:
        rules["CONTROL"].update({
            "missed_parts": control_score.get("missed_parts"),
            "estimated_missed_parts": control_score.get("estimated_missed_parts"),
            "estimated_missed_defects": control_score.get("estimated_missed_defects"),
            "ht_status": ("ready" if control_score.get("estimated_missed_parts") is not None
                          else ("no_verified_labels" if not control_score.get("T")
                                and not control_score.get("A")
                                and not control_score.get("?")
                                and not control_score.get("pending")
                                and not control_score.get("needs_recheck")
                                and not control_score.get("unverified") else "withheld")),
            "ht_withheld_reason": control_score.get("overall_recall_withheld_reason"),
        })
    recall = _category_recall(rules, control_score or {})
    agreement = _agreement(states)
    disputes = len(agreement.get("disagreements") or [])
    arbitration_stats["disagreements_total"] = disputes
    arbitration_stats["arbitration_rate"] = (
        round(arbitration_stats["applied"] / float(disputes), 4) if disputes else None)
    frame = {
        "candidates": len(states),
        "verified": sum(1 for s in states if s["state"] == "VERIFIED"),
        "pending": sum(1 for s in states if s["state"] == "PENDING"),
        "needs_recheck": sum(1 for s in states if s["state"] == "NEEDS_RECHECK"),
        "unverified": sum(1 for s in states if s["state"] == "UNVERIFIED"),
        "identity_rejected": sum(1 for s in states if s["state"] == "IDENTITY_REJECTED"),
        "unlabeled": sum(1 for s in states if s["state"] == "UNLABELED"),
        "official_metrics_ready": bool(states) and all(
            s["state"] == "VERIFIED" for s in states),
    }
    return {
        "experiment": EXPERIMENT,
        "version": 1,
        "thresholds_readonly": thresholds,
        "buried_target_coverage": _buried_target_coverage(rows),
        "buried_scan_gaps": buried_scan_gaps(sheet),
        "frame": frame,
        "label_merge": merge_stats,
        "rules": rules,
        "category_recall": {"part": recall},
        "agreement": agreement,
        "arbitration": arbitration_stats,
        "error_attribution": _error_attribution(states, thresholds),
        "active_sampling": _active_queue(states, thresholds,
                                         limit=active_limit, seed=seed),
        "boundaries": [
            "生产 if 规则与阈值冻结；旧报告不改写",
            "只有身份匹配且双人独立复核 VERIFIED 的标签进入统计",
            "没有人工真值时 precision / recall 为 null；不宣称检测质量已验证",
            "主动抽样队列不用于无偏总体指标；CONTROL 必须整套复核",
        ],
    }


def _fmt_pct(v):
    return "—" if v is None else "%.1f%%" % (v * 100.0)


def _buried_coverage_lines(coverage):
    def readout(cell):
        passed, total = cell["passed"], cell["total"]
        if not total:
            return "不适用（0 条）"
        result = _shell_outcomes(total, passed, cell["reasons"])
        return ("有结论 %d/%d；通过 %d；异常 %d；无结论 %d" %
                (result["conclusive"], total, passed, result["anomaly"], result["inconclusive"]))

    sides = ("candidate_pairs", "referenced_shells")
    lines = ["", "## 埋入候选参考壳核验覆盖", "",
             "只统计本表已报候选。按存档采样比例分带；同一资产记录内复用壳编号，"
             "同一壳按其候选的最大存档比例入带。高比例壳优先获核验额度。",
             "通过仅代表参考壳局部自交检查通过，不代表全资产、闭壳证明或检测准确率。", "",
             "有结论 = 局部通过或查出异常；查出异常并不表示已穷尽扫描。旧表无记录不等于未执行。", "",
             "| 存档采样比例 | 候选对（按自身比例） | 引用参考壳（按最大候选比例） |",
             "|---|---|---|"]
    labels = {"below_10pct": "<10%", "below_30pct": "10%–<30%",
              "at_least_30pct": "≥30%", "unknown": "不明"}
    for key, cells in [("合计", coverage), *coverage["bands"].items()]:
        lines.append("| %s | %s | %s |" % (labels.get(key, key), *(readout(cells[k]) for k in sides)))
    lines += ["", "- 壳身份缺失或冲突的候选：%d（仍计入候选对）。" %
              coverage["candidates_without_shell_id"]]
    reason_labels = {
        "target_audit_asset_budget": "资产额度已用完（未查）",
        "target_triangle_limit": "超过规模上限（未查）",
        "target_audit_budget": "局部检查未完成（超预算）",
        "target_audit_missing": "旧表缺核验结果",
        "target_self_intersection_evidence": "发现自交、接触或退化证据",
        "conflicting_shell_audit": "同壳核验结果不一致",
        "target_shell_identity_missing": "缺少壳定位或来源标识",
        "target_shell_identity_mismatch": "候选与资产的来源标识冲突",
    }
    for key, title in zip(sides, ("候选对", "参考壳")):
        reasons = coverage[key]["reasons"]
        if reasons:
            lines.append(f"- {title}未通过或未核验原因：" +
                         "；".join(f"{reason_labels.get(reason, reason)}={n}"
                                  for reason, n in reasons.items()) + "。")
    return lines


def to_markdown(doc):
    f = doc["frame"]
    lines = ["# 白模 P2 真值审计与主动复核队列", "",
             "- 候选 %d；VERIFIED %d；pending %d；needs_recheck %d；未核验 %d；"
             "身份拒绝 %d；未标 %d" % (
                 f["candidates"], f["verified"], f["pending"], f["needs_recheck"],
                 f["unverified"], f["identity_rejected"], f["unlabeled"]),
             "- 边界：生产规则/阈值冻结；只有双人独立复核 VERIFIED 进入统计；"
             "没有真实人工真值时 precision / recall 为 null。"]
    mg = doc.get("label_merge") or {}
    if mg.get("merged"):
        lines.append("- 双路独立盲标合并：配对 %d；一致 VERIFIED %d；分歧待复核 %d；"
                     "仅单路 %d；身份冲突 %d" % (
                         mg.get("paired_candidates", 0), mg.get("agreed_verified", 0),
                         mg.get("disagreed_needs_recheck", 0),
                         mg.get("single_pass_only", 0), mg.get("identity_conflict", 0)))
    lines += ["",
             "## 1. 分规则真值进度与精确率", "",
             "| 规则 | 总数 | 已复核 | T | A | ? | pending | 待复核 | 未核验 | 身份拒绝 | 未标 | 精确率状态 | 正式精确率(95%CI) | 已核验观测值 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for rule, r in doc["rules"].items():
        if r["precision"] is not None:
            p = "%s %s" % (_fmt_pct(r["precision"]), r.get("precision_ci") or "")
        else:
            p = "—"
        obs = _fmt_pct(r.get("observed_precision"))
        if r.get("observed_precision_ci"):
            obs += " %s" % r["observed_precision_ci"]
        lines.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d | %d | %d | %s | %s | %s |" % (
            rule, r["total"], r["verified"], r["T"], r["A"], r["?"],
            r["pending"], r["needs_recheck"], r["unverified"],
            r["identity_rejected"], r["unlabeled"], r["precision_status"], p, obs))
    lines += ["", "## 2. 类别召回", ""]
    for cat, r in doc["category_recall"].items():
        if r.get("value") is not None:
            txt = "%.1f%%（TP=%s，HT 估计漏检=%s）" % (
                r["value"] * 100.0, r.get("tp_alert_parts"), r.get("ht_missed_parts"))
        else:
            txt = "暂不发布（%s）" % (r.get("reason") or "未就绪")
        lines.append("- **%s**：%s" % (cat, txt))
    lines += ["- 其它规则：缺少未报缺陷总体抽样框，召回率保持 null；主动抽样不能替代概率抽样。", ""]
    ag = doc["agreement"]
    ov = ag["overall"]
    lines += ["## 3. 双人独立标注一致性", "",
              "- 可配对记录 %d；一致 %d；一致率 %s；Cohen's kappa %s；缺独立首轮标签的已复核记录 %d" % (
                  ov["paired"], ov["agreements"], _fmt_pct(ov["agreement"]),
                  "—" if ov["kappa"] is None else ov["kappa"],
                  ag["records_missing_independent_pair"])]
    for rule, k in ag["by_rule"].items():
        lines.append("- %s：pair=%d，一致率 %s，kappa %s" % (
            rule, k["paired"], _fmt_pct(k["agreement"]),
            "—" if k["kappa"] is None else k["kappa"]))
    if ag["disagreements"]:
        lines += ["", "| 分歧候选 | 规则 | 标注人标签 | 复核人标签 |", "|---|---|---|---|"]
        for d in ag["disagreements"][:50]:
            lines.append("| `%s` | %s | %s | %s |" % (
                d["id"], d["rule"], d["annotator_label"], d["reviewer_label"]))
    arb = doc.get("arbitration") or {}
    lines += ["", "## 4. 第三人仲裁记录", ""]
    if arb.get("submitted"):
        lines += [
            "- 提交 %d；生效 %d；驳回 %d；双人分歧 %d；仲裁覆盖率 %s" % (
                arb.get("submitted", 0), arb.get("applied", 0),
                arb.get("rejected", 0), arb.get("disagreements_total", 0),
                _fmt_pct(arb.get("arbitration_rate"))),
            "- 采纳标注人 %d；采纳复核人 %d；第三方新标签 %d；改判（相对标注人 %d / 相对复核人 %d）" % (
                arb.get("adopted_annotator", 0), arb.get("adopted_reviewer", 0),
                arb.get("third_label", 0), arb.get("changed_vs_annotator", 0),
                arb.get("changed_vs_reviewer", 0)),
        ]
        if arb.get("applied_records"):
            lines += ["", "| 候选 | 规则 | 标注人 | 复核人 | 仲裁人 | 最终标签 | 理由 | 时间 |",
                      "|---|---|---|---|---|---|---|---|"]
            for rec in arb["applied_records"][:50]:
                lines.append("| `%s` | %s | %s | %s | %s | %s | %s | %s |" % (
                    rec.get("candidate_id"), rec.get("rule"),
                    rec.get("annotator_label"), rec.get("reviewer_label"),
                    rec.get("arbitrator"), rec.get("final_label"),
                    rec.get("reason"), rec.get("timestamp")))
        if arb.get("errors"):
            lines += ["", "**被驳回的仲裁记录**："]
            for e in arb["errors"][:20]:
                lines.append("- `%s`：%s" % (
                    e.get("candidate_id") or e.get("candidate_ref") or "?",
                    e.get("reason")))
    else:
        lines.append("暂无仲裁记录（分歧保留在原两路标签与 needs_recheck 队列中）。")
    lines += ["", "## 5. 误差归因（已复核样本，按几何分层）", ""]
    if doc["error_attribution"]:
        lines += ["| 规则 | 分层 | T | A | ? | 已决定 | 观测误报率 |",
                  "|---|---|---|---|---|---|---|"]
        for g in doc["error_attribution"]:
            lines.append("| %s | %s | %d | %d | %d | %d | %s |" % (
                g["rule"], g["stratum"], g["T"], g["A"], g["?"],
                g["decided"], _fmt_pct(g.get("false_positive_rate_observed"))))
    else:
        lines.append("暂无已双人复核样本，无法归因。")
    act = doc["active_sampling"]
    lines += ["", "## 6. 下一批主动复核队列（仅用于误差发现）", "",
              "- %s" % act["note"], "- %s" % act["control_sampling"]["note"],
              "- CONTROL 进度：%d/%d 已复核" % (
                  act["control_sampling"]["verified"], act["control_sampling"]["total"]),
              "- 待仲裁/待复核（needs_recheck）：%d 条" % len(act["adjudication_queue"]), ""]
    if act["selected"]:
        lines += ["| 优先级 | 候选 | 规则 | 分层 | 证据等级 | 已核验/分层总数 | 选择理由 |",
                  "|---|---|---|---|---|---|---|"]
        for c in act["selected"]:
            lines.append("| %.3f | `%s` | %s | %s | %s | %d/%d | %s |" % (
                c["priority"], c["id"], c["rule"], c["stratum"],
                c["evidence_grade"], c["stratum_verified"], c["stratum_total"],
                "；".join(c["reasons"])))
    else:
        lines.append("当前没有可进入主动队列的未标提醒候选。")
    if act["adjudication_queue"]:
        lines += ["", "### 待复核/仲裁", ""]
        for a in act["adjudication_queue"][:30]:
            lines.append("- `%s`（%s）：%s / %s" % (
                a["id"], a["rule"], a.get("annotator_label") or "—",
                a.get("reviewer_label") or "—"))
    if doc.get("buried_scan_gaps"):
        lines += ["", "## 埋入扫描缺口（资产级）", "", BURIAL_SCAN_GAP_NOTE,
                  "候选复核完成仅适用于已生成的候选，不代表扫描覆盖完整。", ""]
        lines.extend("- %s（%s）：%s" % (gap["asset"], gap["status"], "；".join(gap["details"]))
                     for gap in doc["buried_scan_gaps"])
    if "buried_target_coverage" in doc:
        lines += _buried_coverage_lines(doc["buried_target_coverage"])
    lines += ["", "## 7. 边界声明", ""]
    lines += ["- %s" % b for b in doc["boundaries"]]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模 P2 真值审计、一致性与主动抽样队列（只读）")
    ap.add_argument("--sheet", required=True, help="whitebox_label_sheet.py 输出的 JSON")
    ap.add_argument("--labels", default=None, help="工作台导出的标注 JSON（可选）")
    ap.add_argument("--second-labels", default=None,
                    help="第二路独立盲标 export（各自 --out 导出）；合并为 reviewed/needs_recheck")
    ap.add_argument("--arbitration", default=None,
                    help="独立第三人仲裁 JSON（list 或 {candidate_id: record}）")
    ap.add_argument("--active-limit", type=int, default=30,
                    help="主动复核队列条数（0=不生成队列）")
    ap.add_argument("--seed", default="20261221", help="主动队列同分时的稳定排序种子")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--md", dest="md_out", default=None)
    a = ap.parse_args(argv)
    sheet = json.loads(Path(a.sheet).read_text(encoding="utf-8"))
    labels = {}
    if a.labels:
        labels = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    second = {}
    if a.second_labels:
        second = json.loads(Path(a.second_labels).read_text(encoding="utf-8"))
    arbitration = None
    if a.arbitration:
        arbitration = json.loads(Path(a.arbitration).read_text(encoding="utf-8"))
    doc = build_audit(sheet, labels, second_labels=second, arbitration=arbitration,
                      active_limit=a.active_limit, seed=a.seed)
    if a.json_out:
        write_json(a.json_out, doc, indent=1)
        print("json → %s" % a.json_out)
    if a.md_out:
        Path(a.md_out).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md_out)
    f = doc["frame"]
    act = doc["active_sampling"]
    print("candidates=%d verified=%d pending=%d needs_recheck=%d unlabeled=%d "
          "active_queued=%d active_selected=%d" % (
              f["candidates"], f["verified"], f["pending"], f["needs_recheck"],
              f["unlabeled"], act["queued"], len(act["selected"])))
    if not a.json_out and not a.md_out:
        print(json.dumps({"frame": f, "rules": doc["rules"],
                          "buried_target_coverage": doc["buried_target_coverage"],
                          "buried_scan_gaps": doc["buried_scan_gaps"]},
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())