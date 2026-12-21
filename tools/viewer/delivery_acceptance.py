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
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from infrastructure.registry import status_schema  # noqa: E402
from paths_hash import bytes_digest  # noqa: E402
from proc_io import read_json_dict  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from tools.viewer import evidence_chain_audit as eca  # noqa: E402
from tools.viewer import evidence_sha_closure as esc  # noqa: E402
from tools.viewer.evidence_identity import evidence_roles, source_tracked_in_git  # noqa: E402


def verdict_binding(evidence, closure_row):
    """把正式判词绑定到具体源件 SHA/几何/报告版本，并保留 shadow 仅观察的隔离声明。"""
    evidence = evidence if isinstance(evidence, dict) else {}
    roles = evidence_roles(evidence)
    asset = evidence.get("asset") or {}
    ver = asset.get("version") or {}
    checks = closure_row.get("checks") or {}
    formal_verdict = roles["formal_verdict"]
    shadow_verdict = roles["shadow_verdict"]
    formal_authority = roles["formal_is_authority"]
    shadow_observation_only = roles["shadow_observation_only"]
    isolated = roles["shadow_never_changes_formal"]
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


def _load_evidence_by_id(manifest, evidence_dir):
    ev_by_id = {}
    for a in manifest.get("assets") or []:
        aid = a.get("asset_id") or ""
        p = os.path.join(evidence_dir, "pose_evidence_%s.json" % aid) if evidence_dir else ""
        if p and os.path.isfile(p):
            ev_by_id[aid] = read_json_dict(p)
    return ev_by_id


def _evaluate_asset(row, ev, three_row, library_root):
    """评估单个资产的判词绑定、三方状态与源件跟踪，并生成账本资产条目。"""
    aid = row.get("asset_id") or ""
    reg = row.get("registration_readiness") or {}
    registered = bool(reg.get("asset_registered"))
    vb = verdict_binding(ev, row)
    problems = list(row.get("failures") or [])
    problems.extend("verdict:" + x for x in vb["problems"])
    warnings = []
    tracked = source_tracked_in_git(library_root, row.get("source_path") or "") if registered else None
    if registered:
        if tracked is True:
            pass
        elif tracked is False:
            problems.append("registered_source_not_tracked_in_library_git")
        else:
            warnings.append("%s:library_git_tracking_unknown" % aid)
        if three_row.get("verdict") != "CONSISTENT":
            problems.append("three_way_%s" % (three_row.get("verdict") or "missing"))
    else:
        if not reg.get("source_integrity_ok"):
            problems.append("unknown_source_integrity_failed")
        if three_row.get("verdict") == "MISMATCH":
            problems.append("three_way_MISMATCH")
    verdict_bound = bool(not problems and vb["bound_to_source"])
    blocking = []
    if problems:
        blocking.extend("%s:%s" % (aid, p) for p in problems)
    ig = row.get("identity_graph") or {}
    asset = {
        "asset_id": aid,
        "asset_dir": row.get("asset_dir") or "",
        "label": row.get("label") or "",
        "registration": "registered" if registered else "archive_only_unregistered",
        "same_report_ready": bool(row.get("same_report_ready")),
        "source_path": row.get("source_path") or "",
        "source_file": os.path.basename(row.get("source_path") or ""),
        "source_sha256_actual": row.get("source_sha256_actual") or "",
        "source_tracked_in_library_git": tracked,
        "geometry": ig.get("geometry") or {},
        "evidence_payload_sha256": canonical_digest(ev) if ev else "",
        "report": {
            "src_sha256": row.get("defect_src_sha256") or "",
            "defect_rev": row.get("defect_rev"),
            "space": (ig.get("report") or {}).get("space") or "",
        },
        "three_way_verdict": three_row.get("verdict") or "",
        "three_way_unknown_reasons": three_row.get("unknown_reasons") or [],
        "target_rows": row.get("target_rows"),
        "target_bound_rows": row.get("target_bound_rows"),
        "verdict_binding": vb,
        "problems": problems,
    }
    return {
        "asset": asset, "registered": registered, "unknown": not registered,
        "tracked": tracked, "formal_verdict": vb["formal_verdict"],
        "verdict_bound": verdict_bound, "warnings": warnings, "blocking": blocking,
    }


