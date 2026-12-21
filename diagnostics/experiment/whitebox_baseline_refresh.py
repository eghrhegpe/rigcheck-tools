# -*- coding: utf-8 -*-
"""whitebox_baseline_refresh.py — 用当前检测器刷新 22 份历史 g1gate 报告并做新旧判词对照（只读旧报告）。

    python diagnostics/experiment/whitebox_baseline_refresh.py \
        --reports /home/user/dev/rigcheck-reports/gate \
        --asset-root /home/user/dev/AI-3d-model-library \
        --out-reports /home/user/dev/rigcheck-reports/gate-current-2026-12-21 \
        --json out.json --md out.md

## 为什么

历史报告（g1gate_rev=5）由旧检测器生成，而当前检测器口径已变化（例如 SELF_INTERSECT
的有符号深度/分类边界）。用旧判词评价当前规则，会把旧误报算成新误报、旧正确算成新正确。
本工具：

1. 只读取旧 `*_g1gate.json` 报告，不覆盖；把当前 `g1gate.gate`（并应用与旧报告一致的
   `--require-structure` 严格模式）结果写到独立 `--out-reports` 目录，保持相对路径。
2. 对每个资产记录完整 SHA256（并核对旧报告 `src_sha` 前缀是否仍匹配）、当前检测器
   版本（G1GATE_REV、git commit/dirty、关键检测源码 SHA256）。
3. 生成新旧判词对照：总判词、`SELF_INTERSECT`、`WELD_STUCK` 的 level/exec/detail，
   分别标出 `level_changed` / `detail_changed` / `verdict_changed`，并给资产打
   `drift_reasons`（旧报告与当前检测器不一致的口径漂移）。

不改旧报告、不改生产规则与阈值。
"""

from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import contextlib
import hashlib
import io
import json
import subprocess
from pathlib import Path

