# -*- coding: utf-8 -*-
"""delivery_acceptance.py — 交付级证据链自动化验收（只读）。

把完整 SHA 闭环、三方登记一致性、status schema、正式判词版本绑定与源件 git
可追溯性汇总为一份可重复运行的交付门禁报告。

  python3 tools/viewer/delivery_acceptance.py \
      --manifest raw/asset_manifest.json \
      --evidence-dir raw/evidence_all \
      --reports-root /home/user/dev/rigcheck-reports \
      --library-root /home/user/dev/AI-3d-model-library/rigcheck-dist \
      --status /home/user/dev/rigcheck-reports/status.json \
      --out delivery_acceptance.json

门禁口径：
  - FAIL：任一资产 SHA 闭环失败、三方 MISMATCH、status schema 错误、正式判词未绑定、
    已登记资产的源件不在库仓 git 跟踪中。
  - PASS_WITH_KNOWN_LIMITS：上述全部通过，但仍有 archive-only 未登记资产；不伪造身份。
  - PASS：所有资产均已登记且全部核验通过。
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from infrastructure.registry import status_schema  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from tools.viewer import evidence_chain_audit as eca  # noqa: E402
from tools.viewer import evidence_sha_closure as esc  # noqa: E402


def _read_json(path):
    return esc._read_json(path) or {}


def source_tracked_in_git(library_root, source_path):
    """判断已登记源件是否被库仓 git 跟踪；不在库仓内返回 False，无法判定返回 None。"""
    if not library_root or not source_path:
        return False
    rel = os.path.relpath(os.path.abspath(source_path), os.path.abspath(library_root))
    if rel.startswith(".." + os.sep) or rel == "..":
        return False
    try:
        r = subprocess.run(
            ["git", "-C", library_root, "ls-files", "--error-unmatch", "--", rel],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode == 0:
        return True
    if "not a git repository" in (r.stderr or "").lower():
        return None
    return False


def verdict_binding(evidence, closure_row):
    """把正式判词绑定到具体源件 SHA/几何/报告版本，并保留 shadow 仅观察的隔离声明。"""
    evidence = evidence if isinstance(evidence, dict) else {}
    formal = evidence.get("formal") or {}
    shadow = evidence.get("shadow") or {}
    iso = evidence.get("isolation") or {}
    asset = evidence.get("asset") or {}
    ver = asset.get("version") or {}
    checks = closure_row.get("checks") or {}
    formal_verdict = str(formal.get("verdict") or "")
    shadow_verdict = str(shadow.get("verdict_shadow") or "")
    formal_authority = formal.get("is_formal_authority") is True
    shadow_observation_only = shadow.get("observation_only") is True
    isolated = iso.get("shadow_never_changes_formal_verdict") is True
    source_bound = bool(checks.get("source_sha256_matches_evidence")
                        and checks.get("defect_sha256_matches_evidence")
                        and checks.get("evidence_sha256_full"))
    geo_bound = bool(str(ver.get("geo_hash") or "").strip())
    problems = []
    if not formal_verdict:
        problems.append("formal_verdict_missing")
    if not formal_authority:
        problems.append("formal_not_authority")
    if not shadow_observation_only:
        problems.append("shadow_not_observation_only")
    if not isolated:
        problems.append("shadow_isolation_missing")
    if not source_bound:
        problems.append("verdict_source_not_bound")
    if not geo_bound:
        problems.append("verdict_geo_hash_missing")
    return {
        "formal_verdict": formal_verdict,
        "shadow_verdict": shadow_verdict,
        "formal_is_authority": formal_authority,
        "shadow_observation_only": shadow_observation_only,
        "shadow_never_changes_formal": isolated,
        "bound_source_sha256": str(ver.get("source_sha256") or ""),
        "bound_geo_hash": str(ver.get("geo_hash") or ""),
        "bound_defect_rev": closure_row.get("defect_rev"),
        "bound_to_source": bool(source_bound and formal_authority and formal_verdict),
        "problems": problems,
    }


def evaluate(manifest, evidence_dir, reports_root, library_root, status_path):
    closure = esc.audit(manifest, evidence_dir, reports_root, library_root)
    ev_by_id = {}
    for a in manifest.get("assets") or []:
        aid = a.get("asset_id") or ""
        p = os.path.join(evidence_dir, "pose_evidence_%s.json" % aid) if evidence_dir else ""
        if p and os.path.isfile(p):
            ev_by_id[aid] = _read_json(p)
    three = eca.audit_three_way(ev_by_id, library_root=library_root, status_path=status_path)
    three_by_id = {r.get("asset_id"): r for r in three.get("rows") or []}
    status_doc = _read_json(status_path) if status_path else {}
    schema_errors = status_schema.validate(status_doc, strict=True, require_all=True) if status_doc else ["status_missing"]

    blocking = []
    warnings = []
    if schema_errors:
        blocking.append("status_schema_errors:%d" % len(schema_errors))
    if three.get("provenance_warning_rows"):
        warnings.append("provenance_warning_rows:%d" % three["provenance_warning_rows"])
    if three["summary"].get("MISMATCH"):
        blocking.append("three_way_mismatch:%d" % three["summary"]["MISMATCH"])

    assets = []
    verdict_counts = {}
    registered_n = unknown_n = verdict_ok_n = tracked_n = 0
    unknown_ids = []
    for row in closure.get("rows") or []:
        aid = row.get("asset_id") or ""
        ev = ev_by_id.get(aid) or {}
        reg = row.get("registration_readiness") or {}
        registered = bool(reg.get("asset_registered"))
        three_row = three_by_id.get(aid) or {}
        vb = verdict_binding(ev, row)
        if vb["formal_verdict"]:
            verdict_counts[vb["formal_verdict"]] = verdict_counts.get(vb["formal_verdict"], 0) + 1
        problems = list(row.get("failures") or [])
        problems.extend("verdict:" + x for x in vb["problems"])
        tracked = source_tracked_in_git(library_root, row.get("source_path") or "") if registered else None
        if registered:
            registered_n += 1
            if tracked is True:
                tracked_n += 1
            elif tracked is False:
                problems.append("registered_source_not_tracked_in_library_git")
            else:
                warnings.append("%s:library_git_tracking_unknown" % aid)
            if three_row.get("verdict") != "CONSISTENT":
                problems.append("three_way_%s" % (three_row.get("verdict") or "missing"))
        else:
            unknown_n += 1
            unknown_ids.append(aid)
            if not reg.get("source_integrity_ok"):
                problems.append("unknown_source_integrity_failed")
            if three_row.get("verdict") == "MISMATCH":
                problems.append("three_way_MISMATCH")
        if not problems:
            if vb["bound_to_source"]:
                verdict_ok_n += 1
        else:
            blocking.extend("%s:%s" % (aid, p) for p in problems)
        assets.append({
            "asset_id": aid,
            "asset_dir": row.get("asset_dir") or "",
            "label": row.get("label") or "",
            "registration": "registered" if registered else "archive_only_unregistered",
            "same_report_ready": bool(row.get("same_report_ready")),
            "source_path": row.get("source_path") or "",
            "source_sha256_actual": row.get("source_sha256_actual") or "",
            "source_tracked_in_library_git": tracked,
            "three_way_verdict": three_row.get("verdict") or "",
            "three_way_unknown_reasons": three_row.get("unknown_reasons") or [],
            "target_rows": row.get("target_rows"),
            "target_bound_rows": row.get("target_bound_rows"),
            "verdict_binding": vb,
            "problems": problems,
        })

    if blocking:
        gate = "FAIL"
    elif unknown_n:
        gate = "PASS_WITH_KNOWN_LIMITS"
    else:
        gate = "PASS"
    if unknown_n:
        warnings.append("archive_only_unregistered:%d" % unknown_n)
    return {
        "tool": "delivery_acceptance",
        "tool_rev": 1,
        "gate": {"status": gate, "exit_code": 0 if gate != "FAIL" else 1,
                 "blocking": blocking, "warnings": warnings},
        "summary": {
            "assets": len(assets),
            "sha_closure_ready": closure["summary"]["same_report_ready"],
            "three_way": three["summary"],
            "status_schema_errors": len(schema_errors),
            "verdict_binding_ok": verdict_ok_n,
            "formal_verdict_counts": verdict_counts,
            "registered_assets": registered_n,
            "unknown_unregistered_assets": unknown_n,
            "unknown_assets": unknown_ids,
            "registered_sources_tracked": tracked_n,
        },
        "status_schema_error_list": schema_errors,
        "assets": assets,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--evidence-dir", required=True)
    ap.add_argument("--reports-root", required=True)
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    manifest = _read_json(a.manifest)
    doc = evaluate(manifest, a.evidence_dir, a.reports_root, a.library_root, a.status)
    doc["inputs"] = {
        "manifest": os.path.abspath(a.manifest),
        "evidence_dir": os.path.abspath(a.evidence_dir),
        "reports_root": os.path.abspath(a.reports_root),
        "library_root": os.path.abspath(a.library_root),
        "status": os.path.abspath(a.status),
    }
    if a.out:
        write_json(a.out, doc)
    s = doc["summary"]
    print("DELIVERY-ACCEPTANCE gate=%s assets=%d closure=%d verdict_bound=%d registered=%d tracked=%d unknown=%d"
          % (doc["gate"]["status"], s["assets"], s["sha_closure_ready"],
             s["verdict_binding_ok"], s["registered_assets"],
             s["registered_sources_tracked"], s["unknown_unregistered_assets"]))
    return doc["gate"]["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