def evaluate(manifest, evidence_dir, reports_root, library_root, status_path):
    closure = esc.audit(manifest, evidence_dir, reports_root, library_root)
    ev_by_id = _load_evidence_by_id(manifest, evidence_dir)
    three = eca.audit_three_way(ev_by_id, library_root=library_root, status_path=status_path)
    three_by_id = {r.get("asset_id"): r for r in three.get("rows") or []}
    status_doc = read_json_dict(status_path) if status_path else {}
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
        assessed = _evaluate_asset(row, ev_by_id.get(aid) or {}, three_by_id.get(aid) or {}, library_root)
        if assessed["formal_verdict"]:
            verdict_counts[assessed["formal_verdict"]] = verdict_counts.get(assessed["formal_verdict"], 0) + 1
        if assessed["registered"]:
            registered_n += 1
            if assessed["tracked"] is True:
                tracked_n += 1
        else:
            unknown_n += 1
            unknown_ids.append(aid)
        if assessed["verdict_bound"]:
            verdict_ok_n += 1
        warnings.extend(assessed["warnings"])
        blocking.extend(assessed["blocking"])
        assets.append(assessed["asset"])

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

def canonical_digest(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return bytes_digest(raw)


def build_identity_ledger(doc):
    """把门禁结果收敛为不含本机绝对路径、可入库比对的证据身份账本。"""
    assets = []
    for a in doc.get("assets") or []:
        vb = a.get("verdict_binding") or {}
        assets.append({
            "asset_id": a.get("asset_id") or "",
            "asset_dir": a.get("asset_dir") or "",
            "label": a.get("label") or "",
            "registration": a.get("registration") or "",
            "source": {
                "file": a.get("source_file") or "",
                "sha256": a.get("source_sha256_actual") or "",
                "tracked_in_library_git": a.get("source_tracked_in_library_git"),
            },
            "geometry": a.get("geometry") or {},
            "evidence": {
                "formal_verdict": vb.get("formal_verdict") or "",
                "shadow_verdict": vb.get("shadow_verdict") or "",
                "formal_is_authority": vb.get("formal_is_authority"),
                "shadow_observation_only": vb.get("shadow_observation_only"),
                "shadow_never_changes_formal": vb.get("shadow_never_changes_formal"),
                "bound_to_source": vb.get("bound_to_source"),
                "bound_source_sha256": vb.get("bound_source_sha256") or "",
                "bound_geo_hash": vb.get("bound_geo_hash") or "",
                "bound_defect_rev": vb.get("bound_defect_rev"),
                "payload_sha256": a.get("evidence_payload_sha256") or "",
            },
            "report": a.get("report") or {},
            "localization": {
                "target_rows": a.get("target_rows"),
                "target_bound_rows": a.get("target_bound_rows"),
            },
            "verdict_binding": vb,
            "three_way_verdict": a.get("three_way_verdict") or "",
            "same_report_ready": bool(a.get("same_report_ready")),
            "problems": list(a.get("problems") or []),
        })
    core = {
        "schema": "evidence_identity_ledger_v1",
        "gate": (doc.get("gate") or {}).get("status") or "",
        "summary": doc.get("summary") or {},
        "assets": assets,
    }
    return dict(core, ledger_digest=canonical_digest(core))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--evidence-dir", required=True)
    ap.add_argument("--reports-root", required=True)
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--ledger-out", default="")
    ap.add_argument("--check-ledger", default="")
    a = ap.parse_args(argv)
    manifest = read_json_dict(a.manifest)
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
    if a.ledger_out:
        write_json(a.ledger_out, build_identity_ledger(doc))
    s = doc["summary"]
    print("DELIVERY-ACCEPTANCE gate=%s assets=%d closure=%d verdict_bound=%d registered=%d tracked=%d unknown=%d"
          % (doc["gate"]["status"], s["assets"], s["sha_closure_ready"],
             s["verdict_binding_ok"], s["registered_assets"],
             s["registered_sources_tracked"], s["unknown_unregistered_assets"]))
    if a.check_ledger:
        existing = read_json_dict(a.check_ledger)
        current = build_identity_ledger(doc)
        ok = existing.get("ledger_digest") == current["ledger_digest"]
        print("LEDGER-CHECK %s digest=%s" % ("MATCH" if ok else "MISMATCH", current["ledger_digest"][:16]))
        if not ok:
            return 1
    return doc["gate"]["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