EXPERIMENT = "whitebox_baseline_refresh"
DEFAULT_REPORTS = "/home/user/dev/rigcheck-reports/gate"
DEFAULT_ASSET_ROOT = "/home/user/dev/AI-3d-model-library"
TARGET_RULES = ("SELF_INTERSECT", "WELD_STUCK")
DETECTOR_FILES = (
    "tools/gate/g1gate.py",
    "core/self_intersect.py",
    "core/buried_sheet.py",
    "core/part_peek.py",
    "core/mesh_topology.py",
)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_output(root, *args):
    try:
        return subprocess.check_output(
            ["git", "-C", str(root), *args],
            stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def detector_provenance(repo_root=None, g1gate_rev=None):
    """当前检测器版本指纹（git + 关键检测文件 SHA256）。"""
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
    commit = _git_output(root, "rev-parse", "HEAD") or ""
    st = _git_output(root, "status", "--porcelain")
    dirty = bool(st.strip()) if st is not None else None
    hashes = {}
    for rel in DETECTOR_FILES:
        p = root / rel
        hashes[rel] = _sha256_file(p) if p.exists() else None
    return {
        "repo_root": str(root),
        "git_commit": commit or None,
        "git_dirty": dirty,
        "g1gate_rev": g1gate_rev,
        "source_sha256": hashes,
    }


def report_file_assets(reports_dir):
    """只取旧 g1gate 报告（不碰同目录可能存在的 s3gate 等旧版报告）。"""
    out = []
    for p in sorted(Path(reports_dir).glob("*/*_g1gate.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("file"):
            out.append((p, d))
    return out


def _checks_map(doc):
    return {c.get("code"): c for c in (doc.get("checks") or [])
            if isinstance(c, dict) and c.get("code")}


def _row_view(doc, code):
    c = _checks_map(doc).get(code)
    if c is None:
        return {"level": None, "exec": None, "detail": None, "present": False}
    return {
        "level": c.get("level"),
        "exec": c.get("exec"),
        "detail": c.get("detail") or "",
        "present": True,
    }


def compare_docs(old_doc, new_doc, *, asset_sha256=None, old_report_path=None,
                 new_report_path=None, target_rules=TARGET_RULES):
    """新旧报告对照；返回可直接写入 JSON 的资产记录。"""
    old_checks = _checks_map(old_doc)
    new_checks = _checks_map(new_doc)
    old_verdict = old_doc.get("verdict")
    new_verdict = new_doc.get("verdict")

    old_sha = old_doc.get("src_sha")
    sha16 = asset_sha256[:16] if asset_sha256 else None
    sha_matches_old = (bool(old_sha and sha16) and str(old_sha) == sha16)

    targets = {}
    drift_reasons = []
    for code in target_rules:
        o = _row_view(old_doc, code)
        n = _row_view(new_doc, code)
        level_changed = o["level"] != n["level"]
        exec_changed = o["exec"] != n["exec"]
        detail_changed = o["detail"] != n["detail"]
        changed = level_changed or exec_changed
        targets[code] = {
            "old": o,
            "new": n,
            "level_changed": level_changed,
            "exec_changed": exec_changed,
            "detail_changed": detail_changed,
            "verdict_changed": changed,
            "drift": changed or detail_changed,
        }
        if changed or detail_changed:
            drift_reasons.append(code if changed else code + ":detail")

    all_codes = sorted(set(old_checks) | set(new_checks))
    all_level_changes = []
    for code in all_codes:
        ol = (old_checks.get(code) or {}).get("level")
        nl = (new_checks.get(code) or {}).get("level")
        oe = (old_checks.get(code) or {}).get("exec")
        ne = (new_checks.get(code) or {}).get("exec")
        if ol != nl or oe != ne:
            all_level_changes.append({
                "code": code, "old_level": ol, "new_level": nl,
                "old_exec": oe, "new_exec": ne,
            })

    verdict_changed = old_verdict != new_verdict
    if verdict_changed:
        drift_reasons.insert(0, "verdict")
    if asset_sha256 and not sha_matches_old:
        drift_reasons.append("asset_sha")

    old_read = old_doc.get("readouts") or {}
    new_read = new_doc.get("readouts") or {}
    readout_keys = ("faces", "verts", "parts_total", "components", "weld_components",
                    "boundary_edges", "nonmanifold_edges")
    readout_changes = {
        k: {"old": old_read.get(k), "new": new_read.get(k)}
        for k in readout_keys if old_read.get(k) != new_read.get(k)
    }

    return {
        "asset": old_doc.get("file") or new_doc.get("file"),
        "old_report": old_report_path,
        "new_report": new_report_path,
        "old_g1gate_rev": old_doc.get("g1gate_rev"),
        "new_g1gate_rev": new_doc.get("g1gate_rev"),
        "old_verdict": old_verdict,
        "new_verdict": new_verdict,
        "verdict_changed": verdict_changed,
        "old_src_sha": old_sha,
        "asset_sha256": asset_sha256,
        "asset_sha16": sha16,
        "sha_matches_old": sha_matches_old,
        "target_rules": targets,
        "all_level_changes": all_level_changes,
        "readout_changes": readout_changes,
        "drift": bool(drift_reasons),
        "drift_reasons": drift_reasons,
        "old_verdict_matrix_key": old_verdict,
        "new_verdict_matrix_key": new_verdict,
    }


def refresh_one(asset_path, out_path, g1gate=None):
    """用当前 g1gate 重跑单资产（含严格结构层），写新报告到独立路径。"""
    if g1gate is None:
        from tools.gate import g1gate
    r = g1gate.gate(str(asset_path))
    with contextlib.redirect_stdout(io.StringIO()):
        g1gate._escalate_structure(r, "")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    from proc_io import write_json
    write_json(str(out_path), r, indent=1)
    return r


def refresh_baseline(reports_dir, asset_root, out_reports, *, limit=0,
                     target_rules=TARGET_RULES, progress=print):
    reports_dir = Path(reports_dir)
    out_reports = Path(out_reports)
    if reports_dir.resolve() == out_reports.resolve():
        raise ValueError("--out-reports 不能与旧 --reports 相同：旧报告必须保留")
    asset_root = Path(asset_root)
    from tools.gate import g1gate
    prov = detector_provenance(g1gate_rev=g1gate.G1GATE_REV)

    pairs = report_file_assets(reports_dir)
    if limit:
        pairs = pairs[:limit]
    entries = []
    errors = []
    for idx, (old_path, old_doc) in enumerate(pairs):
        rel = old_path.relative_to(reports_dir)
        new_path = out_reports / rel
        rel_file = old_doc.get("file") or ""
        asset_path = asset_root / rel_file
        if not asset_path.exists():
            err = {"old_report": str(old_path), "asset": str(asset_path),
                   "error": "asset_missing"}
            errors.append(err)
            entries.append({"asset": rel_file, "old_report": str(rel),
                            "new_report": str(rel), "error": "asset_missing",
                            "drift": True, "drift_reasons": ["asset_missing"]})
            progress("[%d/%d] MISSING %s" % (idx + 1, len(pairs), rel_file))
            continue
        try:
            sha256 = _sha256_file(asset_path)
            new_doc = refresh_one(asset_path, new_path, g1gate=g1gate)
            ent = compare_docs(
                old_doc, new_doc, asset_sha256=sha256,
                old_report_path=str(rel), new_report_path=str(rel),
                target_rules=target_rules)
            ent["old_report_path"] = str(old_path)
            ent["new_report_path"] = str(new_path)
            entries.append(ent)
            progress("[%d/%d] %s  %s -> %s  drift=%s" % (
                idx + 1, len(pairs), Path(rel_file).name,
                ent["old_verdict"], ent["new_verdict"],
                ",".join(ent["drift_reasons"]) or "-"))
        except Exception as exc:  # noqa: BLE001 单资产失败不能吞掉整批基线
            errors.append({"old_report": str(old_path), "asset": str(asset_path),
                           "error": "%s: %s" % (type(exc).__name__, exc)})
            entries.append({"asset": rel_file, "old_report": str(rel),
                            "new_report": str(rel), "error": "refresh_failed",
                            "drift": True, "drift_reasons": ["refresh_failed"],
                            "error_detail": "%s: %s" % (type(exc).__name__, exc)})
            progress("[%d/%d] ERROR %s: %s" % (
                idx + 1, len(pairs), Path(rel_file).name, exc))

    counts = {
        "assets": len(entries),
        "refreshed": sum(1 for e in entries if not e.get("error")),
        "errors": len(errors),
        "drift_assets": sum(1 for e in entries if e.get("drift")),
        "verdict_changed_assets": sum(1 for e in entries if e.get("verdict_changed")),
        "asset_sha_mismatch_assets": sum(
            1 for e in entries if e.get("sha_matches_old") is False),
        "target_rule_verdict_changed": {
            code: sum(1 for e in entries
                      if (((e.get("target_rules") or {}).get(code) or {})
                          .get("verdict_changed")))
            for code in target_rules
        },
        "target_rule_detail_changed": {
            code: sum(1 for e in entries
                      if (((e.get("target_rules") or {}).get(code) or {})
                          .get("detail_changed")))
            for code in target_rules
        },
    }
    matrix = {}
    for e in entries:
        if e.get("old_verdict") is None and e.get("new_verdict") is None:
            continue
        k = "%s -> %s" % (e.get("old_verdict"), e.get("new_verdict"))
        matrix[k] = matrix.get(k, 0) + 1
    return {
        "experiment": EXPERIMENT,
        "version": 1,
        "reports_dir": str(reports_dir),
        "asset_root": str(asset_root),
        "out_reports": str(out_reports),
        "detector": prov,
        "target_rules": list(target_rules),
        "counts": counts,
        "verdict_matrix": matrix,
        "errors": errors,
        "assets": entries,
    }


def to_markdown(doc):
    c = doc["counts"]
    det = doc.get("detector") or {}
    lines = ["# 白模检测当前版本基线刷新（新旧报告对照）", "",
             "- 入口：`diagnostics/experiment/whitebox_baseline_refresh.py`（旧报告只读保留）",
             "- 旧报告：`%s`；新基线：`%s`" % (doc.get("reports_dir"), doc.get("out_reports")),
             "- 当前检测器：`g1gate_rev=%s`，git `%s`%s" % (
                 det.get("g1gate_rev"),
                 (det.get("git_commit") or "-"),
                 "（工作区有未提交改动）" if det.get("git_dirty") else ""),
             "- 资产 %d 份：刷新成功 %d，失败 %d；判词漂移 %d；任一旧/新差异 %d；"
             "旧报告 SHA 不匹配 %d" % (
                 c["assets"], c["refreshed"], c["errors"], c["verdict_changed_assets"],
                 c["drift_assets"], c["asset_sha_mismatch_assets"]),
             "- 目标规则判词变化：" + "；".join(
                 "%s level %d / detail %d" % (
                     code, c["target_rule_verdict_changed"].get(code, 0),
                     c["target_rule_detail_changed"].get(code, 0))
                 for code in doc.get("target_rules") or []),
             ""]
    if doc.get("verdict_matrix"):
        lines += ["## 总判词迁移", "", "| 旧 → 新 | 资产数 |", "|---|---|"]
        for k, v in sorted(doc["verdict_matrix"].items()):
            lines.append("| %s | %d |" % (k, v))
        lines.append("")
    lines += ["## 逐资产对照", "",
              "| 资产 | SHA16 | 旧判词→新判词 | SELF_INTERSECT 旧→新 | WELD_STUCK 旧→新 | 漂移原因 |",
              "|---|---|---|---|---|---|"]
    for e in doc["assets"]:
        if e.get("error"):
            lines.append("| `%s` | - | 刷新失败 | - | - | %s |" % (
                e.get("asset"), e.get("error_detail") or e.get("error")))
            continue
        tr = e.get("target_rules") or {}

        def fmt(code):
            t = tr.get(code) or {}
            o, n = t.get("old") or {}, t.get("new") or {}
            mark = " =" if not t.get("verdict_changed") else " ≠"
            if t.get("detail_changed") and not t.get("verdict_changed"):
                mark = " ≈"
            return "%s→%s%s" % (o.get("level") or "-", n.get("level") or "-", mark)

        lines.append("| `%s` | `%s` | %s→%s | %s | %s | %s |" % (
            e.get("asset"), (e.get("asset_sha16") or "-"),
            e.get("old_verdict"), e.get("new_verdict"),
            fmt("SELF_INTERSECT"), fmt("WELD_STUCK"),
            ", ".join(e.get("drift_reasons") or []) or "-"))
    lines += ["", "- `=` 判词/执行状态一致；`≈` 判词一致但 detail 读数变化；`≠` 判词或执行状态变化。",
              "- 旧报告目录未被写入；新报告逐资产保存在新基线目录，可单独人工复核。", ""]
    if doc.get("errors"):
        lines += ["## 刷新失败", ""]
        for er in doc["errors"]:
            lines.append("- `%s`: %s" % (er.get("asset"), er.get("error")))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="刷新历史 g1gate 报告并生成新旧判词对照（只读旧报告）")
    ap.add_argument("--reports", default=DEFAULT_REPORTS)
    ap.add_argument("--asset-root", default=DEFAULT_ASSET_ROOT)
    ap.add_argument("--out-reports", required=True, help="新报告输出目录（不能等于旧目录）")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    doc = refresh_baseline(a.reports, a.asset_root, a.out_reports, limit=a.limit)
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    print("assets=%d refreshed=%d errors=%d drift=%d verdict_changed=%d" % (
        doc["counts"]["assets"], doc["counts"]["refreshed"], doc["counts"]["errors"],
        doc["counts"]["drift_assets"], doc["counts"]["verdict_changed_assets"]))
    return 1 if doc["counts"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())